"""Layer 3: Election history endpoints (goa_elections_db)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..config import DB_ELECTIONS, DB_ELECTORS, RATE_LIMIT
from ..db import (
    build_election_district_filter,
    cache_get,
    cache_set,
    client,
    infer_electoral_district,
    serialize_doc,
)
from ..security import limiter, pagination_meta, unavailable_response, verify_api_key

router = APIRouter(prefix="/api/elections", tags=["Election History"])

TIER_COLLECTIONS = {
    "assembly": "assembly_results",
    "parliament": "parliament_results",
    "zp": "zp_results",
    "municipal": "municipal_results",
    "vp": "vp_results",
}


def _get_tier_col(election_type: str):
    col_name = TIER_COLLECTIONS.get(election_type)
    if not col_name:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid election_type '{election_type}'. Must be one of: {', '.join(TIER_COLLECTIONS)}",
        )
    return client[DB_ELECTIONS][col_name]


def _build_election_filter(
    election_type: str = "assembly",
    year: int | None = None,
    subtype: str | None = None,
    district: str | None = None,
    district_scheme: str = "historical",
    ac_no: int | None = None,
    pc_no: int | None = None,
    zp_no: int | None = None,
    body_short: str | None = None,
    taluka: str | None = None,
    panchayat_name: str | None = None,
    winner_party: str | None = None,
    delimitation: str | None = None,
    coverage: str | None = None,
) -> dict[str, Any]:
    q: dict[str, Any] = {}
    if year is not None:
        q["year"] = year
    if subtype:
        q["election_subtype"] = subtype
    if district:
        q.update(build_election_district_filter(district, election_type, district_scheme))
    if ac_no is not None:
        q["ac_no"] = ac_no
    if pc_no is not None:
        q["pc_no"] = pc_no
    if zp_no is not None:
        q["zp_no"] = zp_no
    if body_short:
        q["body_short"] = {"$regex": body_short.strip(), "$options": "i"}
    if taluka:
        q["taluka"] = {"$regex": taluka.strip(), "$options": "i"}
    if panchayat_name:
        q["panchayat_name"] = {"$regex": panchayat_name.strip(), "$options": "i"}
    if winner_party:
        q["winner.party"] = {"$regex": f"^{winner_party.strip()}$", "$options": "i"}
    if delimitation:
        q["delimitation"] = delimitation
    elif district and district.strip().lower() == "kushavati" and election_type == "assembly":
        q["delimitation"] = "post_2008"
    if coverage:
        q["coverage"] = coverage
    return q


@router.get("", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def list_elections_overview(request: Request):
    """Overview of available election tiers, years, subtypes, and coverage in goa_elections_db."""
    cached = cache_get("elections:overview")
    if cached is not None:
        return cached

    db_e = client[DB_ELECTIONS]
    tiers = []
    for tier, col_name in TIER_COLLECTIONS.items():
        col = db_e[col_name]
        by_ys = list(
            col.aggregate(
                [
                    {
                        "$group": {
                            "_id": {
                                "year": "$year",
                                "subtype": "$election_subtype",
                                "coverage": "$coverage",
                            },
                            "races": {"$sum": 1},
                        }
                    },
                    {"$sort": {"_id.year": 1, "_id.subtype": 1}},
                ]
            )
        )
        tiers.append(
            {
                "election_type": tier,
                "collection": col_name,
                "total_races": col.count_documents({}),
                "years": sorted({r["_id"]["year"] for r in by_ys if r["_id"].get("year")}),
                "breakdown": [
                    {
                        "year": r["_id"].get("year"),
                        "subtype": r["_id"].get("subtype"),
                        "coverage": r["_id"].get("coverage"),
                        "races": r["races"],
                    }
                    for r in by_ys
                ],
            }
        )

    payload = {
        "source_database": DB_ELECTIONS,
        "note": "Tiers are intentionally kept separate because electoral units (AC, PC, ZP, Municipal Ward, VP Ward) are not interchangeable.",
        "tiers": tiers,
    }
    cache_set("elections:overview", payload)
    return payload


@router.get("/years", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def list_election_years(
    request: Request,
    election_type: str | None = Query(None, pattern="^(assembly|parliament|zp|municipal|vp)$"),
):
    """List distinct election years per tier."""
    db_e = client[DB_ELECTIONS]
    selected = [(election_type, TIER_COLLECTIONS[election_type])] if election_type else list(TIER_COLLECTIONS.items())
    result = {}
    for tier, col_name in selected:
        rows = list(
            db_e[col_name].aggregate(
                [
                    {"$group": {"_id": {"year": "$year", "subtype": "$election_subtype"}, "races": {"$sum": 1}}},
                    {"$sort": {"_id.year": 1, "_id.subtype": 1}},
                ]
            )
        )
        result[tier] = [
            {"year": r["_id"]["year"], "subtype": r["_id"]["subtype"], "races": r["races"]}
            for r in rows
        ]
    return {"years_by_tier": result}


@router.get("/results", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_election_results(
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp|municipal|vp)$"),
    year: int | None = Query(None),
    subtype: str | None = Query(None, pattern="^(general|bye)$"),
    district: str | None = Query(None),
    district_scheme: str = Query("historical", pattern="^(historical|electoral)$"),
    ac_no: int | None = Query(None, ge=1, le=40),
    pc_no: int | None = Query(None, ge=1, le=2),
    zp_no: int | None = Query(None),
    body_short: str | None = Query(None),
    taluka: str | None = Query(None),
    panchayat_name: str | None = Query(None),
    winner_party: str | None = Query(None),
    delimitation: str | None = Query(None, pattern="^(pre_2008|post_2008)$"),
    coverage: str | None = Query(None),
    include_candidates: bool = Query(True),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    """Fetch paginated election results for a specific tier with filtering."""
    col = _get_tier_col(election_type)
    query = _build_election_filter(
        election_type=election_type,
        year=year,
        subtype=subtype,
        district=district,
        district_scheme=district_scheme,
        ac_no=ac_no,
        pc_no=pc_no,
        zp_no=zp_no,
        body_short=body_short,
        taluka=taluka,
        panchayat_name=panchayat_name,
        winner_party=winner_party,
        delimitation=delimitation,
        coverage=coverage,
    )
    total = col.count_documents(query)
    projection = None if include_candidates else {"candidates": 0, "booth_results": 0}
    skip_n = (page - 1) * limit
    docs = []
    for d in (
        col.find(query, projection)
        .sort([("year", -1), ("ac_no", 1), ("pc_no", 1), ("zp_no", 1), ("ward_no", 1)])
        .skip(skip_n)
        .limit(limit)
    ):
        sd = serialize_doc(d)
        sd["electoral_district"] = infer_electoral_district(d)
        docs.append(sd)
    return {
        "election_type": election_type,
        "district_scheme": district_scheme,
        "pagination": pagination_meta(total, page, limit),
        "data": docs,
    }


@router.get("/constituency/{constituency_id}", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_constituency_history(
    constituency_id: int,
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp)$"),
    include_pre_2008: bool = Query(
        False,
        description="Include 2007 pre-delimitation race (AC numbers before 2008 delimitation do not match post-2008 boundaries).",
    ),
):
    """Get multi-year election history for an Assembly, Parliamentary, or ZP constituency."""
    col = _get_tier_col(election_type)
    if election_type == "assembly":
        q: dict[str, Any] = {"ac_no": constituency_id}
        if not include_pre_2008:
            q["delimitation"] = "post_2008"
        races = [serialize_doc(d) for d in col.find(q).sort([("year", -1), ("election_subtype", 1)])]
        if not races:
            raise HTTPException(status_code=404, detail=f"No {election_type} results found for id={constituency_id}")

        # Attach 2024 Parliamentary AC segment lead if available
        pc_segment = None
        pc_no = races[0].get("pc_no")
        if pc_no:
            pc_doc = client[DB_ELECTIONS]["parliament_results"].find_one(
                {"year": 2024, "pc_no": pc_no},
                {"ac_segment_leads": 1, "pc_name": 1, "_id": 0},
            )
            if pc_doc:
                for seg in pc_doc.get("ac_segment_leads") or []:
                    if seg.get("ac_no") == constituency_id:
                        pc_segment = {"year": 2024, "pc_no": pc_no, "pc_name": pc_doc.get("pc_name"), **seg}
                        break

        return {
            "election_type": election_type,
            "constituency_id": constituency_id,
            "delimitation_note": (
                "Post-2008 races only (2012-2022). Pass include_pre_2008=true to view 2007 pre-delimitation race."
                if not include_pre_2008
                else "Includes 2007 pre-delimitation race; note AC boundaries/names changed after 2008."
            ),
            "races": races,
            "parliament_2024_ac_segment_lead": pc_segment,
        }

    field = "pc_no" if election_type == "parliament" else "zp_no"
    races = [serialize_doc(d) for d in col.find({field: constituency_id}).sort("year", -1)]
    if not races:
        raise HTTPException(status_code=404, detail=f"No {election_type} results found for id={constituency_id}")
    return {"election_type": election_type, "constituency_id": constituency_id, "races": races}


@router.get("/booth/{booth_id}", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_booth_election_results(booth_id: str, request: Request):
    """Polling-station-wise election results are not available for Assembly/Parliament/general local body elections."""
    db_e = client[DB_ELECTIONS]
    zp_booth_docs = list(
        db_e["zp_results"].find(
            {"booth_results.0": {"$exists": True}},
            {"_id": 1, "year": 1, "zp_name": 1, "district": 1, "election_subtype": 1},
        )
    )
    return unavailable_response(
        layer="election_history.booth_results",
        reason=(
            f"Booth-level election results are not stored for Assembly (0/169), Parliament (0/8), Municipal (0/476), "
            f"VP (0/4,684), or General ZP races. Only 4 ZP bye-elections contain 'booth_results' keyed by ps_name strings "
            f"without AC/part_number mapping to booth_id '{booth_id}'."
        ),
        missing_dependency="ECI Form 20 (booth-wise vote count sheets) linked to (ac_no, part_number)",
        required_external_sources=[
            {
                "source": "CEO Goa / ECI Form 20 booth-wise counting sheets for Assembly & Lok Sabha elections",
                "format": "CSV / JSON keyed by year, ac_no, part_number, candidate_votes",
                "linking_key": "(ac_no, part_number) matching goa_electors_db.booth_stats",
            }
        ],
        available_context={
            "partial_zp_bye_booth_results": [serialize_doc(d) for d in zp_booth_docs],
        },
    )


@router.get("/victory-margins", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_victory_margins(
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp|municipal|vp)$"),
    year: int | None = Query(None),
    subtype: str | None = Query("general", pattern="^(general|bye|all)$"),
    district: str | None = Query(None),
    district_scheme: str = Query("historical", pattern="^(historical|electoral)$"),
    ac_no: int | None = Query(None, ge=1, le=40),
    winner_party: str | None = Query(None),
    delimitation: str | None = Query(None, pattern="^(pre_2008|post_2008)$"),
    min_margin: int | None = Query(None, ge=0),
    max_margin: int | None = Query(None, ge=0),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    """Return victory margins (winner.votes - runner_up.votes) and summary stats for a tier."""
    col = _get_tier_col(election_type)
    q = _build_election_filter(
        election_type=election_type,
        year=year,
        subtype=None if subtype == "all" else subtype,
        district=district,
        district_scheme=district_scheme,
        ac_no=ac_no,
        winner_party=winner_party,
        delimitation=delimitation,
    )
    q["margin_votes"] = {"$ne": None}
    if min_margin is not None or max_margin is not None:
        m_cond: dict[str, Any] = {}
        if min_margin is not None:
            m_cond["$gte"] = min_margin
        if max_margin is not None:
            m_cond["$lte"] = max_margin
        q["margin_votes"] = m_cond

    summary_agg = list(
        col.aggregate(
            [
                {"$match": q},
                {
                    "$group": {
                        "_id": None,
                        "count": {"$sum": 1},
                        "avg_margin_votes": {"$avg": "$margin_votes"},
                        "min_margin_votes": {"$min": "$margin_votes"},
                        "max_margin_votes": {"$max": "$margin_votes"},
                        "avg_margin_pct": {"$avg": "$margin_pct"},
                    }
                },
            ]
        )
    )
    summary = summary_agg[0] if summary_agg else {"count": 0}
    summary.pop("_id", None)
    for k in ("avg_margin_votes", "avg_margin_pct"):
        if isinstance(summary.get(k), float):
            summary[k] = round(summary[k], 2)

    total = col.count_documents(q)
    skip_n = (page - 1) * limit
    docs = [
        serialize_doc(d)
        for d in col.find(
            q,
            {
                "candidates": 0,
                "booth_results": 0,
                "ac_segment_leads": 0,
            },
        )
        .sort([("year", -1), ("margin_votes", 1)])
        .skip(skip_n)
        .limit(limit)
    ]
    return {
        "election_type": election_type,
        "summary": summary,
        "pagination": pagination_meta(total, page, limit),
        "data": docs,
    }


@router.get("/turnout", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_turnout(
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp|municipal|vp)$"),
    year: int | None = Query(None),
    subtype: str | None = Query("general", pattern="^(general|bye|all)$"),
    district: str | None = Query(None),
    district_scheme: str = Query("historical", pattern="^(historical|electoral)$"),
    ac_no: int | None = Query(None, ge=1, le=40),
    delimitation: str | None = Query(None, pattern="^(pre_2008|post_2008)$"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    """Return voter turnout records where valid numerator/denominator exist."""
    col = _get_tier_col(election_type)
    q = _build_election_filter(
        election_type=election_type,
        year=year,
        subtype=None if subtype == "all" else subtype,
        district=district,
        district_scheme=district_scheme,
        ac_no=ac_no,
        delimitation=delimitation,
    )
    # Exclude unopposed/missing-denominator races from turnout percentage stats
    q["turnout_pct"] = {"$ne": None}
    q["$or"] = [{"total_electors": {"$gt": 0}}, {"estimated_electors": {"$gt": 0}}]

    agg = list(
        col.aggregate(
            [
                {"$match": q},
                {
                    "$group": {
                        "_id": "$year",
                        "races_with_turnout": {"$sum": 1},
                        "avg_turnout_pct": {"$avg": "$turnout_pct"},
                        "min_turnout_pct": {"$min": "$turnout_pct"},
                        "max_turnout_pct": {"$max": "$turnout_pct"},
                        "sum_electors": {"$sum": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                        "sum_votes_polled": {"$sum": {"$ifNull": ["$total_votes_polled", "$estimated_votes_polled"]}},
                    }
                },
                {"$sort": {"_id": 1}},
            ]
        )
    )
    yearly_summary = []
    for r in agg:
        weighted = (
            round(r["sum_votes_polled"] / r["sum_electors"] * 100, 2)
            if r.get("sum_electors") and r.get("sum_votes_polled")
            else None
        )
        yearly_summary.append(
            {
                "year": r["_id"],
                "races_with_turnout": r["races_with_turnout"],
                "avg_turnout_pct": round(r["avg_turnout_pct"], 2) if r.get("avg_turnout_pct") is not None else None,
                "weighted_turnout_pct": weighted,
                "min_turnout_pct": r["min_turnout_pct"],
                "max_turnout_pct": r["max_turnout_pct"],
                "sum_electors": r["sum_electors"],
                "sum_votes_polled": r["sum_votes_polled"],
            }
        )

    total = col.count_documents(q)
    skip_n = (page - 1) * limit
    docs = [
        serialize_doc(d)
        for d in col.find(
            q,
            {
                "_id": 1, "year": 1, "election_subtype": 1, "delimitation": 1,
                "ac_no": 1, "ac_name": 1, "pc_no": 1, "pc_name": 1,
                "zp_no": 1, "zp_name": 1, "body_name": 1, "panchayat_name": 1,
                "ward_no": 1, "district": 1, "total_electors": 1,
                "estimated_electors": 1, "total_votes_polled": 1,
                "estimated_votes_polled": 1, "turnout_pct": 1,
                "source_turnout_mismatch": 1,
            },
        )
        .sort([("year", -1), ("turnout_pct", -1)])
        .skip(skip_n)
        .limit(limit)
    ]

    return {
        "election_type": election_type,
        "methodology": "turnout_pct = (total_votes_polled / total_electors) * 100. 2007 Assembly uses estimated_electors; 2015 Municipal uses estimated_votes_polled.",
        "yearly_summary": yearly_summary,
        "pagination": pagination_meta(total, page, limit),
        "data": docs,
    }


@router.get("/electoral-size", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_electoral_size(
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp|municipal|vp)$"),
    subtype: str = Query("general", pattern="^(general|bye|all)$"),
):
    """Return average registered electors per electoral unit (and 2026 voters per booth)."""
    col = _get_tier_col(election_type)
    q: dict[str, Any] = {"$or": [{"total_electors": {"$gt": 0}}, {"estimated_electors": {"$gt": 0}}]}
    if subtype != "all":
        q["election_subtype"] = subtype

    rows = list(
        col.aggregate(
            [
                {"$match": q},
                {
                    "$group": {
                        "_id": {"year": "$year", "delimitation": "$delimitation"},
                        "units_counted": {"$sum": 1},
                        "avg_electors_per_unit": {"$avg": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                        "min_electors": {"$min": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                        "max_electors": {"$max": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                        "total_electors": {"$sum": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                        "uses_estimated": {"$sum": {"$cond": [{"$gt": ["$estimated_electors", 0]}, 1, 0]}},
                    }
                },
                {"$sort": {"_id.year": 1}},
            ]
        )
    )
    series = [
        {
            "year": r["_id"]["year"],
            "delimitation": r["_id"].get("delimitation"),
            "units_counted": r["units_counted"],
            "avg_electors_per_unit": round(r["avg_electors_per_unit"], 1),
            "min_electors": r["min_electors"],
            "max_electors": r["max_electors"],
            "total_electors": r["total_electors"],
            "uses_estimated_electors": r["uses_estimated"] > 0,
        }
        for r in rows
    ]

    # Current 2026 roll booth & AC sizes from DB_ELECTORS
    db_v = client[DB_ELECTORS]
    total_2026_voters = db_v["voters"].count_documents({})
    total_booths = db_v["booth_stats"].count_documents({})
    return {
        "election_type": election_type,
        "definition": f"Average registered electors per {election_type} electoral unit (constituency or ward) for each election year.",
        "series": series,
        "current_2026_electoral_roll": {
            "total_voters": total_2026_voters,
            "total_booths": total_booths,
            "avg_voters_per_booth": round(total_2026_voters / total_booths, 1) if total_booths else None,
            "avg_voters_per_ac": round(total_2026_voters / 40, 1),
        },
    }

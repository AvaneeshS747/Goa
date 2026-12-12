"""Layer 5: Detailed electoral & de-identified household analysis endpoints."""

import json
from collections import Counter, defaultdict
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..config import DB_ELECTIONS, DB_ELECTORS, RATE_LIMIT
from ..db import (
    build_election_district_filter,
    cache_get,
    cache_set,
    client,
    get_canonical_ac_map,
    resolve_ac_numbers_for_district,
)
from ..security import limiter, pagination_meta, verify_api_key
from .elections import _get_tier_col

router = APIRouter(prefix="/api/analysis", tags=["Detailed Analysis"])

PLACEHOLDER_HOUSES = ["", "-", "--", "NA", "N/A", "NONE", "NIL", "0", "00"]


def _norm(val: Any) -> str:
    if not val:
        return ""
    return " ".join(str(val).strip().upper().split())


@router.get("/households", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_households_deidentified(
    request: Request,
    district: str | None = Query(None),
    ac_no: int | None = Query(None, ge=1, le=40),
    part_number: int | None = Query(None, ge=1),
    min_size: int | None = Query(None, ge=1),
    max_size: int | None = Query(None, ge=1),
    exclude_placeholders: bool = Query(True, description="Exclude placeholder house numbers ('-', '0', 'NA', etc.)"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    """
    Return aggregated, de-identified household demographic summaries.
    Raw house_number, EPIC numbers, voter names, and relative names are never exposed.
    """
    db_v = client[DB_ELECTORS]
    ac_map = get_canonical_ac_map()

    q: dict[str, Any] = {}
    if district:
        acs = resolve_ac_numbers_for_district(district, "electoral") or resolve_ac_numbers_for_district(district, "elections")
        if not acs:
            raise HTTPException(status_code=400, detail=f"Unknown district '{district}'")
        q["ac_number"] = {"$in": acs}
    if ac_no is not None:
        if "ac_number" in q:
            allowed = set(q["ac_number"]["$in"])
            q["ac_number"] = ac_no if ac_no in allowed else -1
        else:
            q["ac_number"] = ac_no
    if part_number is not None:
        q["part_number"] = part_number
    if min_size is not None or max_size is not None:
        sz: dict[str, Any] = {}
        if min_size is not None:
            sz["$gte"] = min_size
        if max_size is not None:
            sz["$lte"] = max_size
        q["total_voters"] = sz
    if exclude_placeholders:
        q["house_number"] = {"$nin": PLACEHOLDER_HOUSES}

    agg_key = f"analysis:hh_summary:{json.dumps(q, sort_keys=True)}"
    agg_stats = cache_get(agg_key)
    if agg_stats is None:
        rows = list(
            db_v["households"].aggregate(
                [
                    {"$match": q},
                    {
                        "$group": {
                            "_id": None,
                            "total_households": {"$sum": 1},
                            "total_voters_in_households": {"$sum": "$total_voters"},
                            "avg_household_size": {"$avg": "$total_voters"},
                            "size_1": {"$sum": {"$cond": [{"$eq": ["$total_voters", 1]}, 1, 0]}},
                            "size_2_to_5": {"$sum": {"$cond": [{"$and": [{"$gte": ["$total_voters", 2]}, {"$lte": ["$total_voters", 5]}]}, 1, 0]}},
                            "size_6_to_14": {"$sum": {"$cond": [{"$and": [{"$gte": ["$total_voters", 6]}, {"$lte": ["$total_voters", 14]}]}, 1, 0]}},
                            "size_15_plus": {"$sum": {"$cond": [{"$gte": ["$total_voters", 15]}, 1, 0]}},
                        }
                    },
                ]
            )
        )
        agg_stats = rows[0] if rows else {"total_households": 0, "total_voters_in_households": 0}
        agg_stats.pop("_id", None)
        if isinstance(agg_stats.get("avg_household_size"), float):
            agg_stats["avg_household_size"] = round(agg_stats["avg_household_size"], 2)

        # Quantify voters in the same AC/part scope not included in clean households
        voter_scope_q: dict[str, Any] = {}
        if "ac_number" in q:
            voter_scope_q["assembly_constituency.number"] = q["ac_number"]
        if "part_number" in q:
            voter_scope_q["part_number"] = q["part_number"]
        total_scope_voters = db_v["voters"].count_documents(voter_scope_q)
        agg_stats["total_voters_in_scope"] = total_scope_voters
        agg_stats["unassigned_or_placeholder_voters"] = max(
            0, total_scope_voters - agg_stats.get("total_voters_in_households", 0)
        )
        cache_set(agg_key, agg_stats)

    total = agg_stats.get("total_households", 0)
    skip_n = (page - 1) * limit
    cursor = (
        db_v["households"]
        .find(
            q,
            {
                "_id": 1,
                "ac_number": 1,
                "part_number": 1,
                "total_voters": 1,
                "male_count": 1,
                "female_count": 1,
                "avg_age": 1,
                "house_number": 1,
            },
        )
        .sort([("ac_number", 1), ("part_number", 1), ("_id", 1)])
        .skip(skip_n)
        .limit(limit)
    )

    items = []
    for doc in cursor:
        a_no = doc["ac_number"]
        ac_info = ac_map.get(a_no, {})
        tot = doc.get("total_voters", 0)
        size_bucket = (
            "1" if tot == 1 else "2-5" if tot <= 5 else "6-14" if tot <= 14 else "15+"
        )
        is_placeholder = str(doc.get("house_number") or "").strip().upper() in PLACEHOLDER_HOUSES
        items.append(
            {
                "household_id": str(doc["_id"]),
                "ac_no": a_no,
                "ac_name": ac_info.get("ac_name"),
                "district": ac_info.get("electoral_district"),
                "part_number": doc["part_number"],
                "booth_id": f"{a_no}-{doc['part_number']}",
                "roll_year": 2026,
                "total_electors": tot,
                "male_count": doc.get("male_count", 0),
                "female_count": doc.get("female_count", 0),
                "other_or_unknown_gender": max(0, tot - doc.get("male_count", 0) - doc.get("female_count", 0)),
                "avg_age": doc.get("avg_age"),
                "size_bucket": size_bucket,
                "is_placeholder_house": is_placeholder,
            }
        )

    return {
        "privacy_mode": "de-identified",
        "pii_fields_suppressed": ["house_number", "member_epics", "voter_name", "relative_name"],
        "historical_composition_available": False,
        "summary": agg_stats,
        "pagination": pagination_meta(total, page, limit),
        "data": items,
    }


@router.get("/households/{household_id}/summary", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_household_detail_summary(household_id: str, request: Request):
    """
    Return de-identified demographic & structural relationship summary for one household.
    Identifiable family trees, voter names, EPICs, and house numbers are suppressed by policy.
    """
    if not ObjectId.is_valid(household_id):
        raise HTTPException(status_code=400, detail="Invalid household_id (must be 24-char ObjectId)")

    db_v = client[DB_ELECTORS]
    hh = db_v["households"].find_one({"_id": ObjectId(household_id)})
    if not hh:
        raise HTTPException(status_code=404, detail=f"Household '{household_id}' not found")

    epics = hh.get("member_epics") or []
    members = list(
        db_v["voters"].find(
            {"epic_number": {"$in": epics}},
            {
                "_id": 0,
                "epic_number": 1,
                "voter_name": 1,
                "relative_name": 1,
                "relative_type": 1,
                "age": 1,
                "gender": 1,
                "roll_type": 1,
            },
        )
    )

    gender_counts: Counter[str] = Counter()
    age_brackets: Counter[str] = Counter()
    rel_types: Counter[str] = Counter()
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for m in members:
        gender_counts[m.get("gender") or "Unknown"] += 1
        rel_types[m.get("relative_type") or "Unknown"] += 1
        age = m.get("age")
        if not isinstance(age, int) or age < 18 or age > 105:
            age_brackets["invalid_or_missing"] += 1
        elif age <= 25:
            age_brackets["18-25"] += 1
        elif age <= 40:
            age_brackets["26-40"] += 1
        elif age <= 60:
            age_brackets["41-60"] += 1
        else:
            age_brackets["61+"] += 1
        vn = _norm(m.get("voter_name"))
        if vn:
            by_name[vn].append(m)

    # Sort members deterministically (oldest -> youngest) before assigning M1..Mn
    members.sort(key=lambda m: (-(m.get("age") if isinstance(m.get("age"), int) else -1), m.get("epic_number") or ""))

    # Build de-identified structural family graph (no names, EPICs, or house numbers)
    anon_id = {m.get("epic_number"): f"M{idx + 1}" for idx, m in enumerate(members)}
    edges = []
    matched_sources: set[str] = set()
    ambiguous_name_matches = 0
    age_inconsistent_links = 0
    for m in members:
        rn = _norm(m.get("relative_name"))
        rt = m.get("relative_type")
        if rn and rn in by_name:
            targets = [t for t in by_name[rn] if t.get("epic_number") != m.get("epic_number")]
            if len(targets) > 1:
                ambiguous_name_matches += 1
            if targets:
                t = targets[0]
                age_ok = True
                if rt in ("Father", "Mother") and isinstance(m.get("age"), int) and isinstance(t.get("age"), int):
                    if t["age"] - m["age"] < 12:
                        age_inconsistent_links += 1
                        age_ok = False
                src_id = anon_id[m.get("epic_number")]
                matched_sources.add(src_id)
                edges.append(
                    {
                        "from": src_id,
                        "to": anon_id[t.get("epic_number")],
                        "relation": rt,
                        "confidence": "low" if (len(targets) > 1 or not age_ok) else "high",
                        "age_consistent": age_ok,
                    }
                )

    nodes = []
    for m in members:
        age = m.get("age")
        bracket = (
            "invalid"
            if not isinstance(age, int) or age < 18 or age > 105
            else "18-25"
            if age <= 25
            else "26-40"
            if age <= 40
            else "41-60"
            if age <= 60
            else "61+"
        )
        nid = anon_id[m.get("epic_number")]
        nodes.append(
            {
                "node_id": nid,
                "gender": m.get("gender") or "Unknown",
                "age_bracket": bracket,
                "relative_type": m.get("relative_type") or "Unknown",
                "matched_in_household": nid in matched_sources,
            }
        )

    ac_map = get_canonical_ac_map()
    a_no = hh.get("ac_number")
    ac_info = ac_map.get(a_no, {})
    is_placeholder = str(hh.get("house_number") or "").strip().upper() in PLACEHOLDER_HOUSES

    return {
        "household_id": household_id,
        "privacy_mode": "de-identified",
        "ac_no": a_no,
        "ac_name": ac_info.get("ac_name"),
        "district": ac_info.get("electoral_district"),
        "part_number": hh.get("part_number"),
        "booth_id": f"{a_no}-{hh.get('part_number')}",
        "roll_year": 2026,
        "total_electors": hh.get("total_voters"),
        "is_placeholder_house": is_placeholder,
        "avg_age": hh.get("avg_age"),
        "gender_distribution": dict(gender_counts),
        "age_distribution": dict(age_brackets),
        "recorded_relation_types": dict(rel_types),
        "family_tree": {
            "identifiable_tree_exposed": False,
            "deidentified_graph_exposed": True,
            "explicit_foreign_key_links_stored": False,
            "inferred_intra_household_links_count": len(edges),
            "graph_completeness_pct": round(len(edges) / len(nodes) * 100, 1) if nodes else 0.0,
            "ambiguous_name_matches": ambiguous_name_matches,
            "age_inconsistent_parent_links": age_inconsistent_links,
            "nodes": nodes,
            "edges": edges,
        },
        "historical_composition_available": False,
    }


@router.get("/historical-turnout", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_historical_turnout_analysis(
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp|municipal|vp)$"),
    ac_no: int | None = Query(None, ge=1, le=40),
    district: str | None = Query(None),
    include_pre_2008: bool = Query(False),
):
    """Year-wise and constituency-wise historical voter turnout analysis (tier-separated)."""
    col = _get_tier_col(election_type)
    q: dict[str, Any] = {
        "election_subtype": "general",
        "turnout_pct": {"$ne": None},
        "$or": [{"total_electors": {"$gt": 0}}, {"estimated_electors": {"$gt": 0}}],
    }
    if election_type == "assembly" and not include_pre_2008:
        q["delimitation"] = "post_2008"
    if ac_no is not None:
        q["ac_no"] = ac_no
    if district:
        q.update(build_election_district_filter(district, election_type, "historical"))

    yearly = list(
        col.aggregate(
            [
                {"$match": q},
                {
                    "$group": {
                        "_id": {"year": "$year", "delimitation": "$delimitation"},
                        "races": {"$sum": 1},
                        "avg_turnout_pct": {"$avg": "$turnout_pct"},
                        "min_turnout_pct": {"$min": "$turnout_pct"},
                        "max_turnout_pct": {"$max": "$turnout_pct"},
                        "total_electors": {"$sum": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                        "total_votes_polled": {"$sum": {"$ifNull": ["$total_votes_polled", "$estimated_votes_polled"]}},
                    }
                },
                {"$sort": {"_id.year": 1}},
            ]
        )
    )
    trends = [
        {
            "year": r["_id"]["year"],
            "delimitation": r["_id"].get("delimitation"),
            "races": r["races"],
            "avg_turnout_pct": round(r["avg_turnout_pct"], 2),
            "weighted_turnout_pct": round(r["total_votes_polled"] / r["total_electors"] * 100, 2)
            if r.get("total_electors") and r.get("total_votes_polled")
            else None,
            "min_turnout_pct": r["min_turnout_pct"],
            "max_turnout_pct": r["max_turnout_pct"],
            "total_electors": r["total_electors"],
            "total_votes_polled": r["total_votes_polled"],
        }
        for r in yearly
    ]

    return {
        "election_type": election_type,
        "delimitation_filter": "all" if include_pre_2008 or election_type != "assembly" else "post_2008",
        "yearly_trends": trends,
    }


@router.get("/electoral-size-trends", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_electoral_size_trends(
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp|municipal|vp)$"),
    include_pre_2008: bool = Query(False),
):
    """Average electoral unit size and turnout trends over time for a given election tier."""
    col = _get_tier_col(election_type)
    q: dict[str, Any] = {
        "election_subtype": "general",
        "$or": [{"total_electors": {"$gt": 0}}, {"estimated_electors": {"$gt": 0}}],
    }
    if election_type == "assembly" and not include_pre_2008:
        q["delimitation"] = "post_2008"

    rows = list(
        col.aggregate(
            [
                {"$match": q},
                {
                    "$group": {
                        "_id": {"year": "$year", "delimitation": "$delimitation"},
                        "units": {"$sum": 1},
                        "avg_electors": {"$avg": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                        "avg_turnout_pct": {"$avg": "$turnout_pct"},
                        "total_electors": {"$sum": {"$ifNull": ["$total_electors", "$estimated_electors"]}},
                    }
                },
                {"$sort": {"_id.year": 1}},
            ]
        )
    )
    return {
        "election_type": election_type,
        "definition": f"Mean registered electors per {election_type} constituency/ward across general elections.",
        "trends": [
            {
                "year": r["_id"]["year"],
                "delimitation": r["_id"].get("delimitation"),
                "units": r["units"],
                "avg_electors_per_unit": round(r["avg_electors"], 1),
                "total_electors": r["total_electors"],
                "avg_turnout_pct": round(r["avg_turnout_pct"], 2) if r.get("avg_turnout_pct") is not None else None,
            }
            for r in rows
        ],
    }


@router.get("/victory-margins", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_victory_margin_analysis(
    request: Request,
    election_type: str = Query("assembly", pattern="^(assembly|parliament|zp|municipal|vp)$"),
    district: str | None = Query(None),
    include_pre_2008: bool = Query(False),
):
    """Analyze victory margin trends and competitiveness bands across election years."""
    col = _get_tier_col(election_type)
    q: dict[str, Any] = {"election_subtype": "general", "margin_votes": {"$ne": None}}
    if election_type == "assembly" and not include_pre_2008:
        q["delimitation"] = "post_2008"
    if district:
        q.update(build_election_district_filter(district, election_type, "historical"))

    rows = list(
        col.aggregate(
            [
                {"$match": q},
                {
                    "$group": {
                        "_id": {"year": "$year", "delimitation": "$delimitation"},
                        "races": {"$sum": 1},
                        "avg_margin_votes": {"$avg": "$margin_votes"},
                        "avg_margin_pct": {"$avg": "$margin_pct"},
                        "min_margin_votes": {"$min": "$margin_votes"},
                        "max_margin_votes": {"$max": "$margin_votes"},
                        "close_under_5pct": {"$sum": {"$cond": [{"$lt": ["$margin_pct", 5]}, 1, 0]}},
                        "moderate_5_to_15pct": {"$sum": {"$cond": [{"$and": [{"$gte": ["$margin_pct", 5]}, {"$lte": ["$margin_pct", 15]}]}, 1, 0]}},
                        "safe_over_15pct": {"$sum": {"$cond": [{"$gt": ["$margin_pct", 15]}, 1, 0]}},
                    }
                },
                {"$sort": {"_id.year": 1}},
            ]
        )
    )
    return {
        "election_type": election_type,
        "trends": [
            {
                "year": r["_id"]["year"],
                "delimitation": r["_id"].get("delimitation"),
                "races": r["races"],
                "avg_margin_votes": round(r["avg_margin_votes"], 1),
                "avg_margin_pct": round(r["avg_margin_pct"], 2) if r.get("avg_margin_pct") is not None else None,
                "min_margin_votes": r["min_margin_votes"],
                "max_margin_votes": r["max_margin_votes"],
                "competitiveness_bands": {
                    "close_lt_5pct": r["close_under_5pct"],
                    "moderate_5_15pct": r["moderate_5_to_15pct"],
                    "safe_gt_15pct": r["safe_over_15pct"],
                },
            }
            for r in rows
        ],
    }


@router.get("/constituency-comparison", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def compare_constituencies(
    request: Request,
    ac_nos: str = Query(..., description="Comma-separated Assembly Constituency numbers (1-40), e.g. '1,11,31'"),
):
    """Compare multiple Assembly Constituencies across 2026 demographics, households, and post-2008 elections."""
    try:
        parsed_acs = sorted({int(x.strip()) for x in ac_nos.split(",") if x.strip()})
    except ValueError:
        raise HTTPException(status_code=400, detail="ac_nos must be comma-separated integers (1-40)")

    if not parsed_acs or any(a < 1 or a > 40 for a in parsed_acs):
        raise HTTPException(status_code=400, detail="Provide between 1 and 40 valid AC numbers (1-40)")
    if len(parsed_acs) > 10:
        raise HTTPException(status_code=400, detail="Compare at most 10 constituencies per request")

    db_v = client[DB_ELECTORS]
    db_e = client[DB_ELECTIONS]
    ac_map = get_canonical_ac_map()

    voter_agg = {
        r["_id"]: r
        for r in db_v["voters"].aggregate(
            [
                {"$match": {"assembly_constituency.number": {"$in": parsed_acs}}},
                {
                    "$group": {
                        "_id": "$assembly_constituency.number",
                        "total_electors": {"$sum": 1},
                        "male": {"$sum": {"$cond": [{"$eq": ["$gender", "Male"]}, 1, 0]}},
                        "female": {"$sum": {"$cond": [{"$eq": ["$gender", "Female"]}, 1, 0]}},
                        "unknown_gender": {"$sum": {"$cond": [{"$eq": ["$gender", "Unknown"]}, 1, 0]}},
                        "booths": {"$addToSet": "$part_number"},
                        "avg_age": {
                            "$avg": {
                                "$cond": [
                                    {"$and": [{"$gte": ["$age", 18]}, {"$lte": ["$age", 105]}]},
                                    "$age",
                                    None,
                                ]
                            }
                        },
                    }
                },
            ]
        )
    }

    hh_agg = {
        r["_id"]: r
        for r in db_v["households"].aggregate(
            [
                {"$match": {"ac_number": {"$in": parsed_acs}, "house_number": {"$nin": PLACEHOLDER_HOUSES}}},
                {
                    "$group": {
                        "_id": "$ac_number",
                        "households": {"$sum": 1},
                        "avg_household_size": {"$avg": "$total_voters"},
                    }
                },
            ]
        )
    }

    elec_by_ac: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for d in db_e["assembly_results"].find(
        {"ac_no": {"$in": parsed_acs}, "delimitation": "post_2008", "election_subtype": "general"},
        {
            "_id": 0,
            "ac_no": 1,
            "year": 1,
            "total_electors": 1,
            "turnout_pct": 1,
            "margin_votes": 1,
            "margin_pct": 1,
            "winner": 1,
            "runner_up": 1,
        },
    ).sort("year", 1):
        elec_by_ac[d["ac_no"]].append(d)

    comparisons = []
    for a_no in parsed_acs:
        info = ac_map.get(a_no, {})
        v = voter_agg.get(a_no, {})
        h = hh_agg.get(a_no, {})
        tot = v.get("total_electors", 0)
        comparisons.append(
            {
                "ac_no": a_no,
                "ac_name": info.get("ac_name"),
                "electoral_district": info.get("electoral_district"),
                "election_district": info.get("election_district"),
                "roll_2026": {
                    "total_electors": tot,
                    "total_booths": len(v.get("booths") or []),
                    "male_pct": round(v.get("male", 0) / tot * 100, 2) if tot else 0.0,
                    "female_pct": round(v.get("female", 0) / tot * 100, 2) if tot else 0.0,
                    "avg_age": round(v["avg_age"], 2) if v.get("avg_age") else None,
                    "households": h.get("households", 0),
                    "avg_household_size": round(h["avg_household_size"], 2) if h.get("avg_household_size") else None,
                },
                "assembly_elections_post_2008": elec_by_ac.get(a_no, []),
            }
        )

    return {"count": len(comparisons), "constituencies": comparisons}

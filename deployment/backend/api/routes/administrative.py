"""Layer 1: Administrative hierarchy endpoints (State, Districts, Constituencies, Municipalities)."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from ..config import DB_ELECTIONS, DB_ELECTORS, RATE_LIMIT
from ..db import (
    KUSHAVATI_TALUKAS,
    MUNICIPALITY_AC_MAP,
    cache_get,
    cache_set,
    client,
    get_canonical_ac_map,
    resolve_ac_numbers_for_district,
)
from ..security import limiter, pagination_meta, verify_api_key

router = APIRouter(prefix="/api/administrative", tags=["Administrative"])


@router.get("/state", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_state(request: Request):
    """Return Goa state administrative overview and boundary availability status."""
    cached = cache_get("admin:state")
    if cached is not None:
        return cached

    db_v = client[DB_ELECTORS]
    db_e = client[DB_ELECTIONS]
    total_voters = db_v["voters"].count_documents({})
    total_booths = db_v["booth_stats"].count_documents({})
    total_households = db_v["households"].count_documents({})
    electoral_districts = sorted(d for d in db_v["voters"].distinct("district") if d)
    election_districts = sorted(d for d in db_e["assembly_results"].distinct("district") if d)
    municipal_count = len(db_e["municipal_results"].distinct("body_name"))

    payload = {
        "state": "Goa",
        "state_code": "S05",
        "total_assembly_constituencies": 40,
        "total_parliamentary_constituencies": 2,
        "total_polling_stations": total_booths,
        "total_electors_2026_roll": total_voters,
        "total_households": total_households,
        "municipal_bodies_in_elections_db": municipal_count,
        "electoral_roll_districts": electoral_districts,
        "election_results_districts": election_districts,
        "district_mapping_note": (
            "goa_electors_db.voters assigns ACs 36-40 (Quepem, Curchorem, Sanvordem, Sanguem, Canacona) "
            "to 'Kushavati', whereas goa_elections_db assigns all 20 South Goa ACs (20-40) to 'South Goa'."
        ),
        "boundary_geometry": None,
        "boundary_available": False,
        "boundary_limitation": "Official state/district/AC GeoJSON polygons are not stored in MongoDB.",
    }
    cache_set("admin:state", payload)
    return payload


@router.get("/districts", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_districts(
    request: Request,
    scheme: str = Query(
        "electoral",
        pattern="^(electoral|elections)$",
        description="'electoral' uses 3 districts from 2026 roll (North Goa, South Goa, Kushavati); 'elections' uses 2 historical districts.",
    ),
):
    """Return Goa districts with AC mappings, booth counts, and elector totals."""
    cache_key = f"admin:districts:{scheme}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    db_v = client[DB_ELECTORS]
    ac_map = get_canonical_ac_map()

    ac_stats = {
        row["_id"]: row
        for row in db_v["voters"].aggregate(
            [
                {
                    "$group": {
                        "_id": "$assembly_constituency.number",
                        "voters": {"$sum": 1},
                        "booths": {"$addToSet": "$part_number"},
                    }
                }
            ]
        )
    }

    grouped: dict[str, dict[str, Any]] = {}
    dist_key = "electoral_district" if scheme == "electoral" else "election_district"
    for ac_no in sorted(ac_map):
        info = ac_map[ac_no]
        dist = info.get(dist_key) or "Unknown"
        bucket = grouped.setdefault(
            dist,
            {
                "district": dist,
                "scheme": scheme,
                "parent_state": "Goa",
                "ac_numbers": [],
                "constituencies": [],
                "total_booths": 0,
                "total_electors": 0,
                "boundary_geometry": None,
                "boundary_available": False,
            },
        )
        st = ac_stats.get(ac_no, {"voters": 0, "booths": []})
        bucket["ac_numbers"].append(ac_no)
        bucket["constituencies"].append({"ac_no": ac_no, "ac_name": info["ac_name"]})
        bucket["total_booths"] += len(st["booths"])
        bucket["total_electors"] += st["voters"]

    districts = sorted(grouped.values(), key=lambda x: min(x["ac_numbers"]) if x["ac_numbers"] else 999)
    for d in districts:
        d["ac_count"] = len(d["ac_numbers"])

    payload = {
        "scheme": scheme,
        "count": len(districts),
        "data": districts,
    }
    cache_set(cache_key, payload)
    return payload


@router.get("/constituencies", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_constituencies(
    request: Request,
    district: str | None = Query(None, description="Filter by district (North Goa, South Goa, Kushavati)"),
    pc_no: int | None = Query(None, ge=1, le=2, description="Filter by Parliamentary Constituency (1=North Goa, 2=South Goa)"),
    q: str | None = Query(None, description="Search constituency name"),
    page: int = Query(1, ge=1),
    limit: int = Query(40, ge=1, le=100),
):
    """Return Assembly Constituencies (post-2008 canonical names) with booth & elector counts."""
    ac_map = get_canonical_ac_map()
    db_v = client[DB_ELECTORS]

    cached_stats = cache_get("admin:ac_stats")
    if cached_stats is None:
        cached_stats = {
            row["_id"]: {
                "total_electors": row["total_electors"],
                "total_booths": len(row["booths"]),
            }
            for row in db_v["voters"].aggregate(
                [
                    {
                        "$group": {
                            "_id": "$assembly_constituency.number",
                            "total_electors": {"$sum": 1},
                            "booths": {"$addToSet": "$part_number"},
                        }
                    }
                ]
            )
        }
        cache_set("admin:ac_stats", cached_stats)

    items = []
    allowed_acs = set(resolve_ac_numbers_for_district(district, "electoral") or []) if district else None
    if district and not allowed_acs:
        allowed_acs = set(resolve_ac_numbers_for_district(district, "elections") or [])

    for ac_no in sorted(ac_map):
        info = ac_map[ac_no]
        if allowed_acs is not None and ac_no not in allowed_acs:
            continue
        if pc_no is not None and info.get("pc_no") != pc_no:
            continue
        if q and q.strip().lower() not in info["ac_name"].lower():
            continue
        st = cached_stats.get(ac_no, {"total_electors": 0, "total_booths": 0})
        items.append(
            {
                "ac_no": ac_no,
                "ac_name": info["ac_name"],
                "voters_raw_ac_name": info["voters_raw_ac_name"],
                "name_normalized": info["ac_name"] != info["voters_raw_ac_name"],
                "electoral_district": info["electoral_district"],
                "election_district": info["election_district"],
                "pc_no": info["pc_no"],
                "pc_name": info["pc_name"],
                "reservation": info["reservation"],
                "parent_state": "Goa",
                "total_booths": st["total_booths"],
                "total_electors": st["total_electors"],
                "boundary_geometry": None,
                "boundary_available": False,
            }
        )

    total = len(items)
    start = (page - 1) * limit
    sliced = items[start : start + limit]
    return {
        "pagination": pagination_meta(total, page, limit),
        "delimitation": "post_2008",
        "data": sliced,
    }


@router.get("/municipalities", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_municipalities(
    request: Request,
    district: str | None = Query(None, description="Filter by district (North Goa, South Goa, or Kushavati)"),
    district_scheme: str = Query("electoral", pattern="^(electoral|elections)$"),
    ac_no: int | None = Query(None, ge=1, le=40, description="Filter municipalities overlapping this Assembly Constituency"),
    taluka: str | None = Query(None, description="Filter by taluka"),
    q: str | None = Query(None, description="Search municipality name"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
):
    """Return municipal bodies with canonical AC associations and Kushavati district mapping."""
    cache_key = "admin:municipalities_all_v2"
    all_bodies = cache_get(cache_key)
    if all_bodies is None:
        db_e = client[DB_ELECTIONS]
        ac_map = get_canonical_ac_map()
        kushavati_tals = {t.lower() for t in KUSHAVATI_TALUKAS}
        agg = list(
            db_e["municipal_results"].aggregate(
                [
                    {
                        "$group": {
                            "_id": {
                                "body_name": "$body_name",
                                "body_short": "$body_short",
                                "body_type": "$body_type",
                                "district": "$district",
                                "taluka": "$taluka",
                            },
                            "years": {"$addToSet": "$year"},
                            "wards": {"$addToSet": "$ward_no"},
                            "total_race_records": {"$sum": 1},
                        }
                    },
                    {"$sort": {"_id.body_name": 1}},
                ]
            )
        )
        all_bodies = []
        for row in agg:
            meta = row["_id"]
            b_short = meta["body_short"]
            tal = meta["taluka"] or ""
            hist_dist = meta["district"]
            elec_dist = "Kushavati" if tal.lower() in kushavati_tals else hist_dist
            ac_nos = MUNICIPALITY_AC_MAP.get(b_short, [])
            all_bodies.append(
                {
                    "municipality_id": b_short.lower().replace(" ", "_"),
                    "body_name": meta["body_name"],
                    "body_short": b_short,
                    "body_type": meta["body_type"],
                    "electoral_district": elec_dist,
                    "historical_district": hist_dist,
                    "taluka": tal,
                    "parent_state": "Goa",
                    "ac_nos": ac_nos,
                    "constituencies": [
                        {"ac_no": a, "ac_name": ac_map.get(a, {}).get("ac_name")}
                        for a in ac_nos
                    ],
                    "ac_mapping_available": len(ac_nos) > 0,
                    "ward_level_ac_mapping_available": len(ac_nos) == 1,
                    "ward_count": len(row["wards"]),
                    "election_years": sorted(y for y in row["years"] if y is not None),
                    "total_race_records": row["total_race_records"],
                    "booth_mapping_available": False,
                    "boundary_geometry": None,
                    "boundary_available": False,
                }
            )
        cache_set(cache_key, all_bodies)

    filtered = []
    for m in all_bodies:
        if district:
            target_d = m["electoral_district"] if district_scheme == "electoral" else m["historical_district"]
            if (target_d or "").lower() != district.strip().lower():
                continue
        if ac_no is not None and ac_no not in m["ac_nos"]:
            continue
        if taluka and (m["taluka"] or "").lower() != taluka.strip().lower():
            continue
        if q and q.strip().lower() not in m["body_name"].lower():
            continue
        filtered.append(m)

    total = len(filtered)
    start = (page - 1) * limit
    return {
        "pagination": pagination_meta(total, page, limit),
        "district_scheme": district_scheme,
        "limitation": "AC associations are mapped at body level; ward-level splits for multi-AC urban bodies (CCP, Margao, Mormugao) and boundary GeoJSON await spatial files.",
        "data": filtered[start : start + limit],
    }

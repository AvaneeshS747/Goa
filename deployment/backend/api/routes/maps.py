"""Layer 6: Map summary endpoints (booth-wise and constituency-wise summaries)."""

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..config import DB_ELECTIONS, DB_ELECTORS, RATE_LIMIT
from ..db import (
    cache_get,
    cache_set,
    client,
    get_canonical_ac_map,
    resolve_ac_numbers_for_district,
)
from ..security import limiter, pagination_meta, verify_api_key
from .electoral import _format_gender_pct, _gender_age_projection_group

router = APIRouter(prefix="/api/maps", tags=["Map Summaries"])


@router.get("/booth-summary", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_map_booth_summary(
    request: Request,
    district: str | None = Query(None),
    ac_no: int | None = Query(None, ge=1, le=40),
    part_number: int | None = Query(None, ge=1),
    bbox: str | None = Query(None, description="Optional minLon,minLat,maxLon,maxLat (not applied because booth coordinates are absent)"),
    page: int = Query(1, ge=1),
    limit: int = Query(100, ge=1, le=500),
):
    """Return booth-wise summary payload for map visualization (explicitly flagging missing coordinates & booth election history)."""
    cache_key = "maps:booth_summary_all"
    all_booths = cache_get(cache_key)
    if all_booths is None:
        db_v = client[DB_ELECTORS]
        ac_map = get_canonical_ac_map()
        bs_lookup = {
            (d["ac_number"], d["part_number"]): d
            for d in db_v["booth_stats"].find({}, {"_id": 0})
        }
        hh_lookup = {
            (r["_id"]["ac_no"], r["_id"]["part_number"]): {
                "count": r["count"],
                "avg_size": round(r["avg_size"], 2) if r.get("avg_size") else None,
            }
            for r in db_v["households"].aggregate(
                [
                    {"$match": {"house_number": {"$nin": ["", "-", "--", "NA", "N/A", "NONE", "NIL", "0", "00"]}}},
                    {"$group": {"_id": {"ac_no": "$ac_number", "part_number": "$part_number"}, "count": {"$sum": 1}, "avg_size": {"$avg": "$total_voters"}}},
                ]
            )
        }
        pipeline = [
            *_gender_age_projection_group({"ac_no": "$assembly_constituency.number", "part_number": "$part_number"}),
            {"$sort": {"_id.ac_no": 1, "_id.part_number": 1}},
        ]
        all_booths = []
        for row in db_v["voters"].aggregate(pipeline, allowDiskUse=True):
            a_no = row["_id"]["ac_no"]
            p_no = row["_id"]["part_number"]
            info = ac_map.get(a_no, {})
            bs = bs_lookup.get((a_no, p_no), {})
            hh = hh_lookup.get((a_no, p_no), {})
            avg_age = (
                round(row["valid_age_sum"] / row["valid_age_count"], 2)
                if row["valid_age_count"] > 0
                else None
            )
            all_booths.append(
                {
                    "booth_id": f"{a_no}-{p_no}",
                    "ac_no": a_no,
                    "ac_name": info.get("ac_name"),
                    "district": info.get("electoral_district"),
                    "part_number": p_no,
                    "polling_station_name": None,
                    "coordinates": None,
                    "geometry": None,
                    "total_electors": row["total_electors"],
                    "unique_houses_count": bs.get("unique_houses_count"),
                    "clean_households_count": hh.get("count", 0),
                    "avg_household_size": hh.get("avg_size"),
                    "gender_distribution": {
                        "male": row["male"],
                        "female": row["female"],
                        "third_gender": row["third_gender"],
                        "unknown": row["gender_unknown"],
                        **_format_gender_pct(row),
                    },
                    "age_distribution": {
                        "18-25": row["age_18_25"],
                        "26-40": row["age_26_40"],
                        "41-60": row["age_41_60"],
                        "61+": row["age_61_plus"],
                        "avg_age": avg_age,
                    },
                    "new_voters": None,
                    "historical_turnout": None,
                    "historical_results": None,
                }
            )
        cache_set(cache_key, all_booths)

    filtered = all_booths
    if district:
        acs = set(resolve_ac_numbers_for_district(district, "electoral") or resolve_ac_numbers_for_district(district, "elections") or [])
        if not acs:
            raise HTTPException(status_code=400, detail=f"Unknown district '{district}'")
        filtered = [b for b in filtered if b["ac_no"] in acs]
    if ac_no is not None:
        filtered = [b for b in filtered if b["ac_no"] == ac_no]
    if part_number is not None:
        filtered = [b for b in filtered if b["part_number"] == part_number]

    total = len(filtered)
    start = (page - 1) * limit
    return {
        "layer": "map_summaries.booth_summary",
        "geospatial_status": {
            "coordinates_available": False,
            "bbox_requested": bbox,
            "bbox_applied": False,
            "reason": "Polling station coordinates (lat/lon) and names are absent in MongoDB.",
        },
        "missing_subfields": ["polling_station_name", "coordinates", "new_voters", "historical_turnout", "historical_results"],
        "pagination": pagination_meta(total, page, limit),
        "data": filtered[start : start + limit],
    }


@router.get("/constituency-summary", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_map_constituency_summary(
    request: Request,
    district: str | None = Query(None),
    ac_no: int | None = Query(None, ge=1, le=40),
):
    """Return constituency-wise summary combining 2026 demographics with 2012-2022 Assembly & 2024 LS segment history."""
    cache_key = "maps:constituency_summary_all"
    all_acs = cache_get(cache_key)
    if all_acs is None:
        db_v = client[DB_ELECTORS]
        db_e = client[DB_ELECTIONS]
        ac_map = get_canonical_ac_map()

        # Voter demographics per AC
        voter_by_ac = {}
        pipeline = [
            *_gender_age_projection_group("$assembly_constituency.number"),
            {"$sort": {"_id": 1}},
        ]
        for row in db_v["voters"].aggregate(pipeline, allowDiskUse=True):
            voter_by_ac[row["_id"]] = row

        # Booth & household counts per AC
        booths_by_ac = {
            r["_id"]: r["count"]
            for r in db_v["booth_stats"].aggregate([{"$group": {"_id": "$ac_number", "count": {"$sum": 1}}}])
        }
        hh_by_ac = {
            r["_id"]: {
                "count": r["count"],
                "avg_household_size": round(r["avg_size"], 2) if r.get("avg_size") else None,
            }
            for r in db_v["households"].aggregate(
                [
                    {"$match": {"house_number": {"$nin": ["", "-", "--", "NA", "N/A", "NONE", "NIL", "0", "00"]}}},
                    {"$group": {"_id": "$ac_number", "count": {"$sum": 1}, "avg_size": {"$avg": "$total_voters"}}},
                ]
            )
        }

        # Post-2008 general Assembly history per AC (2012, 2017, 2022)
        races_by_ac: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for doc in db_e["assembly_results"].find(
            {"delimitation": "post_2008", "election_subtype": "general"},
            {
                "_id": 0, "ac_no": 1, "year": 1, "total_electors": 1,
                "total_votes_polled": 1, "turnout_pct": 1,
                "margin_votes": 1, "margin_pct": 1,
                "winner": 1, "runner_up": 1,
            },
        ).sort("year", -1):
            races_by_ac[doc["ac_no"]].append(doc)

        # 2024 Parliament AC segment leads
        ls24_by_ac: dict[int, dict[str, Any]] = {}
        for pc_doc in db_e["parliament_results"].find({"year": 2024}, {"ac_segment_leads": 1, "pc_name": 1, "_id": 0}):
            for seg in pc_doc.get("ac_segment_leads") or []:
                seg_copy = dict(seg)
                if (
                    seg_copy.get("margin_votes") is None
                    and isinstance(seg_copy.get("leading_votes"), int)
                    and isinstance(seg_copy.get("runner_up_votes"), int)
                ):
                    seg_copy["margin_votes"] = seg_copy["leading_votes"] - seg_copy["runner_up_votes"]
                ls24_by_ac[seg_copy["ac_no"]] = {"pc_name": pc_doc.get("pc_name"), **seg_copy}

        all_acs = []
        for a_no in sorted(ac_map):
            info = ac_map[a_no]
            v = voter_by_ac.get(a_no, {})
            races = races_by_ac.get(a_no, [])
            turnouts = [r["turnout_pct"] for r in races if isinstance(r.get("turnout_pct"), (int, float))]
            electors_hist = [r["total_electors"] for r in races if isinstance(r.get("total_electors"), int)]
            margins = [r["margin_votes"] for r in races if isinstance(r.get("margin_votes"), int)]
            latest = races[0] if races else {}
            tot = v.get("total_electors", 0)
            avg_age = (
                round(v["valid_age_sum"] / v["valid_age_count"], 2)
                if v.get("valid_age_count", 0) > 0
                else None
            )

            all_acs.append(
                {
                    "ac_no": a_no,
                    "ac_name": info.get("ac_name"),
                    "electoral_district": info.get("electoral_district"),
                    "election_district": info.get("election_district"),
                    "pc_no": info.get("pc_no"),
                    "pc_name": info.get("pc_name"),
                    "total_polling_stations": booths_by_ac.get(a_no, 0),
                    "total_households": hh_by_ac.get(a_no, {}).get("count", 0),
                    "avg_household_size": hh_by_ac.get(a_no, {}).get("avg_household_size"),
                    "total_electors": tot,
                    "gender_distribution": {
                        "male": v.get("male", 0),
                        "female": v.get("female", 0),
                        "third_gender": v.get("third_gender", 0),
                        "unknown": v.get("gender_unknown", 0),
                        **(_format_gender_pct(v) if v else {}),
                    },
                    "age_distribution": {
                        "18-25": v.get("age_18_25", 0),
                        "26-40": v.get("age_26_40", 0),
                        "41-60": v.get("age_41_60", 0),
                        "61+": v.get("age_61_plus", 0),
                        "avg_age": avg_age,
                    },
                    "new_voters": None,
                    "historical_elections_summary": {
                        "delimitation": "post_2008",
                        "years_covered": [r["year"] for r in races],
                        "avg_turnout_pct": round(sum(turnouts) / len(turnouts), 2) if turnouts else None,
                        "avg_electoral_size": round(sum(electors_hist) / len(electors_hist), 1) if electors_hist else None,
                        "avg_margin_votes": round(sum(margins) / len(margins), 1) if margins else None,
                        "latest_assembly_2022": latest,
                        "lok_sabha_2024_segment_lead": ls24_by_ac.get(a_no),
                    },
                    "geometry": None,
                    "boundary_available": False,
                }
            )
        cache_set(cache_key, all_acs)

    filtered = all_acs
    if district:
        acs = set(resolve_ac_numbers_for_district(district, "electoral") or resolve_ac_numbers_for_district(district, "elections") or [])
        if not acs:
            raise HTTPException(status_code=400, detail=f"Unknown district '{district}'")
        filtered = [a for a in filtered if a["ac_no"] in acs]
    if ac_no is not None:
        filtered = [a for a in filtered if a["ac_no"] == ac_no]

    return {
        "layer": "map_summaries.constituency_summary",
        "geospatial_status": {
            "boundary_available": False,
            "reason": "Official Assembly Constituency GeoJSON boundaries are not stored in MongoDB.",
        },
        "missing_subfields": ["new_voters", "geometry"],
        "count": len(filtered),
        "data": filtered,
    }

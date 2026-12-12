"""Layer 2: Electoral data endpoints (Booths, Summary, Gender, Age, New Voters)."""

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..config import DB_ELECTORS, RATE_LIMIT
from ..db import (
    cache_get,
    cache_set,
    client,
    get_canonical_ac_map,
    resolve_ac_numbers_for_district,
)
from ..security import limiter, pagination_meta, unavailable_response, verify_api_key

router = APIRouter(prefix="/api/electoral", tags=["Electoral"])


def _build_voter_match(
    district: str | None = None,
    ac_no: int | None = None,
    part_number: int | None = None,
    roll_type: str | None = None,
    gender: str | None = None,
    age_group: str | None = None,
) -> dict[str, Any]:
    match: dict[str, Any] = {}
    if district:
        acs = resolve_ac_numbers_for_district(district, "electoral")
        if acs is None:
            # Fallback to election district mapping (e.g. South Goa including Kushavati ACs)
            acs = resolve_ac_numbers_for_district(district, "elections")
        if acs is None:
            raise HTTPException(status_code=400, detail=f"Unknown district '{district}'")
        match["assembly_constituency.number"] = {"$in": acs}
    if ac_no is not None:
        if "assembly_constituency.number" in match:
            allowed = set(match["assembly_constituency.number"]["$in"])
            if ac_no not in allowed:
                match["assembly_constituency.number"] = -1
            else:
                match["assembly_constituency.number"] = ac_no
        else:
            match["assembly_constituency.number"] = ac_no
    if part_number is not None:
        match["part_number"] = part_number
    if roll_type:
        match["roll_type"] = roll_type
    if gender:
        g_map = {
            "male": "Male",
            "female": "Female",
            "unknown": "Unknown",
            "third gender": "Third gender",
            "third_gender": "Third gender",
        }
        norm_g = g_map.get(gender.strip().lower())
        if not norm_g:
            raise HTTPException(status_code=400, detail=f"Invalid gender filter '{gender}'")
        match["gender"] = norm_g
    if age_group:
        ag = age_group.strip().lower()
        if ag == "18-25":
            match["age"] = {"$gte": 18, "$lte": 25}
        elif ag == "26-40":
            match["age"] = {"$gte": 26, "$lte": 40}
        elif ag == "41-60":
            match["age"] = {"$gte": 41, "$lte": 60}
        elif ag in {"60+", "61+"}:
            match["age"] = {"$gte": 61, "$lte": 120}
        elif ag == "invalid":
            match["$or"] = [{"age": None}, {"age": {"$lt": 18}}, {"age": {"$gt": 105}}]
        else:
            raise HTTPException(
                status_code=400,
                detail="Invalid age_group. Allowed: 18-25, 26-40, 41-60, 61+, invalid",
            )
    return match


def _gender_age_projection_group(id_expr: Any) -> list[dict[str, Any]]:
    return [
        {
            "$group": {
                "_id": id_expr,
                "total_electors": {"$sum": 1},
                "active_electors": {"$sum": {"$cond": [{"$eq": ["$status", "ACTIVE"]}, 1, 0]}},
                "male": {"$sum": {"$cond": [{"$eq": ["$gender", "Male"]}, 1, 0]}},
                "female": {"$sum": {"$cond": [{"$eq": ["$gender", "Female"]}, 1, 0]}},
                "third_gender": {"$sum": {"$cond": [{"$eq": ["$gender", "Third gender"]}, 1, 0]}},
                "gender_unknown": {"$sum": {"$cond": [{"$eq": ["$gender", "Unknown"]}, 1, 0]}},
                "age_18_25": {"$sum": {"$cond": [{"$and": [{"$gte": ["$age", 18]}, {"$lte": ["$age", 25]}]}, 1, 0]}},
                "age_26_40": {"$sum": {"$cond": [{"$and": [{"$gte": ["$age", 26]}, {"$lte": ["$age", 40]}]}, 1, 0]}},
                "age_41_60": {"$sum": {"$cond": [{"$and": [{"$gte": ["$age", 41]}, {"$lte": ["$age", 60]}]}, 1, 0]}},
                "age_61_plus": {"$sum": {"$cond": [{"$and": [{"$gte": ["$age", 61]}, {"$lte": ["$age", 105]}]}, 1, 0]}},
                "age_under_18": {"$sum": {"$cond": [{"$and": [{"$ne": ["$age", None]}, {"$lt": ["$age", 18]}]}, 1, 0]}},
                "age_over_105": {"$sum": {"$cond": [{"$gt": ["$age", 105]}, 1, 0]}},
                "age_missing": {"$sum": {"$cond": [{"$eq": ["$age", None]}, 1, 0]}},
                "valid_age_sum": {
                    "$sum": {
                        "$cond": [
                            {"$and": [{"$gte": ["$age", 18]}, {"$lte": ["$age", 105]}]},
                            "$age",
                            0,
                        ]
                    }
                },
                "valid_age_count": {
                    "$sum": {
                        "$cond": [
                            {"$and": [{"$gte": ["$age", 18]}, {"$lte": ["$age", 105]}]},
                            1,
                            0,
                        ]
                    }
                },
            }
        }
    ]


def _format_gender_pct(row: dict[str, Any]) -> dict[str, float]:
    tot = row["total_electors"] or 0
    if tot == 0:
        return {"male_pct": 0.0, "female_pct": 0.0, "third_gender_pct": 0.0, "unknown_pct": 0.0}
    return {
        "male_pct": round(row["male"] / tot * 100, 2),
        "female_pct": round(row["female"] / tot * 100, 2),
        "third_gender_pct": round(row["third_gender"] / tot * 100, 4),
        "unknown_pct": round(row["gender_unknown"] / tot * 100, 2),
    }


@router.get("/booths", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_booths(
    request: Request,
    district: str | None = Query(None),
    ac_no: int | None = Query(None, ge=1, le=40),
    part_number: int | None = Query(None, ge=1),
    roll_type: str | None = Query(None),
    gender: str | None = Query(None),
    age_group: str | None = Query(None),
    min_electors: int | None = Query(None, ge=0),
    max_electors: int | None = Query(None, ge=0),
    sort_by: str = Query("booth_id", pattern="^(booth_id|total_electors|avg_age|part_number)$"),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=500),
):
    """Return paginated polling station (booth) records with demographics and location gap flags."""
    match = _build_voter_match(district, ac_no, part_number, roll_type, gender, age_group)
    cache_key = f"electoral:booths:{json.dumps(match, sort_keys=True)}"
    all_booths = cache_get(cache_key)

    if all_booths is None:
        db_v = client[DB_ELECTORS]
        ac_map = get_canonical_ac_map()

        bs_lookup = {
            (d["ac_number"], d["part_number"]): d
            for d in db_v["booth_stats"].find({}, {"_id": 0})
        }

        pipeline: list[dict[str, Any]] = []
        if match:
            pipeline.append({"$match": match})
        pipeline.extend(
            _gender_age_projection_group(
                {"ac_no": "$assembly_constituency.number", "part_number": "$part_number"}
            )
        )
        pipeline.append({"$sort": {"_id.ac_no": 1, "_id.part_number": 1}})

        all_booths = []
        for row in db_v["voters"].aggregate(pipeline, allowDiskUse=True):
            a_no = row["_id"]["ac_no"]
            p_no = row["_id"]["part_number"]
            ac_info = ac_map.get(a_no, {})
            bs = bs_lookup.get((a_no, p_no), {})
            avg_age = (
                round(row["valid_age_sum"] / row["valid_age_count"], 2)
                if row["valid_age_count"] > 0
                else None
            )
            all_booths.append(
                {
                    "booth_id": f"{a_no}-{p_no}",
                    "ac_no": a_no,
                    "ac_name": ac_info.get("ac_name"),
                    "district": ac_info.get("electoral_district"),
                    "election_district": ac_info.get("election_district"),
                    "part_number": p_no,
                    "polling_station_name": None,
                    "address": None,
                    "latitude": None,
                    "longitude": None,
                    "coordinates_available": False,
                    "total_electors": row["total_electors"],
                    "active_electors": row["active_electors"],
                    "unique_houses_count": bs.get("unique_houses_count"),
                    "gender": {
                        "male": row["male"],
                        "female": row["female"],
                        "third_gender": row["third_gender"],
                        "unknown": row["gender_unknown"],
                        **_format_gender_pct(row),
                    },
                    "age": {
                        "18-25": row["age_18_25"],
                        "26-40": row["age_26_40"],
                        "41-60": row["age_41_60"],
                        "61+": row["age_61_plus"],
                        "under_18_invalid": row["age_under_18"],
                        "over_105_invalid": row["age_over_105"],
                        "missing": row["age_missing"],
                        "avg_age": avg_age,
                    },
                }
            )
        cache_set(cache_key, all_booths)

    filtered = all_booths
    if min_electors is not None:
        filtered = [b for b in filtered if b["total_electors"] >= min_electors]
    if max_electors is not None:
        filtered = [b for b in filtered if b["total_electors"] <= max_electors]

    reverse = sort_dir == "desc"
    if sort_by == "booth_id":
        filtered = sorted(filtered, key=lambda x: (x["ac_no"], x["part_number"]), reverse=reverse)
    elif sort_by == "part_number":
        filtered = sorted(filtered, key=lambda x: (x["part_number"], x["ac_no"]), reverse=reverse)
    elif sort_by == "total_electors":
        filtered = sorted(filtered, key=lambda x: x["total_electors"], reverse=reverse)
    elif sort_by == "avg_age":
        filtered = sorted(filtered, key=lambda x: x["age"]["avg_age"] or 0.0, reverse=reverse)

    total = len(filtered)
    start = (page - 1) * limit
    return {
        "pagination": pagination_meta(total, page, limit),
        "location_metadata_note": "Polling station names, addresses, and lat/lon coordinates are not stored in MongoDB.",
        "data": filtered[start : start + limit],
    }


@router.get("/booths/{booth_id}", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_booth_detail(booth_id: str, request: Request):
    """Return detailed statistics for a single booth (format: '{ac_no}-{part_number}', e.g. '11-1')."""
    parts = booth_id.split("-")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise HTTPException(
            status_code=400,
            detail="Invalid booth_id format. Expected '{ac_no}-{part_number}', e.g. '11-1'.",
        )
    ac_no, part_no = int(parts[0]), int(parts[1])

    db_v = client[DB_ELECTORS]
    ac_map = get_canonical_ac_map()
    pipeline = [
        {"$match": {"assembly_constituency.number": ac_no, "part_number": part_no}},
        *_gender_age_projection_group(None),
    ]
    rows = list(db_v["voters"].aggregate(pipeline))
    if not rows:
        raise HTTPException(status_code=404, detail=f"Booth '{booth_id}' not found")
    row = rows[0]
    bs = db_v["booth_stats"].find_one({"ac_number": ac_no, "part_number": part_no}, {"_id": 0})
    hh_count = db_v["households"].count_documents({"ac_number": ac_no, "part_number": part_no})
    roll_breakdown = list(
        db_v["voters"].aggregate(
            [
                {"$match": {"assembly_constituency.number": ac_no, "part_number": part_no}},
                {"$group": {"_id": "$roll_type", "count": {"$sum": 1}}},
            ]
        )
    )

    ac_info = ac_map.get(ac_no, {})
    avg_age = (
        round(row["valid_age_sum"] / row["valid_age_count"], 2)
        if row["valid_age_count"] > 0
        else None
    )
    return {
        "booth_id": booth_id,
        "ac_no": ac_no,
        "ac_name": ac_info.get("ac_name"),
        "district": ac_info.get("electoral_district"),
        "election_district": ac_info.get("election_district"),
        "part_number": part_no,
        "polling_station_name": None,
        "address": None,
        "latitude": None,
        "longitude": None,
        "coordinates_available": False,
        "total_electors": row["total_electors"],
        "active_electors": row["active_electors"],
        "households_count": hh_count,
        "roll_types": {r["_id"]: r["count"] for r in roll_breakdown},
        "gender": {
            "male": row["male"],
            "female": row["female"],
            "third_gender": row["third_gender"],
            "unknown": row["gender_unknown"],
            **_format_gender_pct(row),
        },
        "age": {
            "18-25": row["age_18_25"],
            "26-40": row["age_26_40"],
            "41-60": row["age_41_60"],
            "61+": row["age_61_plus"],
            "under_18_invalid": row["age_under_18"],
            "over_105_invalid": row["age_over_105"],
            "missing": row["age_missing"],
            "avg_age": avg_age,
        },
        "booth_stats_snapshot": bs,
    }


@router.get("/summary", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_electoral_summary(
    request: Request,
    district: str | None = Query(None),
    ac_no: int | None = Query(None, ge=1, le=40),
    roll_type: str | None = Query(None),
    gender: str | None = Query(None),
    age_group: str | None = Query(None),
):
    """Return aggregate elector counts, booth counts, gender and age breakdowns."""
    match = _build_voter_match(district, ac_no, None, roll_type, gender, age_group)
    cache_key = f"electoral:summary:{json.dumps(match, sort_keys=True)}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    db_v = client[DB_ELECTORS]
    pipeline: list[dict[str, Any]] = []
    if match:
        pipeline.append({"$match": match})
    pipeline.extend(_gender_age_projection_group(None))
    rows = list(db_v["voters"].aggregate(pipeline, allowDiskUse=True))
    row = rows[0] if rows else {
        "total_electors": 0, "active_electors": 0, "male": 0, "female": 0,
        "third_gender": 0, "gender_unknown": 0, "age_18_25": 0, "age_26_40": 0,
        "age_41_60": 0, "age_61_plus": 0, "age_under_18": 0, "age_over_105": 0,
        "age_missing": 0, "valid_age_sum": 0, "valid_age_count": 0,
    }

    booth_match: dict[str, Any] = {}
    if "assembly_constituency.number" in match:
        booth_match["ac_number"] = match["assembly_constituency.number"]
    total_booths = db_v["booth_stats"].count_documents(booth_match)
    total_households = db_v["households"].count_documents(booth_match)
    avg_age = (
        round(row["valid_age_sum"] / row["valid_age_count"], 2)
        if row["valid_age_count"] > 0
        else None
    )

    payload = {
        "filters": {
            "district": district,
            "ac_no": ac_no,
            "roll_type": roll_type,
            "gender": gender,
            "age_group": age_group,
        },
        "roll_year": 2026,
        "total_electors": row["total_electors"],
        "active_electors": row["active_electors"],
        "total_booths": total_booths,
        "total_households": total_households,
        "gender": {
            "male": row["male"],
            "female": row["female"],
            "third_gender": row["third_gender"],
            "unknown": row["gender_unknown"],
            **_format_gender_pct(row),
        },
        "age": {
            "18-25": row["age_18_25"],
            "26-40": row["age_26_40"],
            "41-60": row["age_41_60"],
            "61+": row["age_61_plus"],
            "young_voters_18_25": row["age_18_25"],
            "senior_voters_61_plus": row["age_61_plus"],
            "under_18_invalid": row["age_under_18"],
            "over_105_invalid": row["age_over_105"],
            "missing": row["age_missing"],
            "avg_age": avg_age,
        },
        "new_voters_available": False,
    }
    cache_set(cache_key, payload)
    return payload


@router.get("/gender-distribution", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_gender_distribution(
    request: Request,
    group_by: str = Query("ac", pattern="^(state|district|ac|booth)$"),
    district: str | None = Query(None),
    ac_no: int | None = Query(None, ge=1, le=40),
    roll_type: str | None = Query(None),
    age_group: str | None = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(100, ge=1, le=500),
):
    """Return gender counts and percentages grouped by state, district, AC, or booth."""
    match = _build_voter_match(district, ac_no, None, roll_type, None, age_group)
    cache_key = f"electoral:gender:{group_by}:{json.dumps(match, sort_keys=True)}"
    items = cache_get(cache_key)

    if items is None:
        db_v = client[DB_ELECTORS]
        ac_map = get_canonical_ac_map()
        id_expr: Any
        if group_by == "state":
            id_expr = "$state"
        elif group_by == "district":
            id_expr = "$district"
        elif group_by == "ac":
            id_expr = "$assembly_constituency.number"
        else:
            id_expr = {"ac_no": "$assembly_constituency.number", "part_number": "$part_number"}

        pipeline: list[dict[str, Any]] = []
        if match:
            pipeline.append({"$match": match})
        pipeline.extend(_gender_age_projection_group(id_expr))
        if group_by == "booth":
            pipeline.append({"$sort": {"_id.ac_no": 1, "_id.part_number": 1}})
        else:
            pipeline.append({"$sort": {"_id": 1}})

        items = []
        for row in db_v["voters"].aggregate(pipeline, allowDiskUse=True):
            entry: dict[str, Any] = {}
            if group_by == "state":
                entry["state"] = row["_id"]
            elif group_by == "district":
                entry["district"] = row["_id"]
            elif group_by == "ac":
                a_no = row["_id"]
                info = ac_map.get(a_no, {})
                entry.update({"ac_no": a_no, "ac_name": info.get("ac_name"), "district": info.get("electoral_district")})
            else:
                a_no = row["_id"]["ac_no"]
                p_no = row["_id"]["part_number"]
                info = ac_map.get(a_no, {})
                entry.update({"booth_id": f"{a_no}-{p_no}", "ac_no": a_no, "ac_name": info.get("ac_name"), "part_number": p_no})

            entry.update(
                {
                    "total_electors": row["total_electors"],
                    "male": row["male"],
                    "female": row["female"],
                    "third_gender": row["third_gender"],
                    "unknown": row["gender_unknown"],
                    **_format_gender_pct(row),
                }
            )
            items.append(entry)
        cache_set(cache_key, items)

    total = len(items)
    start = (page - 1) * limit
    return {
        "group_by": group_by,
        "pagination": pagination_meta(total, page, limit),
        "data": items[start : start + limit],
    }


@router.get("/age-distribution", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_age_distribution(
    request: Request,
    group_by: str = Query("ac", pattern="^(state|district|ac|booth)$"),
    district: str | None = Query(None),
    ac_no: int | None = Query(None, ge=1, le=40),
    roll_type: str | None = Query(None),
    gender: str | None = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(100, ge=1, le=500),
):
    """Return age-group distribution, average age (valid 18-105), and anomaly counts."""
    match = _build_voter_match(district, ac_no, None, roll_type, gender, None)
    cache_key = f"electoral:age:{group_by}:{json.dumps(match, sort_keys=True)}"
    items = cache_get(cache_key)

    if items is None:
        db_v = client[DB_ELECTORS]
        ac_map = get_canonical_ac_map()
        if group_by == "state":
            id_expr: Any = "$state"
        elif group_by == "district":
            id_expr = "$district"
        elif group_by == "ac":
            id_expr = "$assembly_constituency.number"
        else:
            id_expr = {"ac_no": "$assembly_constituency.number", "part_number": "$part_number"}

        pipeline: list[dict[str, Any]] = []
        if match:
            pipeline.append({"$match": match})
        pipeline.extend(_gender_age_projection_group(id_expr))
        if group_by == "booth":
            pipeline.append({"$sort": {"_id.ac_no": 1, "_id.part_number": 1}})
        else:
            pipeline.append({"$sort": {"_id": 1}})

        items = []
        for row in db_v["voters"].aggregate(pipeline, allowDiskUse=True):
            entry: dict[str, Any] = {}
            if group_by == "state":
                entry["state"] = row["_id"]
            elif group_by == "district":
                entry["district"] = row["_id"]
            elif group_by == "ac":
                a_no = row["_id"]
                info = ac_map.get(a_no, {})
                entry.update({"ac_no": a_no, "ac_name": info.get("ac_name"), "district": info.get("electoral_district")})
            else:
                a_no = row["_id"]["ac_no"]
                p_no = row["_id"]["part_number"]
                info = ac_map.get(a_no, {})
                entry.update({"booth_id": f"{a_no}-{p_no}", "ac_no": a_no, "ac_name": info.get("ac_name"), "part_number": p_no})

            tot = row["total_electors"] or 0
            avg_age = (
                round(row["valid_age_sum"] / row["valid_age_count"], 2)
                if row["valid_age_count"] > 0
                else None
            )
            entry.update(
                {
                    "total_electors": tot,
                    "avg_age": avg_age,
                    "brackets": {
                        "18-25": row["age_18_25"],
                        "26-40": row["age_26_40"],
                        "41-60": row["age_41_60"],
                        "61+": row["age_61_plus"],
                    },
                    "young_voters_18_25": row["age_18_25"],
                    "young_voters_pct": round(row["age_18_25"] / tot * 100, 2) if tot else 0.0,
                    "senior_voters_61_plus": row["age_61_plus"],
                    "senior_voters_pct": round(row["age_61_plus"] / tot * 100, 2) if tot else 0.0,
                    "anomalies": {
                        "under_18": row["age_under_18"],
                        "over_105": row["age_over_105"],
                        "missing_or_null": row["age_missing"],
                    },
                }
            )
            items.append(entry)
        cache_set(cache_key, items)

    total = len(items)
    start = (page - 1) * limit
    return {
        "group_by": group_by,
        "pagination": pagination_meta(total, page, limit),
        "data": items[start : start + limit],
    }


@router.get("/new-voters", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_new_voters(request: Request):
    """New voter identification requires comparing consecutive electoral roll revisions."""
    db_v = client[DB_ELECTORS]
    rolls = list(
        db_v["voters"].aggregate(
            [
                {
                    "$group": {
                        "_id": {
                            "year": "$year",
                            "roll_type": "$roll_type",
                            "source_folder": "$source_metadata.source_folder",
                        },
                        "count": {"$sum": 1},
                    }
                },
                {"$sort": {"count": -1}},
            ]
        )
    )
    return unavailable_response(
        layer="electoral.new_voters",
        reason=(
            "MongoDB contains only a single revision year (year=2026: Final SIR roll plus 2 small supplement/bye patches) "
            "with no prior historical electoral roll snapshot for EPIC-level comparison. "
            "Identifying new voters by assuming current roll records are new would be invalid."
        ),
        missing_dependency="Prior electoral roll revision snapshot (e.g. 2025 roll or full SIR Draft roll ingested with distinct revision tag)",
        required_external_sources=[
            {
                "source": "Previous ECI/CEO Goa electoral roll revision (or ingestion of SIR Draft roll + Supplement 2/3/4 deletions/additions)",
                "format": "Normalized voter roll records keyed by epic_number and revision_date",
                "linking_key": "epic_number diff between consecutive roll_revision snapshots",
            }
        ],
        available_context={
            "observed_rolls_in_mongodb": [
                {
                    "year": r["_id"].get("year"),
                    "roll_type": r["_id"].get("roll_type"),
                    "source_folder": r["_id"].get("source_folder"),
                    "records": r["count"],
                }
                for r in rolls
            ]
        },
    )

"""Hardened backwards-compatible endpoints from v1.1.0 (PII collections blocked from raw dump/export)."""

import csv
import io
import json
import re
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pymongo import ASCENDING, DESCENDING

from ..config import PII_COLLECTIONS, RATE_LIMIT, RESERVED_QUERY_PARAMS
from ..db import cache_get, cache_set, get_collection, serialize_doc
from ..security import limiter, verify_api_key

router = APIRouter(tags=["Legacy Hardened"])


def _block_if_pii(collection_name: str) -> None:
    if collection_name in PII_COLLECTIONS:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Direct raw access to '{collection_name}' is disabled to protect personally identifiable voter/household data. "
                "Use /api/electoral/* or de-identified /api/analysis/households endpoints instead."
            ),
        )


def _has_text_index(col) -> bool:
    for info in col.index_information().values():
        if any(field == "_fts" for field, _ in info.get("key", [])):
            return True
    return False


def _parse_cursor_value(col, cursor: str) -> Any:
    sample = col.find_one({}, {"_id": 1})
    if sample and isinstance(sample.get("_id"), ObjectId):
        if not ObjectId.is_valid(cursor):
            raise HTTPException(status_code=400, detail="Invalid ObjectId cursor format")
        return ObjectId(cursor)
    if sample and isinstance(sample.get("_id"), int):
        try:
            return int(cursor)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid integer cursor format")
    return cursor


def _build_filter_query(request: Request, col, q: str | None = None) -> dict[str, Any]:
    query: dict[str, Any] = {}
    for key, value in request.query_params.items():
        if key in RESERVED_QUERY_PARAMS or value == "":
            continue
        if value.isdigit():
            query[key] = {"$in": [value, int(value)]}
        elif value.lower() in {"true", "false"}:
            query[key] = value.lower() == "true"
        else:
            query[key] = value

    if q and q.strip():
        term = q.strip()
        if _has_text_index(col):
            query["$text"] = {"$search": term}
        else:
            sample = col.find_one()
            if sample:
                str_fields = [k for k, v in sample.items() if isinstance(v, str) and k != "_id"]
                if str_fields:
                    regex = {"$regex": re.escape(term), "$options": "i"}
                    query["$or"] = [{f: regex} for f in str_fields[:10]]
    return query


def _flatten_doc(doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for k, v in doc.items():
        full_key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flat.update(_flatten_doc(v, full_key))
        elif isinstance(v, list):
            flat[full_key] = json.dumps(v, ensure_ascii=False)
        else:
            flat[full_key] = v
    return flat


@router.get("/api/db/{db_name}/{collection_name}", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_records(
    db_name: str,
    collection_name: str,
    request: Request,
    cursor: str | None = Query(None),
    page: int | None = Query(None, ge=1),
    limit: int = Query(100, ge=1, le=1000),
    sort_by: str | None = Query(None),
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    q: str | None = Query(None),
    fields: str | None = Query(None),
):
    """Fetch paginated records from non-PII collections."""
    _block_if_pii(collection_name)
    col = get_collection(db_name, collection_name)
    query = _build_filter_query(request, col, q=q)

    direction = ASCENDING if sort_dir == "asc" else DESCENDING
    projection = None
    if fields:
        projection = {f.strip(): 1 for f in fields.split(",") if f.strip()}
        projection["_id"] = 1

    if sort_by and sort_by != "_id":
        skip_n = ((page or 1) - 1) * limit
        mongo_cursor = (
            col.find(query, projection)
            .sort([(sort_by, direction), ("_id", ASCENDING)])
            .skip(skip_n)
            .limit(limit)
        )
        docs = [serialize_doc(doc) for doc in mongo_cursor]
        next_cursor = None
        next_page = (page or 1) + 1 if len(docs) == limit else None
    else:
        if cursor:
            op = "$gt" if direction == ASCENDING else "$lt"
            query["_id"] = {op: _parse_cursor_value(col, cursor)}
        mongo_cursor = col.find(query, projection).sort("_id", direction).limit(limit)
        docs = [serialize_doc(doc) for doc in mongo_cursor]
        next_cursor = docs[-1]["_id"] if len(docs) == limit else None
        next_page = None

    return {
        "database": db_name,
        "collection": collection_name,
        "count": len(docs),
        "next_cursor": next_cursor,
        "next_page": next_page,
        "data": docs,
    }


@router.get("/api/db/{db_name}/{collection_name}/distinct", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_distinct_values(
    db_name: str,
    collection_name: str,
    request: Request,
    field: str = Query(...),
    fresh: bool = Query(False),
):
    """Get distinct values for non-PII fields."""
    _block_if_pii(collection_name)
    col = get_collection(db_name, collection_name)
    query = _build_filter_query(request, col)
    query.pop("field", None)

    cache_key = f"distinct:{db_name}:{collection_name}:{field}:{json.dumps(query, sort_keys=True)}"
    if not fresh:
        cached = cache_get(cache_key)
        if cached is not None:
            return cached

    values = col.distinct(field, query)
    clean_values = sorted([str(v) for v in values if v is not None])
    payload = {"field": field, "count": len(clean_values), "values": clean_values}
    cache_set(cache_key, payload)
    return payload


@router.get("/api/db/{db_name}/{collection_name}/summary", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_summary(
    db_name: str,
    collection_name: str,
    request: Request,
    group_by: str = Query("assembly_constituency.name"),
    fresh: bool = Query(False),
):
    """Aggregate counts by field (allows aggregated grouping even on PII collections without returning individual records)."""
    col = get_collection(db_name, collection_name)
    # Prevent grouping by raw PII identifiers
    if group_by in {"epic_number", "voter_name", "relative_name", "house_number", "member_epics"}:
        raise HTTPException(status_code=403, detail=f"Grouping by PII field '{group_by}' is not permitted")

    query = _build_filter_query(request, col)
    query.pop("group_by", None)

    cache_key = f"summary:{db_name}:{collection_name}:{group_by}:{json.dumps(query, sort_keys=True)}"
    if not fresh:
        cached = cache_get(cache_key)
        if cached is not None:
            return cached

    pipeline: list[dict[str, Any]] = []
    if query:
        pipeline.append({"$match": query})
    pipeline.extend(
        [
            {"$group": {"_id": f"${group_by}", "total_entries": {"$sum": 1}}},
            {"$sort": {"total_entries": DESCENDING}},
            {"$limit": 1000},
        ]
    )

    results = [
        {group_by: doc["_id"], "total_entries": doc["total_entries"]}
        for doc in col.aggregate(pipeline)
    ]
    payload = {"group_by": group_by, "count": len(results), "data": results}
    cache_set(cache_key, payload)
    return payload


@router.get("/api/db/{db_name}/{collection_name}/export", dependencies=[Depends(verify_api_key)])
@limiter.limit("20/minute")
def export_records(
    db_name: str,
    collection_name: str,
    request: Request,
    format: str = Query("ndjson", pattern="^(ndjson|csv)$"),
    q: str | None = Query(None),
):
    """Stream non-PII collection records as NDJSON or CSV."""
    _block_if_pii(collection_name)
    col = get_collection(db_name, collection_name)
    query = _build_filter_query(request, col, q=q)
    query.pop("format", None)
    cursor = col.find(query).batch_size(500)

    if format == "ndjson":
        def generate_ndjson():
            for doc in cursor:
                yield json.dumps(serialize_doc(doc), ensure_ascii=False) + "\n"

        return StreamingResponse(
            generate_ndjson(),
            media_type="application/x-ndjson",
            headers={"Content-Disposition": f"attachment; filename={collection_name}.ndjson"},
        )

    def generate_csv():
        writer = None
        buf = io.StringIO()
        for doc in cursor:
            flat = _flatten_doc(serialize_doc(doc))
            if writer is None:
                writer = csv.DictWriter(buf, fieldnames=list(flat.keys()), extrasaction="ignore")
                writer.writeheader()
            writer.writerow(flat)
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

    return StreamingResponse(
        generate_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={collection_name}.csv"},
    )

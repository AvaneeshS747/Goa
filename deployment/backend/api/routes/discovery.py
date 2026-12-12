"""Database discovery & live layer readiness endpoints."""

import base64
import json
import re
from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..config import (
    ALLOWED_DBS,
    DB_ELECTIONS,
    DB_ELECTORS,
    EXPLORER_SHOW_PII,
    PII_COLLECTIONS,
    RATE_LIMIT,
)
from ..db import (
    bson_type_name,
    cache_get,
    cache_set,
    client,
    get_collection,
    get_database,
    redact_pii_doc,
    serialize_doc,
)
from ..security import limiter, verify_api_key

router = APIRouter(tags=["Database Discovery"])

DB_DESCRIPTIONS = {
    DB_ELECTORS: "Electoral rolls (2026 Final SIR + supplements), booth stats, de-identified households, and 4 prototype election collections.",
    DB_ELECTIONS: "Primary normalized multi-tier election results (Assembly, Parliament, ZP, Municipal, Village Panchayat).",
}

COLLECTION_NOTES = {
    f"{DB_ELECTORS}.voters": {"usability": "high", "pii": True, "note": "1,091,047 voter records (year=2026 only). Serial numbers 69.4% missing; house_number 9.7% empty."},
    f"{DB_ELECTORS}.households": {"usability": "medium", "pii": True, "note": "355,837 grouped households (984,396 voters); 1,318 placeholder house numbers; no explicit family graph."},
    f"{DB_ELECTORS}.booth_stats": {"usability": "high", "pii": False, "note": "1,731 booth demographic summaries; lacks PS name, address, and lat/lon coordinates."},
    f"{DB_ELECTORS}.processing_ledger": {"usability": "internal", "pii": False, "note": "PDF ingestion ledger (2,086 files, all COMPLETED)."},
    f"{DB_ELECTIONS}.assembly_results": {"usability": "high", "pii": False, "note": "169 AC races (2007 pre-delimitation, 2012-2022 post-delimitation + byes). No booth-level rows."},
    f"{DB_ELECTIONS}.parliament_results": {"usability": "high", "pii": False, "note": "8 Lok Sabha races (2009-2024); 2024 includes 40 AC segment leads."},
    f"{DB_ELECTIONS}.zp_results": {"usability": "high", "pii": False, "note": "161 ZP races (2015-2025); 4 bye-elections include booth_results by ps_name."},
    f"{DB_ELECTIONS}.municipal_results": {"usability": "high", "pii": False, "note": "476 municipal ward results across 14 bodies (2015-2026)."},
    f"{DB_ELECTIONS}.vp_results": {"usability": "medium-high", "pii": False, "note": "4,684 VP ward results (2012-2026); 2012 is winner-only without electors/polled."},
}

FILTER_MAX = 12
FILTER_OPTION_LIMIT = 100
FILTER_SAMPLE_SIZE = 200
FILTER_EXCLUDED_FIELDS = {
    "_id",
    "_fts",
    "_ftsx",
    "member_epics",
    "relative_name",
    "source_file",
    "source_metadata",
}
FILTER_EXCLUDED_SUFFIXES = ("_full",)
FILTER_EXCLUDED_PREFIXES = (
    "source_metadata.",
    "candidates.",
    "all_candidates.",
    "ac_segment_leads.",
)
FILTER_TEXT_FIELDS = {"epic_number", "voter_name", "house_number", "file_path"}
FILTER_FIELD_LABELS = {
    "_id": "Record ID",
    "ac_no": "AC No.",
    "ac_number": "AC No.",
    "ac_name": "AC Name",
    "assembly_constituency.number": "AC No.",
    "assembly_constituency.name": "AC Name",
    "part_number": "Part No.",
    "gender": "Gender",
    "age": "Age",
    "district": "District",
    "roll_type": "Roll Type",
    "relative_type": "Relative Type",
    "epic_number": "EPIC Number",
    "voter_name": "Voter Name",
    "house_number": "House Number",
    "special_tags": "Special Tags",
    "status": "Status",
    "year": "Year",
    "municipality_name": "Municipality",
    "panchayat_name": "Panchayat",
    "ward_number": "Ward No.",
    "ward_no": "Ward No.",
    "ward_name": "Ward Name",
    "pc_number": "PC No.",
    "pc_no": "PC No.",
    "pc_name": "PC Name",
    "body_name": "Body Name",
    "body_short": "Body",
    "body_type": "Body Type",
    "category": "Category",
    "constituency_name": "Constituency",
    "reservation": "Reservation",
    "taluka": "Taluka",
    "tier": "Tier",
    "election_type": "Election Type",
    "election_subtype": "Election Subtype",
    "winner.party": "Winning Party",
    "winner.name": "Winner",
    "runner_up.party": "Runner-up Party",
    "runner_up.name": "Runner-up",
    "zp_no": "ZP No.",
    "zp_name": "ZP Name",
    "file_path": "File Path",
    "file_name": "File Name",
    "source": "Source",
    "source_file": "Source File",
    "unopposed": "Unopposed",
}
FILTER_ORDER = {
    "year": 0,
    "ac_no": 10,
    "ac_number": 10,
    "assembly_constituency.number": 10,
    "ac_name": 11,
    "assembly_constituency.name": 11,
    "pc_no": 12,
    "pc_number": 12,
    "pc_name": 13,
    "district": 20,
    "taluka": 21,
    "body_name": 30,
    "body_short": 30,
    "municipality_name": 30,
    "panchayat_name": 30,
    "zp_no": 30,
    "zp_name": 30,
    "body_type": 31,
    "ward_no": 40,
    "ward_number": 40,
    "ward_name": 41,
    "part_number": 50,
    "gender": 60,
    "category": 61,
    "reservation": 62,
    "election_type": 63,
    "election_subtype": 64,
    "election_date": 65,
    "winner.party": 70,
    "runner_up.party": 71,
    "unopposed": 72,
    "coverage": 80,
    "delimitation": 81,
    "source": 90,
}
DEFAULT_SORTS: dict[str, list[tuple[str, int]]] = {
    f"{DB_ELECTORS}.voters": [("assembly_constituency.number", 1), ("part_number", 1)],
    f"{DB_ELECTORS}.households": [("ac_number", 1), ("part_number", 1), ("house_number", 1)],
    f"{DB_ELECTORS}.booth_stats": [("ac_number", 1), ("part_number", 1)],
    f"{DB_ELECTORS}.processing_ledger": [("file_path", 1)],
    f"{DB_ELECTORS}.election_assembly": [("year", 1), ("ac_number", 1)],
    f"{DB_ELECTORS}.election_municipal": [("year", 1), ("municipality_name", 1), ("ward_number", 1)],
    f"{DB_ELECTORS}.election_panchayat": [("year", 1), ("panchayat_name", 1), ("ward_number", 1)],
    f"{DB_ELECTORS}.election_parliament": [("year", 1), ("pc_number", 1)],
    f"{DB_ELECTIONS}.assembly_results": [("year", -1), ("ac_no", 1)],
    f"{DB_ELECTIONS}.municipal_results": [("year", -1), ("body_short", 1), ("ward_no", 1)],
    f"{DB_ELECTIONS}.parliament_results": [("year", -1), ("pc_no", 1)],
    f"{DB_ELECTIONS}.vp_results": [("year", -1), ("taluka", 1), ("panchayat_name", 1), ("ward_no", 1)],
    f"{DB_ELECTIONS}.zp_results": [("year", -1), ("district", 1), ("zp_no", 1)],
}
SEARCH_FIELD_PRIORITY = (
    "voter_name",
    "relative_name",
    "epic_number",
    "house_number",
    "ac_name",
    "body_name",
    "panchayat_name",
    "municipality_name",
    "pc_name",
    "zp_name",
    "ward_name",
    "district",
    "taluka",
    "winner.name",
    "runner_up.name",
    "file_path",
    "source_file",
)


def _extract_schema(docs: list[dict[str, Any]]) -> dict[str, Any]:
    field_types: dict[str, set[str]] = defaultdict(set)
    field_counts: Counter[str] = Counter()
    null_counts: Counter[str] = Counter()

    def walk(obj: dict[str, Any], prefix: str = "") -> None:
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else k
            field_types[path].add(bson_type_name(v))
            field_counts[path] += 1
            if v is None or v == "":
                null_counts[path] += 1
            if isinstance(v, dict):
                walk(v, path)
            elif isinstance(v, list) and v:
                field_types[f"{path}[]"].update(bson_type_name(x) for x in v)
                for item in v[:3]:
                    if isinstance(item, dict):
                        walk(item, f"{path}[]")

    for d in docs:
        walk(d)

    return {
        path: {
            "types": sorted(field_types[path]),
            "present_in_sample": field_counts[path],
            "null_or_empty_in_sample": null_counts[path],
            "sample_size": len(docs),
        }
        for path in sorted(field_types.keys())
    }


def _filter_label(field: str) -> str:
    if field in FILTER_FIELD_LABELS:
        return FILTER_FIELD_LABELS[field]
    return field.split(".")[-1].replace("_", " ").title()


def _sample_documents(col, sample_size: int = FILTER_SAMPLE_SIZE) -> list[dict[str, Any]]:
    count = col.estimated_document_count()
    if count > sample_size:
        return list(col.aggregate([{"$sample": {"size": sample_size}}]))
    return list(col.find({}).limit(sample_size))


def _sample_path_values(docs: list[dict[str, Any]], field: str) -> list[Any]:
    values: list[Any] = []
    seen: set[tuple[str, str]] = set()
    for doc in docs:
        current: Any = doc
        for part in field.split("."):
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                current = None
                break
        if current is None:
            continue
        items = current if isinstance(current, list) else [current]
        for item in items:
            if isinstance(item, (dict, list)) or item is None or item == "":
                continue
            key = (type(item).__name__, str(item))
            if key in seen:
                continue
            seen.add(key)
            values.append(item)
    return values


def _unique_values(values: list[Any]) -> list[Any]:
    unique: list[Any] = []
    seen: set[tuple[str, str]] = set()
    for value in values:
        if value is None or value == "" or isinstance(value, (dict, list)):
            continue
        key = (type(value).__name__, str(value))
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    return unique


def _field_value_type(types: set[str], item_types: set[str]) -> str:
    if "array" in types:
        if "bool" in item_types:
            return "bool"
        if "double" in item_types or "decimal" in item_types:
            return "float"
        if "int" in item_types:
            return "int"
        return "string"
    if "bool" in types:
        return "bool"
    if "double" in types or "decimal" in types:
        return "float"
    if "int" in types:
        return "int"
    return "string"


def _option_payload(value: Any) -> dict[str, str]:
    if isinstance(value, bool):
        return {"label": "True" if value else "False", "value": "true" if value else "false"}
    return {"label": str(value), "value": str(value)}


def _natural_string_key(value: str) -> tuple:
    parts = re.split(r"(\d+)", value.strip())
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in parts
        if part
    )


def _option_sort_key(value: Any) -> tuple:
    if isinstance(value, bool):
        return (0, int(value))
    if isinstance(value, (int, float)):
        return (1, value)
    return (2, _natural_string_key(str(value)))


def _build_option_payloads(values: list[Any]) -> list[dict[str, str]]:
    ordered_values = sorted(_unique_values(values), key=_option_sort_key)
    return [_option_payload(value) for value in ordered_values]


def _search_metadata(col, schema: dict[str, Any], indexes: dict[str, Any]) -> dict[str, Any]:
    has_text_index = any(
        key == "_fts"
        for info in indexes.values()
        for key, _ in info.get("key", [])
    )
    if has_text_index:
        return {
            "enabled": True,
            "mode": "text",
            "fields": [],
            "placeholder": "Search voter name, EPIC, or relative name...",
        }

    searchable: list[str] = []
    for path, meta in schema.items():
        if "[]" in path or path in FILTER_EXCLUDED_FIELDS:
            continue
        if path.startswith(FILTER_EXCLUDED_PREFIXES) or path.endswith(FILTER_EXCLUDED_SUFFIXES):
            continue
        if "string" not in meta.get("types", []):
            continue
        searchable.append(path)

    prioritized = [field for field in SEARCH_FIELD_PRIORITY if field in searchable]
    searchable = prioritized + [field for field in searchable if field not in prioritized]
    searchable = searchable[:6]
    placeholder = "Search records..."
    if searchable:
        placeholder = f"Search {', '.join(searchable[:2])}..."
    return {
        "enabled": bool(searchable),
        "mode": "regex",
        "fields": searchable,
        "placeholder": placeholder,
    }


def _build_filter_metadata(database: str, collection: str) -> dict[str, Any]:
    cache_key = f"discovery:filters:{database}:{collection}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    col = get_collection(database, collection)
    indexes = col.index_information()
    index_fields: list[str] = []
    for info in indexes.values():
        for key, _ in info.get("key", []):
            if key in FILTER_EXCLUDED_FIELDS or key.startswith("$") or key.startswith("_fts"):
                continue
            if key not in index_fields:
                index_fields.append(key)

    docs = _sample_documents(col)
    schema = _extract_schema(docs)

    candidates: list[str] = []
    seen: set[str] = set()
    for field in index_fields:
        if field.endswith(FILTER_EXCLUDED_SUFFIXES):
            continue
        if field not in seen:
            seen.add(field)
            candidates.append(field)
    for field in schema:
        if field in seen or "[]" in field or field in FILTER_EXCLUDED_FIELDS:
            continue
        if field.startswith(FILTER_EXCLUDED_PREFIXES) or field.endswith(FILTER_EXCLUDED_SUFFIXES):
            continue
        seen.add(field)
        candidates.append(field)

    filters: list[dict[str, Any]] = []
    for field in candidates:
        meta = schema.get(field, {})
        types = set(meta.get("types", []))
        item_types = set(schema.get(f"{field}[]", {}).get("types", []))
        if "object" in types or "date" in types or "object" in item_types:
            continue

        value_type = _field_value_type(types, item_types)
        label = _filter_label(field)
        is_indexed = field in index_fields

        if is_indexed and field in FILTER_TEXT_FIELDS:
            filters.append(
                {
                    "field": field,
                    "label": label,
                    "type": "text",
                    "value_type": "string",
                    "placeholder": "Contains...",
                }
            )
            continue

        if is_indexed:
            try:
                values = _unique_values(list(col.distinct(field)))
            except Exception:
                values = []
        else:
            if value_type in {"int", "float"}:
                continue
            sample_values = _sample_path_values(docs, field)
            if len(sample_values) <= 1 or len(sample_values) > FILTER_OPTION_LIMIT:
                continue
            try:
                values = _unique_values(list(col.distinct(field)))
            except Exception:
                values = sample_values
            if len(values) > FILTER_OPTION_LIMIT:
                continue

        if len(values) <= 1:
            continue

        if len(values) <= FILTER_OPTION_LIMIT:
            filters.append(
                {
                    "field": field,
                    "label": label,
                    "type": "select",
                    "value_type": value_type,
                    "options": _build_option_payloads(values),
                }
            )
        elif is_indexed:
            if value_type in {"int", "float"}:
                filters.append(
                    {
                        "field": field,
                        "label": label,
                        "type": "number",
                        "value_type": value_type,
                        "placeholder": "Exact value",
                    }
                )
            else:
                filters.append(
                    {
                        "field": field,
                        "label": label,
                        "type": "text",
                        "value_type": "string",
                        "placeholder": "Contains...",
                    }
                )

    type_order = {"select": 0, "number": 1, "text": 2}
    filters.sort(
        key=lambda item: (
            type_order.get(item["type"], 3),
            FILTER_ORDER.get(item["field"], 999),
            item["label"].casefold(),
        )
    )
    filters = filters[:FILTER_MAX]

    payload = {
        "database": database,
        "collection": collection,
        "search": _search_metadata(col, schema, indexes),
        "filters": filters,
    }
    cache_set(cache_key, payload)
    return payload


def _cast_filter_value(value: str, value_type: str) -> Any:
    if value_type == "int":
        try:
            return int(value)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Expected an integer filter value, got '{value}'")
    if value_type == "float":
        try:
            return float(value)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Expected a numeric filter value, got '{value}'")
    if value_type == "bool":
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
        raise HTTPException(status_code=400, detail=f"Expected a boolean filter value, got '{value}'")
    return value


@router.get("/api/databases", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def list_databases(request: Request):
    """List all accessible MongoDB databases, collections, and exact/estimated document counts."""
    cached = cache_get("discovery:databases")
    if cached is not None:
        return cached

    existing_dbs = set(client.list_database_names())
    result = []
    for db_name in sorted(ALLOWED_DBS & existing_dbs):
        db = client[db_name]
        stats = db.command("dbStats")
        collections = []
        total_docs = 0
        for col_name in sorted(db.list_collection_names()):
            est_count = db[col_name].estimated_document_count()
            total_docs += est_count
            meta = COLLECTION_NOTES.get(f"{db_name}.{col_name}", {})
            collections.append(
                {
                    "name": col_name,
                    "estimated_count": est_count,
                    "pii_protected": col_name in PII_COLLECTIONS,
                    "usability": meta.get("usability", "prototype"),
                }
            )
        result.append(
            {
                "database": db_name,
                "description": DB_DESCRIPTIONS.get(db_name, ""),
                "collection_count": len(collections),
                "total_estimated_documents": total_docs,
                "data_size_bytes": int(stats.get("dataSize", 0)),
                "index_size_bytes": int(stats.get("indexSize", 0)),
                "collections": collections,
            }
        )
    payload = {"database_count": len(result), "databases": result}
    cache_set("discovery:databases", payload)
    return payload


@router.get("/api/databases/{database}/collections", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def list_collections(database: str, request: Request):
    """List collections in a database with exact document counts, indexes, and notes."""
    cache_key = f"discovery:cols:{database}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    db = get_database(database)
    cols = []
    for col_name in sorted(db.list_collection_names()):
        col = db[col_name]
        exact_count = col.count_documents({})
        indexes = list(col.index_information().keys())
        meta = COLLECTION_NOTES.get(f"{database}.{col_name}", {})
        cols.append(
            {
                "collection": col_name,
                "exact_count": exact_count,
                "index_count": len(indexes),
                "indexes": indexes,
                "pii_protected": col_name in PII_COLLECTIONS,
                "usability": meta.get("usability", "prototype"),
                "note": meta.get("note", ""),
            }
        )
    payload = {"database": database, "collection_count": len(cols), "collections": cols}
    cache_set(cache_key, payload)
    return payload


@router.get("/api/databases/{database}/collections/{collection}/filters", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_collection_filters(database: str, collection: str, request: Request):
    """Return search capabilities and filter controls derived from indexes and categorical fields."""
    return _build_filter_metadata(database, collection)


@router.get("/api/databases/{database}/collections/{collection}/schema", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_collection_schema(
    database: str,
    collection: str,
    request: Request,
    sample_size: int = Query(100, ge=1, le=500, description="Number of documents to inspect for schema inference"),
):
    """Infer field paths, BSON types, null rates, and indexes for a collection."""
    cache_key = f"discovery:schema:{database}:{collection}:{sample_size}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    col = get_collection(database, collection)
    exact_count = col.count_documents({})
    if exact_count > sample_size:
        docs = list(col.aggregate([{"$sample": {"size": sample_size}}]))
    else:
        docs = list(col.find({}).limit(sample_size))

    indexes = {
        k: {"key": v.get("key"), "unique": bool(v.get("unique", False))}
        for k, v in col.index_information().items()
    }
    payload = {
        "database": database,
        "collection": collection,
        "exact_count": exact_count,
        "pii_protected": collection in PII_COLLECTIONS,
        "sample_size": len(docs),
        "indexes": indexes,
        "fields": _extract_schema(docs),
    }
    cache_set(cache_key, payload)
    return payload


@router.get("/api/databases/{database}/collections/{collection}/sample", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_collection_sample(
    database: str,
    collection: str,
    request: Request,
    limit: int = Query(5, ge=1, le=20, description="Sample documents to return (max 20)"),
):
    """Return representative sample documents (PII redacted unless EXPLORER_SHOW_PII is enabled)."""
    col = get_collection(database, collection)
    raw_docs = list(col.find({}).limit(limit))
    redact = collection in PII_COLLECTIONS and not EXPLORER_SHOW_PII
    docs = [redact_pii_doc(serialize_doc(d)) if redact else serialize_doc(d) for d in raw_docs]
    return {
        "database": database,
        "collection": collection,
        "count": len(docs),
        "pii_redacted": redact,
        "data": docs,
    }


def _sort_metadata(sort_spec: list[tuple[str, int]]) -> dict[str, Any]:
    fields = [
        {
            "field": field,
            "direction": "asc" if direction == 1 else "desc",
            "label": _filter_label(field),
        }
        for field, direction in sort_spec
    ]
    label = " · ".join(
        f'{item["label"]} {"↑" if item["direction"] == "asc" else "↓"}'
        for item in fields
    )
    return {"fields": fields, "label": label}


def _encode_page_cursor(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_page_cursor(cursor: str) -> int:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        offset = int(payload["offset"])
        if offset < 0:
            raise ValueError
        return offset
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid pagination cursor")


@router.get("/api/databases/{database}/collections/{collection}/records", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_collection_records(
    database: str,
    collection: str,
    request: Request,
    limit: int = Query(100, ge=1, le=100, description="Records per page (max 100)"),
    cursor: str | None = Query(None, description="Opaque pagination token from next_cursor"),
    q: str | None = Query(None, description="Free-text search term"),
):
    """Return sorted, cursor-paginated records with optional search and filters; PII is redacted unless EXPLORER_SHOW_PII is enabled."""
    col = get_collection(database, collection)
    filter_meta = _build_filter_metadata(database, collection)
    filter_defs = {item["field"]: item for item in filter_meta.get("filters", [])}
    conditions: list[dict[str, Any]] = []

    search_term = (q or "").strip()
    if search_term:
        search = filter_meta.get("search", {})
        if search.get("mode") == "text":
            conditions.append({"$text": {"$search": search_term}})
        elif search.get("fields"):
            pattern = {"$regex": re.escape(search_term), "$options": "i"}
            conditions.append({"$or": [{field: pattern} for field in search["fields"]]})

    for key, value in request.query_params.multi_items():
        if not key.startswith("f_") or value == "":
            continue
        field = key[2:]
        definition = filter_defs.get(field)
        if not definition:
            continue
        if definition["type"] == "text":
            conditions.append({field: {"$regex": re.escape(value), "$options": "i"}})
        else:
            conditions.append({field: _cast_filter_value(value, definition.get("value_type", "string"))})

    filter_query = conditions[0] if len(conditions) == 1 else ({"$and": conditions} if conditions else {})
    total_count = col.count_documents(filter_query)
    sort_spec = DEFAULT_SORTS.get(f"{database}.{collection}", [("_id", 1)])
    offset = _decode_page_cursor(cursor) if cursor else 0

    docs = list(col.find(filter_query).sort(sort_spec).skip(offset).limit(limit + 1))
    has_more = len(docs) > limit
    page_docs = docs[:limit]
    redact = collection in PII_COLLECTIONS and not EXPLORER_SHOW_PII
    data = [
        redact_pii_doc(serialize_doc(doc)) if redact else serialize_doc(doc)
        for doc in page_docs
    ]
    next_cursor = _encode_page_cursor(offset + limit) if has_more else None

    return {
        "database": database,
        "collection": collection,
        "count": len(data),
        "total_count": total_count,
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "next_cursor": next_cursor,
        "sort": _sort_metadata(sort_spec),
        "pii_redacted": redact,
        "data": data,
    }


@router.get("/api/layers/readiness", dependencies=[Depends(verify_api_key)])
@limiter.limit(RATE_LIMIT)
def get_layers_readiness(request: Request):
    """Return audited readiness status for all 6 visualization categories and sublayers."""
    layers = [
        {"category": "1. Administrative", "layer": "State", "status": "Partial", "endpoint": "/api/administrative/state", "note": "Metadata present ('Goa'); boundary GeoJSON missing."},
        {"category": "1. Administrative", "layer": "Districts", "status": "Partial", "endpoint": "/api/administrative/districts", "note": "3 districts in voters vs 2 in elections; boundary GeoJSON missing."},
        {"category": "1. Administrative", "layer": "Assembly Constituencies", "status": "Partial", "endpoint": "/api/administrative/constituencies", "note": "40 ACs mapped (names normalized for AC 13/14/25/27); boundary GeoJSON missing."},
        {"category": "1. Administrative", "layer": "Municipalities", "status": "Partial", "endpoint": "/api/administrative/municipalities", "note": "14 municipal bodies from municipal_results; no AC/booth links or boundary GeoJSON."},
        {"category": "2. Electoral", "layer": "Polling Station Location", "status": "Partial", "endpoint": "/api/electoral/booths", "note": "1,731 part numbers & AC links exist; PS names, addresses, lat/lon missing (0/1,731)."},
        {"category": "2. Electoral", "layer": "Total Electors", "status": "Ready", "endpoint": "/api/electoral/summary", "note": "1,091,047 records (1,090,498 ACTIVE + 549 status=null)."},
        {"category": "2. Electoral", "layer": "Gender Distribution", "status": "Ready", "endpoint": "/api/electoral/gender-distribution", "note": "Male/Female/Third/Unknown (3.95% Unknown)."},
        {"category": "2. Electoral", "layer": "Age Distribution", "status": "Ready", "endpoint": "/api/electoral/age-distribution", "note": "Brackets + avg age; 1,567 null, 17 <18, 81 >105 anomalies reported."},
        {"category": "2. Electoral", "layer": "New Voters", "status": "Missing", "endpoint": "/api/electoral/new-voters", "note": "Only 2026 roll in MongoDB; no prior roll revision for diffing (HTTP 501)."},
        {"category": "3. Election History", "layer": "Assembly Results (2007-2022)", "status": "Ready", "endpoint": "/api/elections/results?election_type=assembly", "note": "169 races; 2007 uses pre_2008 delimitation & estimated_electors."},
        {"category": "3. Election History", "layer": "Parliamentary Results (2009-2024)", "status": "Ready", "endpoint": "/api/elections/results?election_type=parliament", "note": "8 races; 2024 includes 40 AC segment leads."},
        {"category": "3. Election History", "layer": "ZP, Municipal & VP Results", "status": "Partial", "endpoint": "/api/elections/results?election_type=zp", "note": "ZP (161), Municipal (476), VP (4,684); 2012 VP is winner-only."},
        {"category": "3. Election History", "layer": "Booth-wise Election Results", "status": "Missing", "endpoint": "/api/elections/booth/{booth_id}", "note": "Absent for Assembly/Parliament/most local bodies; only 4 ZP byes have ps_name results (HTTP 501)."},
        {"category": "3. Election History", "layer": "Victory Margins, Turnout & Electoral Size", "status": "Ready", "endpoint": "/api/elections/victory-margins", "note": "Separated by election tier & delimitation."},
        {"category": "4. Infrastructure", "layer": "Roads", "status": "Missing", "endpoint": "/api/infrastructure/roads", "note": "No road network dataset in MongoDB (HTTP 501)."},
        {"category": "4. Infrastructure", "layer": "Hospitals", "status": "Missing", "endpoint": "/api/infrastructure/hospitals", "note": "No hospital dataset in MongoDB (HTTP 501)."},
        {"category": "4. Infrastructure", "layer": "Police Stations", "status": "Missing", "endpoint": "/api/infrastructure/police-stations", "note": "No police station dataset in MongoDB (HTTP 501)."},
        {"category": "5. Detailed Analysis", "layer": "Household Reports (De-identified)", "status": "Partial", "endpoint": "/api/analysis/households", "note": "355,837 households; PII redacted by default; no historical roll changes."},
        {"category": "5. Detailed Analysis", "layer": "Family Tree within Household", "status": "Partial", "endpoint": "/api/analysis/households/{household_id}/summary", "note": "Flat relative_name/type strings only; inferred links unreliable; PII suppressed."},
        {"category": "5. Detailed Analysis", "layer": "Historical Turnout / Size / Margins / Comparison", "status": "Ready", "endpoint": "/api/analysis/historical-turnout", "note": "Tier-separated historical trends & AC comparisons."},
        {"category": "6. Map Summaries", "layer": "Booth-wise Summary", "status": "Partial", "endpoint": "/api/maps/booth-summary", "note": "Demographics ready; coordinates, PS names, new_voters & historical turnout null."},
        {"category": "6. Map Summaries", "layer": "Constituency-wise Summary", "status": "Partial", "endpoint": "/api/maps/constituency-summary", "note": "Demographics + 2012-2022 elections ready; GeoJSON boundary & new_voters null."},
    ]
    return {"layers": layers}

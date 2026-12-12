"""MongoDB client, TTL caching, serialization, PII redaction, and canonical AC/District lookups."""

import time
from datetime import date, datetime
from typing import Any

from bson import ObjectId
from fastapi import HTTPException
from pymongo import MongoClient

from .config import (
    ALLOWED_DBS,
    DB_ELECTIONS,
    DB_ELECTORS,
    DB_ENABLED,
    DB_QUERY_TIMEOUT_MS,
    MONGO_CONNECT_TIMEOUT_MS,
    MONGO_MAX_POOL_SIZE,
    MONGO_MIN_POOL_SIZE,
    MONGO_RETRY_READS,
    MONGO_RETRY_WRITES,
    MONGO_SERVER_SELECTION_TIMEOUT_MS,
    MONGO_TLS,
    MONGO_TLS_CA_FILE,
    MONGO_URI,
    PII_FIELDS,
    SUMMARY_CACHE_TTL,
    SYSTEM_DBS,
)


class _DisabledMongoClient:
    """Safe stand-in client when DB_ENABLED=false so DB endpoints return HTTP 503 cleanly."""

    def _unavailable(self):
        raise HTTPException(
            status_code=503,
            detail="Database connectivity is disabled (DB_ENABLED=false). Configure MONGO_URI and set DB_ENABLED=true once MongoDB is ready.",
        )

    @property
    def admin(self):
        self._unavailable()

    def list_database_names(self):
        self._unavailable()

    def __getitem__(self, _name: str):
        self._unavailable()

    def close(self) -> None:
        return None


def create_mongo_client() -> MongoClient | _DisabledMongoClient:
    """Create a configured PyMongo client, or a safe disabled stub when DB_ENABLED=false."""
    if not DB_ENABLED:
        return _DisabledMongoClient()
    kwargs: dict[str, Any] = {
        "serverSelectionTimeoutMS": MONGO_SERVER_SELECTION_TIMEOUT_MS,
        "connectTimeoutMS": MONGO_CONNECT_TIMEOUT_MS,
        "socketTimeoutMS": DB_QUERY_TIMEOUT_MS,
        "maxPoolSize": MONGO_MAX_POOL_SIZE,
        "minPoolSize": MONGO_MIN_POOL_SIZE,
        "retryWrites": MONGO_RETRY_WRITES,
        "retryReads": MONGO_RETRY_READS,
        "appname": "goa-electoral-api",
    }
    if MONGO_TLS:
        kwargs["tls"] = True
    if MONGO_TLS_CA_FILE:
        kwargs["tls"] = True
        kwargs["tlsCAFile"] = MONGO_TLS_CA_FILE
    return MongoClient(MONGO_URI, **kwargs)


client = create_mongo_client()


def check_db_connection() -> tuple[bool, float, str | None]:
    """Ping MongoDB and return (connected, latency_ms, error_summary)."""
    if not DB_ENABLED:
        return False, 0.0, "database_disabled"
    t0 = time.perf_counter()
    try:
        client.admin.command("ping")
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return True, latency_ms, None
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return False, latency_ms, type(exc).__name__


_ttl_cache: dict[str, tuple[float, Any]] = {}


def cache_get(key: str) -> Any | None:
    if SUMMARY_CACHE_TTL <= 0:
        return None
    entry = _ttl_cache.get(key)
    if not entry:
        return None
    expires_at, val = entry
    if time.monotonic() > expires_at:
        _ttl_cache.pop(key, None)
        return None
    return val


def cache_set(key: str, val: Any) -> None:
    if SUMMARY_CACHE_TTL <= 0:
        return
    if len(_ttl_cache) > 500:
        _ttl_cache.clear()
    _ttl_cache[key] = (time.monotonic() + SUMMARY_CACHE_TTL, val)


def get_database(db_name: str):
    if db_name in SYSTEM_DBS or db_name not in ALLOWED_DBS:
        raise HTTPException(
            status_code=403 if db_name in SYSTEM_DBS else 404,
            detail=f"Database '{db_name}' is not accessible or not found",
        )
    if db_name not in client.list_database_names():
        raise HTTPException(status_code=404, detail=f"Database '{db_name}' not found")
    return client[db_name]


def get_collection(db_name: str, collection_name: str):
    db = get_database(db_name)
    if collection_name not in db.list_collection_names():
        raise HTTPException(
            status_code=404,
            detail=f"Collection '{collection_name}' not found in '{db_name}'",
        )
    return db[collection_name]


def serialize_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Convert MongoDB BSON types (ObjectId, datetime) into JSON-safe values."""
    out: dict[str, Any] = {}
    for k, v in doc.items():
        if isinstance(v, ObjectId):
            out[k] = str(v)
        elif isinstance(v, (datetime, date)):
            out[k] = v.isoformat()
        elif isinstance(v, dict):
            out[k] = serialize_doc(v)
        elif isinstance(v, list):
            out[k] = [
                serialize_doc(item)
                if isinstance(item, dict)
                else str(item)
                if isinstance(item, ObjectId)
                else item.isoformat()
                if isinstance(item, (datetime, date))
                else item
                for item in v
            ]
        else:
            out[k] = v
    return out


def redact_pii_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Redact personally identifiable voter/household fields from sample or debug documents."""
    out: dict[str, Any] = {}
    for k, v in doc.items():
        if k in PII_FIELDS:
            if isinstance(v, list):
                out[k] = [f"[REDACTED x{len(v)}]"] if v else []
            else:
                out[k] = "[REDACTED]" if v not in (None, "") else v
        elif isinstance(v, dict):
            out[k] = redact_pii_doc(v)
        else:
            out[k] = v
    return out


def bson_type_name(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "double"
    if isinstance(val, str):
        return "string"
    if isinstance(val, ObjectId):
        return "objectId"
    if isinstance(val, (datetime, date)):
        return "date"
    if isinstance(val, dict):
        return "object"
    if isinstance(val, list):
        return "array"
    return type(val).__name__


def get_canonical_ac_map() -> dict[int, dict[str, Any]]:
    """
    Build canonical AC metadata (1..40) combining 2022 post-2008 assembly_results
    (for canonical AC names like 'St. Cruz' / 'St. Andre' instead of truncated 'St')
    with 2026 voters district mapping ('North Goa', 'South Goa', 'Kushavati').
    """
    cached = cache_get("canonical_ac_map")
    if cached is not None:
        return cached

    db_e = client[DB_ELECTIONS]
    db_v = client[DB_ELECTORS]

    ac_map: dict[int, dict[str, Any]] = {}
    for doc in db_e["assembly_results"].find(
        {"year": 2022, "election_subtype": "general"},
        {"ac_no": 1, "ac_name": 1, "district": 1, "pc_no": 1, "pc_name": 1, "reservation": 1, "_id": 0},
    ):
        ac_no = doc["ac_no"]
        ac_map[ac_no] = {
            "ac_no": ac_no,
            "ac_name": doc["ac_name"],
            "election_district": doc["district"],
            "electoral_district": doc["district"],
            "pc_no": doc.get("pc_no"),
            "pc_name": doc.get("pc_name"),
            "reservation": doc.get("reservation"),
            "voters_raw_ac_name": None,
        }

    for row in db_v["voters"].aggregate(
        [
            {
                "$group": {
                    "_id": {
                        "ac_no": "$assembly_constituency.number",
                        "ac_name": "$assembly_constituency.name",
                        "district": "$district",
                    }
                }
            }
        ]
    ):
        info = row["_id"]
        ac_no = info.get("ac_no")
        if ac_no in ac_map:
            ac_map[ac_no]["electoral_district"] = info.get("district")
            ac_map[ac_no]["voters_raw_ac_name"] = info.get("ac_name")

    cache_set("canonical_ac_map", ac_map)
    return ac_map


KUSHAVATI_AC_NOS: list[int] = [36, 37, 38, 39, 40]
KUSHAVATI_TALUKAS: list[str] = ["Quepem", "Sanguem", "Dharbandora", "Darbando", "Canacona"]
SOUTH_GOA_NON_KUSHAVATI_TALUKAS: list[str] = ["Ponda", "Mormugao", "Salcete"]

MUNICIPALITY_AC_MAP: dict[str, list[int]] = {
    "Bicholim": [3],
    "Canacona": [40],
    "CCP": [11, 12],
    "Cuncolim": [34],
    "Curchorem-Cacora": [37],
    "Mapusa": [5],
    "Margao": [30, 31],
    "Mormugao": [24, 25],
    "Pernem": [2],
    "Ponda": [21],
    "Quepem": [36],
    "Sanguem": [39],
    "Sanquelim": [17],
    "Valpoi": [19],
}


def resolve_ac_numbers_for_district(district: str, source: str = "electoral") -> list[int] | None:
    """Resolve district name to list of AC numbers (handling Kushavati vs South Goa)."""
    d_norm = district.strip().lower()
    ac_map = get_canonical_ac_map()
    key = "electoral_district" if source == "electoral" else "election_district"
    matched = [ac_no for ac_no, info in ac_map.items() if (info.get(key) or "").lower() == d_norm]
    return sorted(matched) if matched else None


def build_election_district_filter(
    district: str,
    election_type: str,
    district_scheme: str = "historical",
) -> dict[str, Any]:
    """
    Build a MongoDB filter for goa_elections_db that bridges the Dec 2025 Kushavati split.
    - 'Kushavati' narrows Assembly to ACs 36-40 and local bodies to Quepem/Sanguem/Dharbandora/Canacona talukas.
    - 'South Goa' with district_scheme='electoral' excludes Kushavati ACs/talukas;
      with district_scheme='historical' (default) includes all pre-split South Goa records.
    """
    d_norm = district.strip().lower()
    if d_norm == "kushavati":
        if election_type == "assembly":
            return {"ac_no": {"$in": KUSHAVATI_AC_NOS}}
        if election_type in {"zp", "municipal", "vp"}:
            return {"taluka": {"$in": KUSHAVATI_TALUKAS}}
        return {"district": {"$regex": "^South Goa$", "$options": "i"}}

    if d_norm == "south goa" and district_scheme == "electoral":
        if election_type == "assembly":
            return {"district": {"$regex": "^South Goa$", "$options": "i"}, "ac_no": {"$nin": KUSHAVATI_AC_NOS}}
        if election_type in {"zp", "municipal", "vp"}:
            return {"district": {"$regex": "^South Goa$", "$options": "i"}, "taluka": {"$nin": KUSHAVATI_TALUKAS}}

    return {"district": {"$regex": f"^{district.strip()}$", "$options": "i"}}


def infer_electoral_district(doc: dict[str, Any]) -> str | None:
    """Return 2026 3-district label ('North Goa', 'South Goa', 'Kushavati') for an election doc."""
    ac_no = doc.get("ac_no")
    if isinstance(ac_no, int) and doc.get("delimitation", "post_2008") == "post_2008":
        if ac_no in KUSHAVATI_AC_NOS:
            return "Kushavati"
    taluka = (doc.get("taluka") or "").strip().lower()
    if taluka in {t.lower() for t in KUSHAVATI_TALUKAS}:
        return "Kushavati"
    return doc.get("district")

#!/usr/bin/env python3
"""Read-only remote MongoDB connectivity and dataset verification script."""

import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv
from pymongo import MongoClient


def mask_uri(uri: str) -> str:
    parts = urlsplit(uri)
    if "@" in parts.netloc:
        _, host = parts.netloc.rsplit("@", 1)
        return urlunsplit((parts.scheme, f"***:***@{host}", parts.path, parts.query, parts.fragment))
    return uri


def main() -> int:
    script_dir = Path(__file__).resolve().parent
    deployment_dir = script_dir.parents[1]
    for candidate in (deployment_dir / ".env", deployment_dir / "backend" / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)

    uri = os.getenv("MONGO_URI", "").strip()
    db_enabled = os.getenv("DB_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
    if not db_enabled and not uri:
        print("INFO: DB_ENABLED=false and MONGO_URI is empty. Configure MONGO_URI and set DB_ENABLED=true once VPS 2 is ready.")
        return 2
    if not uri:
        print("ERROR: MONGO_URI is not set. Set MONGO_URI or configure deployment/.env.", file=sys.stderr)
        return 2

    if any(m in uri for m in ("REPLACE_", "<db_user>", "<db_password>", "<cluster>", "<db-host>")):
        print("ERROR: MONGO_URI still contains placeholder values.", file=sys.stderr)
        return 2

    timeout_ms = int(os.getenv("MONGO_SERVER_SELECTION_TIMEOUT_MS", "5000"))
    connect_ms = int(os.getenv("MONGO_CONNECT_TIMEOUT_MS", "5000"))
    tls_enabled = os.getenv("MONGO_TLS", "false").strip().lower() in {"1", "true", "yes", "on"}
    tls_ca = os.getenv("MONGO_TLS_CA_FILE", "").strip() or None

    kwargs = {
        "serverSelectionTimeoutMS": timeout_ms,
        "connectTimeoutMS": connect_ms,
        "socketTimeoutMS": 15000,
    }
    if tls_enabled:
        kwargs["tls"] = True
    if tls_ca:
        kwargs["tls"] = True
        kwargs["tlsCAFile"] = tls_ca

    print(f"Testing MongoDB connection to: {mask_uri(uri)}")
    t0 = time.perf_counter()
    client = MongoClient(uri, **kwargs)
    try:
        client.admin.command("ping")
        ping_ms = round((time.perf_counter() - t0) * 1000, 2)
        print(f"OK: MongoDB ping succeeded in {ping_ms} ms")

        dbs = set(client.list_database_names())
        required_dbs = [
            os.getenv("MONGO_DB_ELECTORS", "goa_electors_db"),
            os.getenv("MONGO_DB_ELECTIONS", "goa_elections_db"),
        ]
        missing = [d for d in required_dbs if d not in dbs]
        for db_name in required_dbs:
            if db_name not in dbs:
                print(f"WARN: Expected database '{db_name}' not found")
                continue
            db = client[db_name]
            cols = sorted(c for c in db.list_collection_names() if not c.startswith("system."))
            print(f"Database '{db_name}': {len(cols)} collections")
            for col in cols:
                est = db[col].estimated_document_count()
                print(f"  - {col}: ~{est:,} documents")

        if missing:
            print(f"WARN: Missing expected databases: {', '.join(missing)}")
            return 1
        return 0
    except Exception as exc:
        print(f"FAIL: MongoDB connection check failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())

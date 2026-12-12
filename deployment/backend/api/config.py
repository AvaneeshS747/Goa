"""Configuration settings loaded from environment variables and optional .env files."""

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _load_environment() -> None:
    explicit_env_file = os.getenv("ENV_FILE", "").strip()
    if explicit_env_file:
        load_dotenv(explicit_env_file, override=False)
        return

    backend_dir = Path(__file__).resolve().parents[1]
    deployment_dir = backend_dir.parent
    for candidate in (backend_dir / ".env", deployment_dir / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)


_load_environment()

APP_ENV: str = os.getenv("APP_ENV", "development").strip().lower()
if APP_ENV not in {"development", "production", "test"}:
    raise RuntimeError(f"Unsupported APP_ENV '{APP_ENV}'. Expected development, production, or test.")

ALLOW_LOCALHOST_MONGO: bool = _parse_bool(os.getenv("ALLOW_LOCALHOST_MONGO"), default=False)
DB_ENABLED: bool = _parse_bool(os.getenv("DB_ENABLED"), default=True)

_raw_mongo_uri = os.getenv("MONGO_URI", "").strip()
_PLACEHOLDER_MARKERS = ("REPLACE_", "<db_user>", "<db_password>", "<cluster>", "<db-host>")

if not DB_ENABLED:
    MONGO_URI: str = ""
else:
    if not _raw_mongo_uri:
        if APP_ENV == "production":
            raise RuntimeError(
                "MONGO_URI is required when DB_ENABLED=true and APP_ENV=production. "
                "Configure your remote MongoDB connection string or set DB_ENABLED=false."
            )
        _raw_mongo_uri = "mongodb://localhost:27017/"

    if any(marker in _raw_mongo_uri for marker in _PLACEHOLDER_MARKERS):
        raise RuntimeError(
            "MONGO_URI still contains placeholder values. Update MONGO_URI with real MongoDB connection details or set DB_ENABLED=false."
        )

    if (
        APP_ENV == "production"
        and not ALLOW_LOCALHOST_MONGO
        and ("localhost" in _raw_mongo_uri or "127.0.0.1" in _raw_mongo_uri)
    ):
        raise RuntimeError(
            "MONGO_URI points to localhost/127.0.0.1 in production mode. "
            "Point MONGO_URI to the remote MongoDB VPS (or set ALLOW_LOCALHOST_MONGO=true explicitly)."
        )

    MONGO_URI = _raw_mongo_uri


def mask_mongo_uri(uri: str) -> str:
    """Return a log-safe MongoDB URI with userinfo credentials redacted."""
    try:
        parts = urlsplit(uri)
        if "@" in parts.netloc:
            _, host_part = parts.netloc.rsplit("@", 1)
            masked_netloc = f"***:***@{host_part}"
            return urlunsplit((parts.scheme, masked_netloc, parts.path, parts.query, parts.fragment))
        return uri
    except Exception:
        return "<redacted-mongo-uri>"


API_KEY: str = os.getenv("API_KEY", "").strip()
_INVALID_API_KEYS = {
    "",
    "goa-secret-api-key-change-me",
    "replace-with-strong-random-key",
    "CHANGE_ME_GENERATE_STRONG_RANDOM_API_KEY",
}
if API_KEY in _INVALID_API_KEYS or API_KEY.startswith("CHANGE_ME_"):
    raise RuntimeError(
        "API_KEY is not set or still using a placeholder value. Set a strong random API_KEY in environment/.env."
    )

_default_dev_origins = (
    "http://localhost:3000,http://localhost:5173,"
    "http://127.0.0.1:3000,http://127.0.0.1:5173,"
    "http://localhost:8000,http://127.0.0.1:8000"
)
_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "" if APP_ENV == "production" else _default_dev_origins,
)
ALLOWED_ORIGINS: list[str] = [
    origin.strip() for origin in _raw_origins.split(",") if origin.strip()
]

RATE_LIMIT: str = os.getenv("RATE_LIMIT", "120/minute")
SUMMARY_CACHE_TTL: int = int(os.getenv("SUMMARY_CACHE_TTL", "120"))

# Remote MongoDB connection, timeout, pooling, and TLS options
DB_QUERY_TIMEOUT_MS: int = int(os.getenv("DB_QUERY_TIMEOUT_MS", "15000"))
MONGO_SERVER_SELECTION_TIMEOUT_MS: int = int(os.getenv("MONGO_SERVER_SELECTION_TIMEOUT_MS", "5000"))
MONGO_CONNECT_TIMEOUT_MS: int = int(os.getenv("MONGO_CONNECT_TIMEOUT_MS", "5000"))
MONGO_MAX_POOL_SIZE: int = int(os.getenv("MONGO_MAX_POOL_SIZE", "20"))
MONGO_MIN_POOL_SIZE: int = int(os.getenv("MONGO_MIN_POOL_SIZE", "1"))
MONGO_RETRY_WRITES: bool = _parse_bool(os.getenv("MONGO_RETRY_WRITES"), default=True)
MONGO_RETRY_READS: bool = _parse_bool(os.getenv("MONGO_RETRY_READS"), default=True)
MONGO_TLS: bool = _parse_bool(os.getenv("MONGO_TLS"), default=False)
MONGO_TLS_CA_FILE: str | None = os.getenv("MONGO_TLS_CA_FILE", "").strip() or None

# Logging & runtime server settings
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").strip().upper()
SERVE_STATIC_FRONTEND: bool = _parse_bool(
    os.getenv("SERVE_STATIC_FRONTEND"),
    default=(APP_ENV != "production"),
)
_deployment_root = Path(__file__).resolve().parents[2]
FRONTEND_HOMEPAGE_DIR: Path = Path(
    os.getenv("FRONTEND_HOMEPAGE_DIR", str(_deployment_root / "frontend" / "homepage"))
)
FRONTEND_EXPLORER_DIR: Path = Path(
    os.getenv("FRONTEND_EXPLORER_DIR", str(_deployment_root / "frontend" / "explorer"))
)

DB_ELECTORS: str = os.getenv("MONGO_DB_ELECTORS", "goa_electors_db").strip() or "goa_electors_db"
DB_ELECTIONS: str = os.getenv("MONGO_DB_ELECTIONS", "goa_elections_db").strip() or "goa_elections_db"

SYSTEM_DBS: set[str] = {"admin", "local", "config"}
ALLOWED_DBS: set[str] = {DB_ELECTORS, DB_ELECTIONS}

# Collections containing personally identifiable voter / household fields
PII_COLLECTIONS: set[str] = {"voters", "households"}
PII_FIELDS: set[str] = {
    "epic_number",
    "voter_name",
    "relative_name",
    "house_number",
    "member_epics",
}
EXPLORER_SHOW_PII: bool = _parse_bool(os.getenv("EXPLORER_SHOW_PII"), default=False)

RESERVED_QUERY_PARAMS: set[str] = {
    "cursor",
    "page",
    "limit",
    "sort_by",
    "sort_dir",
    "fields",
    "q",
    "fresh",
}

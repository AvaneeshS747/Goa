"""Deployment decoupling, configuration validation, and mocked-DB backend tests."""

import asyncio
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


async def _asgi_call(
    app,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    query_string: str = "",
) -> tuple[int, dict | str, dict[str, str]]:
    """Invoke a FastAPI/ASGI app in-process without opening network sockets."""
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string.encode("ascii"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }

    sent_messages: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent_messages.append(message)

    await app(scope, receive, send)

    status_code = 500
    resp_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []
    for msg in sent_messages:
        if msg["type"] == "http.response.start":
            status_code = msg["status"]
            resp_headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in msg.get("headers", [])
            }
        elif msg["type"] == "http.response.body":
            body_chunks.append(msg.get("body", b""))

    raw_body = b"".join(body_chunks).decode("utf-8", errors="replace")
    try:
        parsed: dict | str = json.loads(raw_body)
    except Exception:
        parsed = raw_body
    return status_code, parsed, resp_headers


def _asgi_request(app, method: str, path: str, headers: dict[str, str] | None = None, query_string: str = ""):
    return asyncio.run(_asgi_call(app, method, path, headers=headers, query_string=query_string))


def test_production_config_rejects_invalid_mongo_and_api_key():
    base_env = {
        "PATH": os.environ.get("PATH", ""),
        "APP_ENV": "production",
    }

    # Missing MONGO_URI
    res = subprocess.run(
        [sys.executable, "-c", "import api.config"],
        cwd=str(BACKEND_DIR),
        env={**base_env, "API_KEY": "valid-test-key-123456"},
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "MONGO_URI is required" in res.stderr

    # Localhost MONGO_URI rejected in production unless explicitly allowed
    res_local = subprocess.run(
        [sys.executable, "-c", "import api.config"],
        cwd=str(BACKEND_DIR),
        env={
            **base_env,
            "API_KEY": "valid-test-key-123456",
            "MONGO_URI": "mongodb://localhost:27017/",
        },
        capture_output=True,
        text=True,
    )
    assert res_local.returncode != 0
    assert "localhost/127.0.0.1" in res_local.stderr

    # Placeholder MONGO_URI rejected
    res_placeholder = subprocess.run(
        [sys.executable, "-c", "import api.config"],
        cwd=str(BACKEND_DIR),
        env={
            **base_env,
            "API_KEY": "valid-test-key-123456",
            "MONGO_URI": "mongodb+srv://REPLACE_USER:REPLACE_PASSWORD@REPLACE_CLUSTER.mongodb.net/",
        },
        capture_output=True,
        text=True,
    )
    assert res_placeholder.returncode != 0
    assert "placeholder" in res_placeholder.stderr

    # Placeholder API_KEY rejected
    res_key = subprocess.run(
        [sys.executable, "-c", "import api.config"],
        cwd=str(BACKEND_DIR),
        env={
            **base_env,
            "API_KEY": "replace-with-strong-random-key",
            "MONGO_URI": "mongodb://user:pass@10.0.0.5:27017/?authSource=admin",
        },
        capture_output=True,
        text=True,
    )
    assert res_key.returncode != 0
    assert "API_KEY" in res_key.stderr


def test_mask_mongo_uri():
    os.environ.setdefault("API_KEY", "unit-test-key-abcdef123456")
    from api.config import mask_mongo_uri

    masked = mask_mongo_uri("mongodb://goa_user:superSecret99@10.10.0.2:27017/goa_electors_db?authSource=admin")
    assert "superSecret99" not in masked
    assert "goa_user" not in masked
    assert "10.10.0.2:27017" in masked


def test_backend_decoupled_without_frontend_and_handles_unreachable_db(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("API_KEY", "test-decoupled-secret-key-999")
    monkeypatch.setenv("MONGO_URI", "mongodb://secretuser:secretpass@127.0.0.1:59999/?authSource=admin")
    monkeypatch.setenv("ALLOW_LOCALHOST_MONGO", "true")
    monkeypatch.setenv("MONGO_SERVER_SELECTION_TIMEOUT_MS", "250")
    monkeypatch.setenv("MONGO_CONNECT_TIMEOUT_MS", "250")
    monkeypatch.setenv("SERVE_STATIC_FRONTEND", "false")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://goa.example.com")

    import api.config as cfg
    import api.db as db_mod
    import api.security as sec_mod
    import api.routes.discovery as disc_mod
    import api.routes.administrative as admin_mod
    import api.routes.infrastructure as infra_mod
    import api.main as main_mod

    importlib.reload(cfg)
    importlib.reload(db_mod)
    importlib.reload(sec_mod)
    importlib.reload(disc_mod)
    importlib.reload(admin_mod)
    importlib.reload(infra_mod)
    importlib.reload(main_mod)

    # 1. Liveness probe works even when MongoDB is unreachable
    code, body, _ = _asgi_request(main_mod.app, "GET", "/health/live")
    assert code == 200
    assert body["status"] == "alive"
    assert body["env"] == "production"

    # 2. Static frontend routes must NOT be served when SERVE_STATIC_FRONTEND=false
    root_code, _, _ = _asgi_request(main_mod.app, "GET", "/")
    assert root_code == 404
    exp_code, _, _ = _asgi_request(main_mod.app, "GET", "/explorer")
    assert exp_code == 404

    # 3. /health reports 503 cleanly without leaking MongoDB credentials
    h_code, h_body, _ = _asgi_request(main_mod.app, "GET", "/health")
    assert h_code == 503
    serialized = json.dumps(h_body)
    assert "secretpass" not in serialized
    assert "secretuser" not in serialized

    # 4. API key enforcement still works
    auth_code, _, _ = _asgi_request(main_mod.app, "GET", "/api/databases")
    assert auth_code == 401

    # 5. CORS origin header & 501 unavailable response
    cors_code, cors_body, cors_headers = _asgi_request(
        main_mod.app,
        "GET",
        "/api/infrastructure/roads",
        headers={
            "X-API-Key": "test-decoupled-secret-key-999",
            "Origin": "https://goa.example.com",
        },
    )
    assert cors_code == 501
    assert cors_body["status"] == "unavailable"
    assert cors_headers.get("access-control-allow-origin") == "https://goa.example.com"


def test_mocked_mongodb_health_and_discovery(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("API_KEY", "mock-test-api-key-123456")
    monkeypatch.setenv("MONGO_URI", "mongodb://mock-db-host:27017/")
    monkeypatch.setenv("SERVE_STATIC_FRONTEND", "false")

    import api.config as cfg
    import api.db as db_mod
    import api.security as sec_mod
    import api.main as main_mod
    import api.routes.discovery as disc_mod

    importlib.reload(cfg)
    importlib.reload(db_mod)
    importlib.reload(sec_mod)
    importlib.reload(disc_mod)
    importlib.reload(main_mod)

    mock_client = MagicMock()
    mock_client.admin.command.return_value = {"ok": 1}
    mock_client.list_database_names.return_value = ["goa_electors_db", "goa_elections_db"]

    electors_db = MagicMock()
    electors_db.command.return_value = {"dataSize": 1024, "indexSize": 512}
    electors_db.list_collection_names.return_value = ["voters", "booth_stats"]
    electors_db["voters"].estimated_document_count.return_value = 1091047
    electors_db["booth_stats"].estimated_document_count.return_value = 1731

    elections_db = MagicMock()
    elections_db.command.return_value = {"dataSize": 256, "indexSize": 128}
    elections_db.list_collection_names.return_value = ["assembly_results"]
    elections_db["assembly_results"].estimated_document_count.return_value = 169

    def get_db(name):
        return electors_db if name == "goa_electors_db" else elections_db

    mock_client.__getitem__.side_effect = get_db

    with (
        patch.object(db_mod, "client", mock_client),
        patch.object(main_mod, "client", mock_client),
        patch.object(disc_mod, "client", mock_client),
    ):
        h_code, health, _ = _asgi_request(main_mod.app, "GET", "/health")
        assert h_code == 200
        assert health["status"] == "ok"
        assert health["mongodb"] == "connected"
        assert isinstance(health["latency_ms"], float)

        d_code, dbs, _ = _asgi_request(
            main_mod.app,
            "GET",
            "/api/databases",
            headers={"X-API-Key": "mock-test-api-key-123456"},
        )
        assert d_code == 200
        assert dbs["database_count"] == 2
        assert {d["database"] for d in dbs["databases"]} == {"goa_electors_db", "goa_elections_db"}

        # System database blocked
        s_code, _, _ = _asgi_request(
            main_mod.app,
            "GET",
            "/api/databases/admin/collections",
            headers={"X-API-Key": "mock-test-api-key-123456"},
        )
        assert s_code == 403


def test_database_disabled_mode_starts_safely_without_mongo_uri(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DB_ENABLED", "false")
    monkeypatch.setenv("MONGO_URI", "")
    monkeypatch.setenv("API_KEY", "db-disabled-test-key-123456")
    monkeypatch.setenv("SERVE_STATIC_FRONTEND", "false")

    import api.config as cfg
    import api.db as db_mod
    import api.security as sec_mod
    import api.routes.discovery as disc_mod
    import api.routes.administrative as admin_mod
    import api.routes.infrastructure as infra_mod
    import api.main as main_mod

    importlib.reload(cfg)
    importlib.reload(db_mod)
    importlib.reload(sec_mod)
    importlib.reload(disc_mod)
    importlib.reload(admin_mod)
    importlib.reload(infra_mod)
    importlib.reload(main_mod)

    assert cfg.DB_ENABLED is False
    assert cfg.MONGO_URI == ""

    live_code, live_body, _ = _asgi_request(main_mod.app, "GET", "/health/live")
    assert live_code == 200
    assert live_body["status"] == "alive"
    assert live_body["db_enabled"] is False

    for ready_path in ("/health", "/health/ready"):
        r_code, r_body, _ = _asgi_request(main_mod.app, "GET", ready_path)
        assert r_code == 503
        assert "disabled" in r_body["detail"].lower()

    for db_path in ("/api/databases", "/api/administrative/state"):
        d_code, d_body, _ = _asgi_request(
            main_mod.app,
            "GET",
            db_path,
            headers={"X-API-Key": "db-disabled-test-key-123456"},
        )
        assert d_code == 503
        assert "DB_ENABLED=false" in d_body["detail"]

    infra_code, infra_body, _ = _asgi_request(
        main_mod.app,
        "GET",
        "/api/infrastructure/roads",
        headers={"X-API-Key": "db-disabled-test-key-123456"},
    )
    assert infra_code == 501
    assert infra_body["status"] == "unavailable"


def test_elections_route_uses_configured_db_electors(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DB_ENABLED", "true")
    monkeypatch.setenv("MONGO_URI", "mongodb://mock-db-host:27017/")
    monkeypatch.setenv("MONGO_DB_ELECTORS", "custom_electors_db")
    monkeypatch.setenv("API_KEY", "custom-db-test-key-123456")

    import api.config as cfg
    import api.db as db_mod
    import api.routes.elections as elec_mod

    importlib.reload(cfg)
    importlib.reload(db_mod)
    importlib.reload(elec_mod)

    assert elec_mod.DB_ELECTORS == "custom_electors_db"


"""Goa Election & Electors Data API — Secure Backend & Proxy Server."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from .config import (
    ALLOWED_ORIGINS,
    APP_ENV,
    DB_ENABLED,
    FRONTEND_EXPLORER_DIR,
    FRONTEND_HOMEPAGE_DIR,
    LOG_LEVEL,
    MONGO_URI,
    SERVE_STATIC_FRONTEND,
    mask_mongo_uri,
)
from .db import check_db_connection, client
from .routes import (
    administrative,
    analysis,
    discovery,
    elections,
    electoral,
    infrastructure,
    legacy,
    maps,
)
from .security import limiter

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("goa_api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info(
        "Starting Goa API (env=%s, db_enabled=%s, static_frontend=%s, mongo=%s)",
        APP_ENV,
        DB_ENABLED,
        SERVE_STATIC_FRONTEND,
        mask_mongo_uri(MONGO_URI) if DB_ENABLED else "disabled",
    )
    if not DB_ENABLED:
        logger.info(
            "Database connectivity disabled (DB_ENABLED=false); /health/live returns 200 and /health/ready returns 503."
        )
    else:
        connected, latency_ms, err = check_db_connection()
        if connected:
            logger.info("MongoDB connection verified (latency_ms=%.2f)", latency_ms)
        else:
            logger.warning(
                "MongoDB unreachable at startup (%s); API will stay up and report 503 on DB readiness/queries.",
                err,
            )
    try:
        yield
    finally:
        client.close()
        logger.info("MongoDB client closed")


app = FastAPI(
    title="Goa Election & Electors Data API",
    description=(
        "Controlled API/Proxy layer over MongoDB (goa_electors_db, goa_elections_db) "
        "for the visualization application and database explorer. Enforces API key authentication, "
        "PII redaction on voter/household records, tier-separated election queries, and explicit 501 responses "
        "for layers lacking underlying datasets."
    ),
    version="2.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(GZipMiddleware, minimum_size=1000)

allow_wildcard_cors = ALLOWED_ORIGINS == ["*"]
if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=not allow_wildcard_cors,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["X-API-Key", "Content-Type", "Authorization"],
    )


@app.get("/health/live", tags=["Health"])
@limiter.exempt
def liveness_check():
    """Container liveness probe (does not require MongoDB connectivity)."""
    return {"status": "alive", "version": "2.0.0", "env": APP_ENV, "db_enabled": DB_ENABLED}


@app.get("/health/ready", tags=["Health"])
@app.get("/health", tags=["Health"])
@limiter.exempt
def health_check():
    """Readiness probe verifying remote MongoDB connectivity."""
    if not DB_ENABLED:
        raise HTTPException(
            status_code=503,
            detail="MongoDB disabled (DB_ENABLED=false)",
        )
    connected, latency_ms, err = check_db_connection()
    if not connected:
        raise HTTPException(
            status_code=503,
            detail=f"MongoDB unreachable ({err or 'connection_error'})",
        )
    return {
        "status": "ok",
        "mongodb": "connected",
        "latency_ms": latency_ms,
        "version": "2.0.0",
    }


app.include_router(discovery.router)
app.include_router(administrative.router)
app.include_router(electoral.router)
app.include_router(elections.router)
app.include_router(infrastructure.router)
app.include_router(analysis.router)
app.include_router(maps.router)
app.include_router(legacy.router)

if SERVE_STATIC_FRONTEND:
    if FRONTEND_HOMEPAGE_DIR.exists():
        app.mount(
            "/home/assets",
            StaticFiles(directory=str(FRONTEND_HOMEPAGE_DIR / "assets")),
            name="home-assets",
        )

        @app.get("/", include_in_schema=False)
        @limiter.exempt
        def serve_public_home():
            return FileResponse(str(FRONTEND_HOMEPAGE_DIR / "index.html"))

        @app.get("/home", include_in_schema=False)
        @limiter.exempt
        def serve_public_home_alias():
            return FileResponse(str(FRONTEND_HOMEPAGE_DIR / "index.html"))

        @app.get("/home/", include_in_schema=False)
        @limiter.exempt
        def serve_public_home_index():
            return FileResponse(str(FRONTEND_HOMEPAGE_DIR / "index.html"))

    if FRONTEND_EXPLORER_DIR.exists():
        app.mount(
            "/explorer/assets",
            StaticFiles(directory=str(FRONTEND_EXPLORER_DIR)),
            name="explorer-assets",
        )

        @app.get("/explorer", include_in_schema=False)
        @limiter.exempt
        def serve_explorer():
            return FileResponse(str(FRONTEND_EXPLORER_DIR / "index.html"))

        @app.get("/explorer/", include_in_schema=False)
        @limiter.exempt
        def serve_explorer_index():
            return FileResponse(str(FRONTEND_EXPLORER_DIR / "index.html"))

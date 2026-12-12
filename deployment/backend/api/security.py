"""Authentication, rate limiting, and structured error/unavailable responses."""

import secrets
from typing import Any

from fastapi import Header, HTTPException, Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.util import get_remote_address

from .config import API_KEY, RATE_LIMIT


def rate_limit_key(request: Request) -> str:
    return request.headers.get("X-API-Key") or get_remote_address(request)


limiter = Limiter(
    key_func=rate_limit_key,
    default_limits=[RATE_LIMIT],
    headers_enabled=False,
)


def verify_api_key(
    x_api_key: str | None = Header(None, description="API Key for authorized clients"),
) -> str:
    if not x_api_key:
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: Missing X-API-Key header",
        )
    if not secrets.compare_digest(x_api_key, API_KEY):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Invalid API Key",
        )
    return x_api_key


def unavailable_response(
    *,
    layer: str,
    reason: str,
    missing_dependency: str,
    required_external_sources: list[dict[str, str]] | None = None,
    available_context: dict[str, Any] | None = None,
) -> JSONResponse:
    """Return an explicit HTTP 501 response when data cannot be served from MongoDB."""
    return JSONResponse(
        status_code=501,
        content={
            "status": "unavailable",
            "supported": False,
            "layer": layer,
            "reason": reason,
            "missing_dependency": missing_dependency,
            "required_external_sources": required_external_sources or [],
            "available_context": available_context or {},
        },
    )


def pagination_meta(total: int, page: int, limit: int) -> dict[str, Any]:
    total_pages = (total + limit - 1) // limit if total > 0 else 0
    return {
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_prev": page > 1,
    }

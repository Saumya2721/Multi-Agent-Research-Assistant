"""Lightweight fixed-window rate limiter backed by Redis with in-memory fallback."""

from __future__ import annotations

import logging
import time

from fastapi import HTTPException, Request, status

from backend.core.config import backend_config

logger = logging.getLogger(__name__)

_WINDOW_SECONDS = 60
_MEMORY_BUCKETS: dict[str, tuple[float, int]] = {}


def clear_rate_limit_buckets() -> None:
    """Clear in-memory fallback buckets (used in unit tests)."""
    _MEMORY_BUCKETS.clear()


def _client_ip(request: Request) -> str:
    if backend_config.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def enforce_auth_rate_limit(scope: str, request: Request, limit: int | None = None) -> None:
    """Enforce per-IP rate limiting on authentication endpoints (429 when exceeded)."""
    max_requests = limit if limit is not None else backend_config.auth_rate_limit_per_minute
    if max_requests <= 0:
        return
    ip = _client_ip(request)
    bucket_key = f"rl:auth:{scope}:{ip}"

    # Try Redis when a real RedisRunQueue client is wired (never stall tests on FakeQueue)
    queue = getattr(request.app.state, "queue", None)
    redis_client = None
    if queue is not None and hasattr(queue, "_get_client"):
        try:
            redis_client = queue._get_client()
        except Exception:
            redis_client = None

    if redis_client is not None:
        try:
            count = int(redis_client.incr(bucket_key))
            if count == 1:
                redis_client.expire(bucket_key, _WINDOW_SECONDS)
            if count > max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many authentication attempts. Please wait a minute and try again.",
                )
            return
        except HTTPException:
            raise
        except Exception as exc:
            logger.debug("Redis rate limit fallback to memory: %s", exc)

    now = time.monotonic()
    # Keep memory bounded
    if len(_MEMORY_BUCKETS) > 1024:
        expired = [k for k, (reset_at, _) in _MEMORY_BUCKETS.items() if now >= reset_at]
        for k in expired:
            _MEMORY_BUCKETS.pop(k, None)

    entry = _MEMORY_BUCKETS.get(bucket_key)
    if entry is None or now >= entry[0]:
        _MEMORY_BUCKETS[bucket_key] = (now + _WINDOW_SECONDS, 1)
        return

    reset_at, count = entry
    count += 1
    _MEMORY_BUCKETS[bucket_key] = (reset_at, count)
    if count > max_requests:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Please wait a minute and try again.",
        )

"""RBAC and internal M2M authorization dependencies for FastAPI."""

from __future__ import annotations

import logging
from secrets import compare_digest
from typing import Callable

from fastapi import Depends, Header, HTTPException, Request, status

from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config

logger = logging.getLogger(__name__)

_DISALLOWED_PLACEHOLDER_KEYS = {
    "",
    "your-secure-internal-service-secret",
    "changeme",
    "dev-internal-secret",
}


def require_role(*allowed_roles: str) -> Callable:
    """Authorize callers based strictly on the server-verified `request.state.profile` role."""
    allowed = {r.strip().lower() for r in allowed_roles if r.strip()}

    def _checker(
        request: Request,
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        profile = getattr(request.state, "profile", None)
        if not isinstance(profile, dict):
            auth_service = getattr(request.app.state, "auth_service", None)
            if auth_service is not None:
                profile = auth_service.get_profile(user.id)
                if isinstance(profile, dict):
                    request.state.profile = profile
        if not isinstance(profile, dict):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account profile is unavailable.",
            )
        if profile.get("suspended_at") is not None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is suspended. Please contact support.",
            )
        role = str(profile.get("role") or "user").lower()
        if role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role privileges.",
            )
        return user

    return _checker


require_admin_role = require_role("admin")


def internal_key_matches(expected: str | None, supplied: str | None) -> bool:
    """Constant-time check rejecting empty or placeholder dev secrets."""
    if not expected or expected in _DISALLOWED_PLACEHOLDER_KEYS or not supplied:
        return False
    return compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def require_internal_service(
    request: Request,
    x_internal_service_key: str | None = Header(None, alias="X-Internal-Service-Key"),
) -> dict[str, str]:
    """Authorize worker/cron M2M calls strictly via `X-Internal-Service-Key`."""
    expected = backend_config.internal_service_key
    if not internal_key_matches(expected, x_internal_service_key):
        logger.warning(
            "Unauthorized internal service request from %s",
            request.client.host if request.client else "unknown",
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: valid internal service key required.",
        )
    return {"auth": "internal_service"}

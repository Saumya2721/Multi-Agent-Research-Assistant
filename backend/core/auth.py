"""Supabase JWT + HttpOnly cookie authentication dependency for FastAPI."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from backend.core.config import backend_config

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)
_jwks_client: PyJWKClient | None = None
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str | None = None
    email_verified: bool = True


def _get_jwks_client() -> PyJWKClient | None:
    global _jwks_client
    if _jwks_client is None and backend_config.supabase_url:
        jwks_url = f"{backend_config.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        _jwks_client = PyJWKClient(jwks_url)
    return _jwks_client


def check_origin_for_cookie_csrf(request: Request) -> None:
    """Reject cross-origin mutating requests when authenticated via cookies."""
    if request.method.upper() not in _MUTATING_METHODS:
        return
    origin = request.headers.get("origin")
    if not origin:
        return
    allowed = {o.rstrip("/") for o in backend_config.cors_origins}
    allowed.add(backend_config.frontend_url.rstrip("/"))
    if origin.rstrip("/") not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-origin request blocked by CSRF policy.",
        )


_check_origin_for_cookie_csrf = check_origin_for_cookie_csrf


def verify_supabase_token(token: str) -> AuthenticatedUser:
    """Verify a Supabase Auth JWT via JWKS (RS256/ES256) or JWT secret (HS256)."""
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg", "HS256")

        if alg == "HS256":
            if not backend_config.supabase_jwt_secret:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="SUPABASE_JWT_SECRET is not configured on the server.",
                )
            payload = jwt.decode(
                token,
                backend_config.supabase_jwt_secret,
                algorithms=["HS256"],
                audience="authenticated",
            )
        else:
            jwks_client = _get_jwks_client()
            if jwks_client is None:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="SUPABASE_URL is not configured for JWKS verification.",
                )
            signing_key = jwks_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                audience="authenticated",
            )

        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject.")
        # user_metadata is client-writable in Supabase; default to False here and rely
        # on DB-backed request.state.profile["email_verified"] for authorization checks.
        meta = payload.get("user_metadata") or {}
        if "email_verified" in meta:
            email_verified = bool(meta["email_verified"])
        else:
            email_verified = False
        return AuthenticatedUser(
            id=str(user_id),
            email=payload.get("email"),
            email_verified=email_verified,
        )
    except HTTPException:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired.") from exc
    except jwt.PyJWTError as exc:
        logger.warning("JWT verification failed: %s", exc)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token.") from exc


def _enforce_active_profile(request: Request, user: AuthenticatedUser) -> AuthenticatedUser:
    """Verify the user's profile exists and is not suspended when auth_service is available."""
    auth_service = getattr(request.app.state, "auth_service", None)
    if auth_service is None:
        return user
    from backend.services.auth_service import AuthServiceError

    try:
        profile = auth_service.require_active_profile(user.id)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    request.state.profile = profile
    return user


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    """Authenticate via Authorization Bearer JWT or HttpOnly access cookie."""
    if credentials is not None and credentials.scheme.lower() == "bearer":
        user = verify_supabase_token(credentials.credentials)
        return _enforce_active_profile(request, user)

    cookie_token = request.cookies.get(backend_config.access_cookie_name)
    if cookie_token:
        _check_origin_for_cookie_csrf(request)
        user = verify_supabase_token(cookie_token)
        return _enforce_active_profile(request, user)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid authentication credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

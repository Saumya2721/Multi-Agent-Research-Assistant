"""Authentication & user profile service backed by Supabase Auth + public.profiles.

Uses Supabase Auth for secure password hashing, email verification tokens,
and JWT issuance/refresh rotation. Stores app profile data (`username`,
`email_verified`, `role`) in `public.profiles`.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import string
import time
from typing import Any, Protocol
from urllib.parse import urlencode, urlparse
from uuid import uuid4

from backend.core.config import backend_config

logger = logging.getLogger(__name__)


def _generate_pkce_pair(length: int = 64) -> tuple[str, str]:
    """Generate an RFC 7636 S256 PKCE code_verifier and code_challenge pair."""
    charset = string.ascii_letters + string.digits + "-._~"
    verifier = "".join(secrets.choice(charset) for _ in range(length))
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _validate_oauth_redirect(redirect_to: str | None) -> str:
    """Allow only FRONTEND_URL or localhost dev hosts to prevent open redirects."""
    default_target = f"{backend_config.frontend_url}/auth/callback"
    if not redirect_to:
        return default_target
    cleaned = redirect_to.replace("\\", "/")
    parsed = urlparse(cleaned)
    allowed_hosts = {
        urlparse(backend_config.frontend_url).netloc,
        "localhost:5173",
        "127.0.0.1:5173",
        "localhost:3000",
        "127.0.0.1:3000",
    }
    if parsed.scheme in ("http", "https") and parsed.netloc in allowed_hosts:
        return cleaned
    return default_target

# Bounded in-memory profile cache to avoid hitting Postgres on every request
_PROFILE_CACHE_TTL_SECONDS = 30.0
_PROFILE_CACHE_MAX_SIZE = 512
_PROFILE_CACHE: dict[tuple[int, str], tuple[float, dict[str, Any]]] = {}


def clear_profile_cache(user_id: str | None = None) -> None:
    """Evict cached profile status (single user on logout/reset, or all)."""
    if user_id is None:
        _PROFILE_CACHE.clear()
        return
    for key in [k for k in _PROFILE_CACHE if k[1] == str(user_id)]:
        _PROFILE_CACHE.pop(key, None)


def _store_profile_cache(service_id: int, user_id: str, profile: dict[str, Any]) -> None:
    now = time.monotonic()
    if len(_PROFILE_CACHE) >= _PROFILE_CACHE_MAX_SIZE:
        expired = [k for k, (exp, _) in _PROFILE_CACHE.items() if now >= exp]
        for k in expired:
            _PROFILE_CACHE.pop(k, None)
        if len(_PROFILE_CACHE) >= _PROFILE_CACHE_MAX_SIZE:
            oldest_key = min(_PROFILE_CACHE, key=lambda k: _PROFILE_CACHE[k][0])
            _PROFILE_CACHE.pop(oldest_key, None)
    _PROFILE_CACHE[(service_id, str(user_id))] = (now + _PROFILE_CACHE_TTL_SECONDS, dict(profile))


def _get_profile_cache(service_id: int, user_id: str) -> dict[str, Any] | None:
    entry = _PROFILE_CACHE.get((service_id, str(user_id)))
    if not entry:
        return None
    exp, profile = entry
    if time.monotonic() >= exp:
        _PROFILE_CACHE.pop((service_id, str(user_id)), None)
        return None
    return dict(profile)


class AuthServiceError(Exception):
    """Typed auth error carrying an HTTP status code and user-safe message."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AuthService(Protocol):
    def username_exists(self, username: str, exclude_user_id: str | None = None) -> bool: ...
    def signup(self, username: str, email: str, password: str) -> dict[str, Any]: ...
    def signin(self, email: str, password: str) -> dict[str, Any]: ...
    def get_google_auth_url(self, redirect_to: str | None = None) -> dict[str, str]: ...
    def exchange_code(self, code: str, code_verifier: str | None = None) -> dict[str, Any]: ...
    def refresh(self, refresh_token: str) -> dict[str, Any]: ...
    def resend_verification(self, email: str) -> None: ...
    def forgot_password(self, email: str) -> None: ...
    def reset_password(self, user_id: str, new_password: str) -> None: ...
    def get_profile(self, user_id: str) -> dict[str, Any] | None: ...
    def require_active_profile(self, user_id: str) -> dict[str, Any]: ...
    def update_username(self, user_id: str, username: str) -> dict[str, Any]: ...
    def list_profiles(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]: ...
    def set_suspended(self, user_id: str, suspended: bool) -> dict[str, Any]: ...
    def set_role(self, user_id: str, role: str) -> dict[str, Any]: ...
    def signout(self, access_token: str | None, user_id: str | None = None) -> None: ...


class SupabaseAuthService:
    """Production auth service using Supabase Auth (anon client) + profiles table (service_role)."""

    def __init__(self) -> None:
        from supabase import create_client

        if not backend_config.supabase_url or not backend_config.supabase_anon_key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_ANON_KEY must be set for auth routes.")
        self.anon_client = create_client(
            backend_config.supabase_url,
            backend_config.supabase_anon_key,
        )
        self.admin_client = create_client(
            backend_config.supabase_url,
            backend_config.supabase_service_role_key,
        )

    def username_exists(self, username: str, exclude_user_id: str | None = None) -> bool:
        q = (
            self.admin_client.table("profiles")
            .select("id")
            .ilike("username", username)
            .limit(1)
        )
        resp = q.execute()
        if not resp.data:
            return False
        if exclude_user_id and str(resp.data[0]["id"]) == str(exclude_user_id):
            return False
        return True

    def _serialize_profile(self, user_id: str, fallback_email: str = "", fallback_username: str = "", email_verified: bool = False) -> dict[str, Any]:
        profile = self.get_profile(user_id)
        if profile:
            return profile
        return {
            "id": user_id,
            "username": fallback_username or fallback_email.split("@")[0],
            "email": fallback_email,
            "email_verified": email_verified,
            "avatar_url": None,
            "role": "user",
            "created_at": None,
        }

    def signup(self, username: str, email: str, password: str) -> dict[str, Any]:
        if self.username_exists(username):
            raise AuthServiceError("That username is already taken.", status_code=409)

        try:
            resp = self.anon_client.auth.sign_up(
                {
                    "email": email,
                    "password": password,
                    "options": {
                        "data": {"username": username},
                        "email_redirect_to": f"{backend_config.frontend_url}/auth/callback",
                    },
                }
            )
        except Exception as exc:
            msg = str(exc)
            if "already registered" in msg.lower() or "already exists" in msg.lower():
                raise AuthServiceError("An account with this email already exists.", status_code=409) from exc
            logger.warning("Supabase signup failed: %s", msg)
            raise AuthServiceError(msg or "Sign up failed.", status_code=400) from exc

        user = getattr(resp, "user", None)
        session = getattr(resp, "session", None)
        if user is None:
            raise AuthServiceError("Could not create account.", status_code=400)

        # Supabase returns empty identities when email already exists (enumeration protection)
        identities = getattr(user, "identities", None)
        if isinstance(identities, list) and len(identities) == 0:
            raise AuthServiceError("An account with this email already exists.", status_code=409)

        email_verified = bool(getattr(user, "email_confirmed_at", None))
        return {
            "user": self._serialize_profile(
                str(user.id),
                fallback_email=str(getattr(user, "email", email)),
                fallback_username=username,
                email_verified=email_verified,
            ),
            "email_verification_required": not email_verified and session is None,
            "access_token": getattr(session, "access_token", None) if session else None,
            "refresh_token": getattr(session, "refresh_token", None) if session else None,
        }

    def signin(self, email: str, password: str) -> dict[str, Any]:
        try:
            resp = self.anon_client.auth.sign_in_with_password({"email": email, "password": password})
        except Exception as exc:
            msg = str(exc).lower()
            if "email not confirmed" in msg:
                raise AuthServiceError(
                    "Please verify your email address before signing in. You can resend the verification email below.",
                    status_code=403,
                ) from exc
            raise AuthServiceError("Invalid email or password.", status_code=401) from exc

        user = getattr(resp, "user", None)
        session = getattr(resp, "session", None)
        if not user or not session:
            raise AuthServiceError("Invalid email or password.", status_code=401)

        email_verified = bool(getattr(user, "email_confirmed_at", None))
        if backend_config.require_verified_email and not email_verified:
            raise AuthServiceError(
                "Please verify your email address before signing in.",
                status_code=403,
            )

        profile = self.require_active_profile(str(user.id))
        return {
            "user": profile,
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
        }

    def get_google_auth_url(self, redirect_to: str | None = None) -> dict[str, str]:
        if not backend_config.supabase_url:
            raise AuthServiceError("Supabase authentication is not configured.", status_code=500)
        target_redirect = _validate_oauth_redirect(redirect_to)
        code_verifier, code_challenge = _generate_pkce_pair()
        query = urlencode(
            {
                "provider": "google",
                "redirect_to": target_redirect,
                "code_challenge": code_challenge,
                "code_challenge_method": "s256",
            }
        )
        base_url = backend_config.supabase_url.rstrip("/")
        return {
            "google_auth_url": f"{base_url}/auth/v1/authorize?{query}",
            "code_verifier": code_verifier,
        }

    def exchange_code(self, code: str, code_verifier: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"auth_code": code}
        if code_verifier:
            params["code_verifier"] = code_verifier
        try:
            resp = self.anon_client.auth.exchange_code_for_session(params)
        except Exception as exc:
            raise AuthServiceError("Invalid or expired authorization code.", status_code=400) from exc

        user = getattr(resp, "user", None)
        session = getattr(resp, "session", None)
        if not user or not session:
            raise AuthServiceError("Failed to exchange authorization code.", status_code=400)

        profile = self.require_active_profile(str(user.id))
        return {
            "user": profile,
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
        }

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        try:
            resp = self.anon_client.auth.refresh_session(refresh_token)
        except Exception as exc:
            raise AuthServiceError("Session expired. Please sign in again.", status_code=401) from exc

        user = getattr(resp, "user", None)
        session = getattr(resp, "session", None)
        if not user or not session:
            raise AuthServiceError("Session expired. Please sign in again.", status_code=401)

        profile = self.require_active_profile(str(user.id))
        return {
            "user": profile,
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
        }

    def resend_verification(self, email: str) -> None:
        try:
            self.anon_client.auth.resend(
                {
                    "type": "signup",
                    "email": email,
                    "options": {"email_redirect_to": f"{backend_config.frontend_url}/auth/callback"},
                }
            )
        except Exception as exc:
            logger.warning("Resend verification error for %s: %s", email, exc)
            # Don't leak whether an account exists

    def forgot_password(self, email: str) -> None:
        try:
            self.anon_client.auth.reset_password_for_email(
                email,
                options={"redirect_to": f"{backend_config.frontend_url}/auth/reset-password"},
            )
        except Exception as exc:
            logger.warning("Password reset request error for %s: %s", email, exc)
            # Don't leak whether an account exists

    def reset_password(self, user_id: str, new_password: str) -> None:
        try:
            self.admin_client.auth.admin.update_user_by_id(str(user_id), {"password": new_password})
            clear_profile_cache(str(user_id))
        except Exception as exc:
            logger.error("Password reset failed for user %s: %s", user_id, exc)
            raise AuthServiceError("Could not reset password. Please request a new reset link.", status_code=400) from exc

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        resp = (
            self.admin_client.table("profiles")
            .select("id, username, email, email_verified, avatar_url, role, suspended_at, created_at")
            .eq("id", user_id)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def require_active_profile(self, user_id: str) -> dict[str, Any]:
        cached = _get_profile_cache(id(self), user_id)
        if cached is not None:
            if cached.get("suspended_at") is not None:
                raise AuthServiceError("Account is suspended. Please contact support.", status_code=403)
            return cached

        profile = self.get_profile(user_id)
        if profile is None:
            raise AuthServiceError("Account profile is unavailable.", status_code=403)
        if profile.get("suspended_at") is not None:
            raise AuthServiceError("Account is suspended. Please contact support.", status_code=403)
        _store_profile_cache(id(self), user_id, profile)
        return profile

    def update_username(self, user_id: str, username: str) -> dict[str, Any]:
        if self.username_exists(username, exclude_user_id=user_id):
            raise AuthServiceError("That username is already taken.", status_code=409)
        resp = (
            self.admin_client.table("profiles")
            .update({"username": username})
            .eq("id", user_id)
            .execute()
        )
        if not resp.data:
            raise AuthServiceError("Profile not found.", status_code=404)
        clear_profile_cache(user_id)
        return resp.data[0]

    def list_profiles(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        resp = (
            self.admin_client.table("profiles")
            .select("id, username, email, email_verified, avatar_url, role, suspended_at, created_at")
            .order("created_at", desc=True)
            .range(offset, offset + limit - 1)
            .execute()
        )
        return resp.data or []

    def set_suspended(self, user_id: str, suspended: bool) -> dict[str, Any]:
        from datetime import datetime, timezone

        value = datetime.now(timezone.utc).isoformat() if suspended else None
        resp = (
            self.admin_client.table("profiles")
            .update({"suspended_at": value})
            .eq("id", user_id)
            .execute()
        )
        if not resp.data:
            raise AuthServiceError("Profile not found.", status_code=404)
        clear_profile_cache(user_id)
        return resp.data[0]

    def set_role(self, user_id: str, role: str) -> dict[str, Any]:
        if role not in ("user", "admin"):
            raise AuthServiceError("Role must be 'user' or 'admin'.", status_code=400)
        resp = (
            self.admin_client.table("profiles")
            .update({"role": role})
            .eq("id", user_id)
            .execute()
        )
        if not resp.data:
            raise AuthServiceError("Profile not found.", status_code=404)
        clear_profile_cache(user_id)
        return resp.data[0]

    def signout(self, access_token: str | None, user_id: str | None = None) -> None:
        if user_id:
            clear_profile_cache(user_id)
        if not access_token:
            return
        try:
            self.admin_client.auth.admin.sign_out(access_token)
        except Exception as exc:
            logger.debug("Server-side signout skipped: %s", exc)


class InMemoryAuthService:
    """In-memory auth service for unit tests without live Supabase."""

    def __init__(self) -> None:
        self.users_by_email: dict[str, dict[str, Any]] = {}
        self.users_by_id: dict[str, dict[str, Any]] = {}
        self.passwords: dict[str, str] = {}
        self.resent_emails: list[str] = []
        self.reset_emails: list[str] = []

    def username_exists(self, username: str, exclude_user_id: str | None = None) -> bool:
        target = username.lower()
        for u in self.users_by_id.values():
            if u["username"].lower() == target and u["id"] != exclude_user_id:
                return True
        return False

    def signup(self, username: str, email: str, password: str) -> dict[str, Any]:
        key = email.lower()
        if self.username_exists(username):
            raise AuthServiceError("That username is already taken.", status_code=409)
        if key in self.users_by_email:
            raise AuthServiceError("An account with this email already exists.", status_code=409)
        user_id = str(uuid4())
        user = {
            "id": user_id,
            "username": username,
            "email": key,
            "email_verified": False,
            "avatar_url": None,
            "role": "user",
            "suspended_at": None,
            "created_at": "2026-12-29T00:00:00+00:00",
        }
        self.users_by_email[key] = user
        self.users_by_id[user_id] = user
        self.passwords[key] = password
        return {
            "user": user,
            "email_verification_required": True,
            "access_token": None,
            "refresh_token": None,
        }

    def mark_verified(self, email: str) -> None:
        user = self.users_by_email.get(email.lower())
        if user:
            user["email_verified"] = True
            clear_profile_cache(user["id"])

    def suspend_user(self, user_id: str) -> None:
        user = self.users_by_id.get(user_id)
        if user:
            user["suspended_at"] = "2026-12-29T12:00:00+00:00"
            clear_profile_cache(user_id)

    def signin(self, email: str, password: str) -> dict[str, Any]:
        key = email.lower()
        user = self.users_by_email.get(key)
        if not user or self.passwords.get(key) != password:
            raise AuthServiceError("Invalid email or password.", status_code=401)
        if backend_config.require_verified_email and not user["email_verified"]:
            raise AuthServiceError(
                "Please verify your email address before signing in.",
                status_code=403,
            )
        profile = self.require_active_profile(user["id"])
        return {
            "user": profile,
            "access_token": f"test-access-{user['id']}",
            "refresh_token": f"test-refresh-{user['id']}",
        }

    def get_google_auth_url(self, redirect_to: str | None = None) -> dict[str, str]:
        target_redirect = _validate_oauth_redirect(redirect_to)
        code_verifier, code_challenge = _generate_pkce_pair()
        query = urlencode(
            {
                "provider": "google",
                "redirect_to": target_redirect,
                "code_challenge": code_challenge,
                "code_challenge_method": "s256",
            }
        )
        return {
            "google_auth_url": f"https://example.supabase.co/auth/v1/authorize?{query}",
            "code_verifier": code_verifier,
        }

    def exchange_code(self, code: str, code_verifier: str | None = None) -> dict[str, Any]:
        if not code.startswith("valid-code-"):
            raise AuthServiceError("Invalid or expired authorization code.", status_code=400)
        uid = code.removeprefix("valid-code-")
        profile = self.require_active_profile(uid)
        return {
            "user": profile,
            "access_token": f"test-access-{uid}",
            "refresh_token": f"test-refresh-{uid}",
        }

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        if not refresh_token.startswith("test-refresh-"):
            raise AuthServiceError("Session expired. Please sign in again.", status_code=401)
        uid = refresh_token.removeprefix("test-refresh-")
        profile = self.require_active_profile(uid)
        return {
            "user": profile,
            "access_token": f"test-access-{uid}-rotated",
            "refresh_token": f"test-refresh-{uid}",
        }

    def resend_verification(self, email: str) -> None:
        self.resent_emails.append(email.lower())

    def forgot_password(self, email: str) -> None:
        self.reset_emails.append(email.lower())

    def reset_password(self, user_id: str, new_password: str) -> None:
        user = self.users_by_id.get(user_id)
        if not user:
            raise AuthServiceError("Profile not found.", status_code=404)
        self.passwords[user["email"]] = new_password
        clear_profile_cache(user_id)

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        return self.users_by_id.get(user_id)

    def require_active_profile(self, user_id: str) -> dict[str, Any]:
        cached = _get_profile_cache(id(self), user_id)
        if cached is not None:
            if cached.get("suspended_at") is not None:
                raise AuthServiceError("Account is suspended. Please contact support.", status_code=403)
            return cached
        profile = self.get_profile(user_id)
        if profile is None:
            raise AuthServiceError("Account profile is unavailable.", status_code=403)
        if profile.get("suspended_at") is not None:
            raise AuthServiceError("Account is suspended. Please contact support.", status_code=403)
        _store_profile_cache(id(self), user_id, profile)
        return profile

    def update_username(self, user_id: str, username: str) -> dict[str, Any]:
        if self.username_exists(username, exclude_user_id=user_id):
            raise AuthServiceError("That username is already taken.", status_code=409)
        user = self.users_by_id.get(user_id)
        if not user:
            raise AuthServiceError("Profile not found.", status_code=404)
        user["username"] = username
        clear_profile_cache(user_id)
        return user

    def list_profiles(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        rows = list(self.users_by_id.values())
        return rows[offset : offset + limit]

    def set_suspended(self, user_id: str, suspended: bool) -> dict[str, Any]:
        user = self.users_by_id.get(user_id)
        if not user:
            raise AuthServiceError("Profile not found.", status_code=404)
        user["suspended_at"] = "2026-12-29T12:00:00+00:00" if suspended else None
        clear_profile_cache(user_id)
        return user

    def set_role(self, user_id: str, role: str) -> dict[str, Any]:
        if role not in ("user", "admin"):
            raise AuthServiceError("Role must be 'user' or 'admin'.", status_code=400)
        user = self.users_by_id.get(user_id)
        if not user:
            raise AuthServiceError("Profile not found.", status_code=404)
        user["role"] = role
        clear_profile_cache(user_id)
        return user

    def signout(self, access_token: str | None, user_id: str | None = None) -> None:
        if user_id:
            clear_profile_cache(user_id)
        return None


def create_default_auth_service() -> AuthService:
    if backend_config.supabase_configured and backend_config.supabase_anon_key:
        return SupabaseAuthService()
    return InMemoryAuthService()

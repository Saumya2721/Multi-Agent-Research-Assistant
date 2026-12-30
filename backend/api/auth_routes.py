"""Auth & session endpoints issuing HttpOnly cookies backed by Supabase JWTs."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from backend.api.schemas import (
    AuthResponse,
    EmailRequest,
    ExchangeCodeRequest,
    ResetPasswordRequest,
    SessionExchangeRequest,
    SignInRequest,
    SignUpRequest,
    UpdateProfileRequest,
    UserProfileResponse,
)
from backend.core.auth import (
    AuthenticatedUser,
    check_origin_for_cookie_csrf,
    get_current_user,
    verify_supabase_token,
)
from backend.core.config import backend_config
from backend.core.rate_limit import enforce_auth_rate_limit
from backend.services.auth_service import AuthService, AuthServiceError, clear_profile_cache


def _set_session_cookies(response: Response, access_token: str, refresh_token: str | None) -> None:
    cookie_kwargs = {
        "httponly": True,
        "secure": backend_config.cookie_secure,
        "samesite": backend_config.cookie_samesite,
        "path": "/",
    }
    if backend_config.cookie_domain:
        cookie_kwargs["domain"] = backend_config.cookie_domain

    response.set_cookie(
        key=backend_config.access_cookie_name,
        value=access_token,
        max_age=backend_config.access_cookie_max_age,
        **cookie_kwargs,
    )
    if refresh_token:
        response.set_cookie(
            key=backend_config.refresh_cookie_name,
            value=refresh_token,
            max_age=backend_config.refresh_cookie_max_age,
            **cookie_kwargs,
        )


def _clear_session_cookies(response: Response) -> None:
    kwargs: dict = {"path": "/"}
    if backend_config.cookie_domain:
        kwargs["domain"] = backend_config.cookie_domain
    response.delete_cookie(backend_config.access_cookie_name, **kwargs)
    response.delete_cookie(backend_config.refresh_cookie_name, **kwargs)


def create_auth_router(auth_service: AuthService) -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
    def signup(body: SignUpRequest, request: Request, response: Response) -> AuthResponse:
        enforce_auth_rate_limit("signup", request)
        try:
            result = auth_service.signup(body.username, body.email, body.password)
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        if result.get("access_token"):
            _set_session_cookies(response, result["access_token"], result.get("refresh_token"))

        return AuthResponse(
            user=UserProfileResponse(**result["user"]),
            email_verification_required=bool(result.get("email_verification_required", True)),
            message="Account created. Please check your email to verify your address before signing in."
            if result.get("email_verification_required", True)
            else "Account created and signed in.",
        )

    @router.post("/signin", response_model=AuthResponse)
    def signin(body: SignInRequest, request: Request, response: Response) -> AuthResponse:
        enforce_auth_rate_limit("signin", request)
        try:
            result = auth_service.signin(body.email, body.password)
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        _set_session_cookies(response, result["access_token"], result.get("refresh_token"))
        return AuthResponse(
            user=UserProfileResponse(**result["user"]),
            email_verification_required=False,
            message="Signed in successfully.",
        )

    @router.post("/session", response_model=AuthResponse)
    def exchange_session(body: SessionExchangeRequest, response: Response) -> AuthResponse:
        """Convert Supabase callback JWT tokens into HttpOnly server cookies."""
        verified = verify_supabase_token(body.access_token)
        _set_session_cookies(response, body.access_token, body.refresh_token)
        profile = auth_service.get_profile(verified.id) or {
            "id": verified.id,
            "username": (verified.email or "user").split("@")[0],
            "email": verified.email or "",
            "email_verified": verified.email_verified,
        }
        return AuthResponse(
            user=UserProfileResponse(**profile),
            email_verification_required=not profile.get("email_verified", True),
            message="Session established.",
        )

    @router.post("/refresh", response_model=AuthResponse)
    def refresh_session(request: Request, response: Response) -> AuthResponse:
        check_origin_for_cookie_csrf(request)
        refresh_token = request.cookies.get(backend_config.refresh_cookie_name)
        if not refresh_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No refresh token cookie.")
        try:
            result = auth_service.refresh(refresh_token)
        except AuthServiceError as exc:
            _clear_session_cookies(response)
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        _set_session_cookies(response, result["access_token"], result.get("refresh_token"))
        return AuthResponse(
            user=UserProfileResponse(**result["user"]),
            email_verification_required=False,
            message="Session refreshed.",
        )

    @router.get("/google", status_code=status.HTTP_200_OK)
    def google_login(
        response: Response,
        redirect_to: str | None = Query(None, description="Frontend callback URL after Google sign-in"),
    ) -> dict[str, Any]:
        """Generate a Supabase Google OAuth PKCE S256 URL and store verifier in HttpOnly cookie."""
        try:
            auth_data = auth_service.get_google_auth_url(redirect_to=redirect_to)
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        verifier = auth_data.get("code_verifier")
        if verifier:
            cookie_kwargs: dict[str, Any] = {
                "httponly": True,
                "secure": backend_config.cookie_secure,
                "samesite": backend_config.cookie_samesite,
                "max_age": 600,
                "path": "/",
            }
            if backend_config.cookie_domain:
                cookie_kwargs["domain"] = backend_config.cookie_domain
            response.set_cookie(key="oauth_code_verifier", value=verifier, **cookie_kwargs)

        return {
            "google_auth_url": auth_data["google_auth_url"],
            "enabled": backend_config.google_oauth_enabled,
        }

    @router.post("/google/callback", response_model=AuthResponse)
    def google_callback(
        body: ExchangeCodeRequest,
        request: Request,
        response: Response,
    ) -> AuthResponse:
        """Exchange Google OAuth PKCE code using HttpOnly oauth_code_verifier cookie."""
        verifier = body.code_verifier or request.cookies.get("oauth_code_verifier")
        try:
            result = auth_service.exchange_code(body.code, code_verifier=verifier)
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        del_kwargs: dict[str, Any] = {"path": "/"}
        if backend_config.cookie_domain:
            del_kwargs["domain"] = backend_config.cookie_domain
        response.delete_cookie("oauth_code_verifier", **del_kwargs)
        _set_session_cookies(response, result["access_token"], result.get("refresh_token"))
        return AuthResponse(
            user=UserProfileResponse(**result["user"]),
            email_verification_required=False,
            message="Signed in with Google.",
        )

    @router.post("/exchange-code", response_model=AuthResponse)
    def exchange_code(
        body: ExchangeCodeRequest,
        request: Request,
        response: Response,
    ) -> AuthResponse:
        """Exchange a Supabase PKCE ?code= authorization code into HttpOnly cookies."""
        verifier = body.code_verifier or request.cookies.get("oauth_code_verifier")
        try:
            result = auth_service.exchange_code(body.code, code_verifier=verifier)
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        response.delete_cookie("oauth_code_verifier", path="/")
        _set_session_cookies(response, result["access_token"], result.get("refresh_token"))
        return AuthResponse(
            user=UserProfileResponse(**result["user"]),
            email_verification_required=False,
            message="Session established.",
        )

    @router.get("/callback", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    def auth_callback_redirect(
        code: str | None = Query(None),
        error: str | None = Query(None),
        error_description: str | None = Query(None),
    ) -> RedirectResponse:
        """Fallback redirect to frontend callback page with strict host allowlist."""
        params: dict[str, str] = {}
        if code:
            params["code"] = code
        if error:
            params["error"] = error
        if error_description:
            params["error_description"] = error_description
        query = f"?{urlencode(params)}" if params else ""
        target = f"{backend_config.frontend_url}/auth/callback{query}".replace("\\", "/")
        parsed = urlparse(target)
        allowed_hosts = {
            urlparse(backend_config.frontend_url).netloc,
            "localhost:5173",
            "127.0.0.1:5173",
            "localhost:3000",
            "127.0.0.1:3000",
        }
        if parsed.scheme in ("http", "https") and parsed.netloc in allowed_hosts:
            return RedirectResponse(url=target)
        return RedirectResponse(url=f"{backend_config.frontend_url}/auth/callback")

    @router.post("/reset-password", status_code=status.HTTP_200_OK)
    def reset_password(
        body: ResetPasswordRequest,
        request: Request,
        response: Response,
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> dict[str, str]:
        """Update password using verified recovery token/cookie and force fresh sign-in."""
        try:
            auth_service.reset_password(user.id, body.new_password)
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        clear_profile_cache(user.id)
        _clear_session_cookies(response)
        return {"message": "Password reset successfully. Please sign in with your new password."}

    @router.post("/signout", status_code=status.HTTP_200_OK)
    def signout(request: Request, response: Response) -> dict[str, str]:
        check_origin_for_cookie_csrf(request)
        token = request.cookies.get(backend_config.access_cookie_name)
        user_id: str | None = None
        if token:
            try:
                user_id = verify_supabase_token(token).id
            except Exception:
                user_id = None
        auth_service.signout(token, user_id=user_id)
        clear_profile_cache(user_id)
        _clear_session_cookies(response)
        return {"message": "Signed out."}

    @router.post("/resend-verification", status_code=status.HTTP_200_OK)
    def resend_verification(body: EmailRequest, request: Request) -> dict[str, str]:
        enforce_auth_rate_limit("resend", request)
        auth_service.resend_verification(body.email)
        return {"message": "If an unverified account exists for that email, a verification link has been sent."}

    @router.post("/forgot-password", status_code=status.HTTP_200_OK)
    def forgot_password(body: EmailRequest, request: Request) -> dict[str, str]:
        enforce_auth_rate_limit("forgot", request)
        auth_service.forgot_password(body.email)
        return {"message": "If an account exists for that email, a password reset link has been sent."}

    @router.get("/me", response_model=UserProfileResponse)
    def get_me(user: AuthenticatedUser = Depends(get_current_user)) -> UserProfileResponse:
        profile = auth_service.get_profile(user.id)
        if profile:
            return UserProfileResponse(**profile)
        return UserProfileResponse(
            id=user.id,
            username=(user.email or "user").split("@")[0],
            email=user.email or "",
            email_verified=user.email_verified,
        )

    @router.patch("/me", response_model=UserProfileResponse)
    def update_me(
        body: UpdateProfileRequest,
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> UserProfileResponse:
        try:
            updated = auth_service.update_username(user.id, body.username)
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return UserProfileResponse(**updated)

    return router

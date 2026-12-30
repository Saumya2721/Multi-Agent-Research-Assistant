"""Admin RBAC endpoints and internal M2M health route."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from backend.api.schemas import UserProfileResponse
from backend.core.auth import AuthenticatedUser
from backend.core.dependencies import require_admin_role, require_internal_service
from backend.services.auth_service import AuthService, AuthServiceError


class UpdateRoleRequest(BaseModel):
    role: Literal["user", "admin"]


class UpdateSettingsRequest(BaseModel):
    default_max_papers: int | None = Field(default=None, ge=1, le=15)
    max_papers_limit: int | None = Field(default=None, ge=1, le=15)


def create_admin_router(auth_service: AuthService) -> APIRouter:
    router = APIRouter(prefix="/admin", tags=["admin"])

    @router.get("/settings")
    def get_admin_settings(
        request: Request,
        _admin: AuthenticatedUser = Depends(require_admin_role),
    ) -> dict[str, int]:
        store = getattr(request.app.state, "store", None)
        if store is not None and hasattr(store, "get_app_settings"):
            cfg = store.get_app_settings()
            request.app.state.max_papers_config = dict(cfg)
            return dict(cfg)
        return dict(request.app.state.max_papers_config)

    @router.patch("/settings")
    def update_admin_settings(
        body: UpdateSettingsRequest,
        request: Request,
        _admin: AuthenticatedUser = Depends(require_admin_role),
    ) -> dict[str, int]:
        store = getattr(request.app.state, "store", None)
        cfg = (
            store.get_app_settings()
            if store is not None and hasattr(store, "get_app_settings")
            else dict(request.app.state.max_papers_config)
        )
        new_limit = body.max_papers_limit if body.max_papers_limit is not None else cfg["max_papers_limit"]
        new_default = body.default_max_papers if body.default_max_papers is not None else cfg["default_max_papers"]
        if new_default > new_limit:
            new_default = new_limit
        if store is not None and hasattr(store, "update_app_settings"):
            updated = store.update_app_settings(int(new_default), int(new_limit))
        else:
            updated = {"default_max_papers": int(new_default), "max_papers_limit": int(new_limit)}
        request.app.state.max_papers_config = dict(updated)
        return dict(updated)

    @router.get("/mcp/status")
    def get_mcp_status(
        _admin: AuthenticatedUser = Depends(require_admin_role),
    ) -> dict[str, list[dict]]:
        from llm.tools.mcp_client import create_default_mcp_manager

        return {"servers": create_default_mcp_manager().status()}

    @router.get("/users", response_model=list[UserProfileResponse])
    def list_users(
        limit: int = Query(default=100, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        _admin: AuthenticatedUser = Depends(require_admin_role),
    ) -> list[UserProfileResponse]:
        return [UserProfileResponse(**p) for p in auth_service.list_profiles(limit=limit, offset=offset)]

    @router.post("/users/{user_id}/suspend", response_model=UserProfileResponse)
    def suspend_user(
        user_id: str,
        admin_user: AuthenticatedUser = Depends(require_admin_role),
    ) -> UserProfileResponse:
        if user_id == admin_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Admins cannot suspend their own account.",
            )
        try:
            return UserProfileResponse(**auth_service.set_suspended(user_id, True))
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.post("/users/{user_id}/unsuspend", response_model=UserProfileResponse)
    def unsuspend_user(
        user_id: str,
        _admin: AuthenticatedUser = Depends(require_admin_role),
    ) -> UserProfileResponse:
        try:
            return UserProfileResponse(**auth_service.set_suspended(user_id, False))
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @router.patch("/users/{user_id}/role", response_model=UserProfileResponse)
    def update_user_role(
        user_id: str,
        body: UpdateRoleRequest,
        admin_user: AuthenticatedUser = Depends(require_admin_role),
    ) -> UserProfileResponse:
        if user_id == admin_user.id and body.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Admins cannot demote their own account.",
            )
        try:
            return UserProfileResponse(**auth_service.set_role(user_id, body.role))
        except AuthServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return router


def create_internal_router() -> APIRouter:
    router = APIRouter(prefix="/internal", tags=["internal"])

    @router.get("/ping")
    def internal_ping(_auth: dict[str, str] = Depends(require_internal_service)) -> dict[str, str]:
        return {"status": "ok", "auth": "internal_service"}

    return router

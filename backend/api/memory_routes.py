"""Long-term agent memory CRUD and GDPR export endpoints (owner-only, admins excluded)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from backend.api.schemas import (
    AgentMemoryResponse,
    CreateMemoryRequest,
    UpdateMemoryRequest,
)
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.services.memory_service import MemoryService


def is_admin_caller(request: Request, user: AuthenticatedUser) -> bool:
    """Resolve whether the caller is an admin via server-verified profile state."""
    profile = getattr(request.state, "profile", None)
    if not isinstance(profile, dict):
        auth_service = getattr(request.app.state, "auth_service", None)
        if auth_service is not None:
            try:
                profile = auth_service.get_profile(user.id)
                if isinstance(profile, dict):
                    request.state.profile = profile
            except Exception:
                profile = None
    if isinstance(profile, dict):
        return str(profile.get("role") or "user").lower() == "admin"
    return False


def _deny_admin(request: Request, user: AuthenticatedUser) -> None:
    """Mirror public.is_admin_user() RLS rule: admins cannot access private user memories."""
    if is_admin_caller(request, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin accounts are excluded from accessing private research memories.",
        )


def create_memory_router(get_memory_service) -> APIRouter:
    router = APIRouter(prefix="/memories", tags=["memories"])

    @router.get("", response_model=list[AgentMemoryResponse])
    def list_memories(
        request: Request,
        kind: str | None = Query(default=None, pattern="^(preference|decision|fact)$"),
        run_id: str | None = Query(default=None),
        include_disabled: bool = Query(default=True),
        user: AuthenticatedUser = Depends(get_current_user),
        mem: MemoryService = Depends(get_memory_service),
    ) -> list[dict[str, Any]]:
        _deny_admin(request, user)
        return mem.list_memories(
            user_id=user.id,
            kind=kind,
            run_id=run_id,
            include_disabled=include_disabled,
        )

    @router.get("/export")
    def export_memories(
        request: Request,
        user: AuthenticatedUser = Depends(get_current_user),
        mem: MemoryService = Depends(get_memory_service),
    ) -> Response:
        _deny_admin(request, user)
        payload = mem.export_memories(user_id=user.id)
        return Response(
            content=json.dumps(payload, indent=2, default=str),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="memories_export.json"'},
        )

    @router.post("", response_model=AgentMemoryResponse, status_code=status.HTTP_201_CREATED)
    def create_memory(
        request: Request,
        body: CreateMemoryRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        mem: MemoryService = Depends(get_memory_service),
    ) -> dict[str, Any]:
        _deny_admin(request, user)
        try:
            row, created = mem.create_memory(
                user_id=user.id,
                kind=body.kind,
                content=body.content,
                importance=body.importance,
                run_id=body.run_id,
                metadata={"source": "manual"},
                deduplicate=True,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if not created:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A very similar memory already exists.",
            )
        return row

    @router.patch("/{memory_id}", response_model=AgentMemoryResponse)
    def update_memory(
        request: Request,
        memory_id: str,
        body: UpdateMemoryRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        mem: MemoryService = Depends(get_memory_service),
    ) -> dict[str, Any]:
        _deny_admin(request, user)
        updated = mem.update_memory(
            memory_id=memory_id,
            user_id=user.id,
            updates=body.model_dump(exclude_unset=True),
        )
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found.")
        return updated

    @router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_memory(
        request: Request,
        memory_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        mem: MemoryService = Depends(get_memory_service),
    ) -> Response:
        _deny_admin(request, user)
        deleted = mem.delete_memory(memory_id=memory_id, user_id=user.id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found.")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router

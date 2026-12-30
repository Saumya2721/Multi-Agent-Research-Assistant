"""Sprint 2 API routes: persistent research objectives, reusable findings, and updates feed."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from backend.api.schemas import (
    CreateObjectiveRequest,
    FindingResponse,
    FindingVersionResponse,
    ObjectiveResponse,
    ResearchUpdateResponse,
    RunDetailResponse,
    RunSummaryResponse,
    UpdateObjectiveRequest,
)
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.services.knowledge_service import KnowledgeService
from backend.services.research import settings as llm_settings
from backend.services.store import QuotaExceededError, ResearchStore

logger = logging.getLogger(__name__)


def create_objectives_router(get_store, get_knowledge, get_queue) -> APIRouter:
    router = APIRouter(tags=["objectives-findings-updates"])

    def _enrich_with_latest_run(obj: dict[str, Any], db: ResearchStore, user_id: str) -> dict[str, Any]:
        last_run_id = obj.get("last_run_id")
        if not last_run_id:
            return {**obj, "last_run_status": None, "last_run_stage": None}
        run = db.get_run(str(last_run_id), user_id)
        if not run:
            return {**obj, "last_run_status": None, "last_run_stage": None}
        return {
            **obj,
            "last_run_status": run.get("status"),
            "last_run_stage": run.get("stage"),
        }

    # ── Research Objectives ──────────────────────────────────────────────────

    @router.post("/objectives", response_model=ObjectiveResponse, status_code=status.HTTP_201_CREATED)
    def create_objective(
        request: Request,
        body: CreateObjectiveRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        if body.model and body.model not in backend_config.allowed_models:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model '{body.model}' is not in the allowed models list.",
            )
        limits = request.app.state.max_papers_config
        data = body.model_dump()
        requested_max = data.get("max_papers") if data.get("max_papers") is not None else limits["default_max_papers"]
        data["max_papers"] = min(int(requested_max), int(limits["max_papers_limit"]))
        try:
            return ks.create_objective(
                user_id=user.id,
                data=data,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @router.get("/objectives", response_model=list[ObjectiveResponse])
    def list_objectives(
        status_filter: str | None = Query(default=None, alias="status", pattern="^(active|paused|archived)$"),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        rows = ks.list_objectives(user_id=user.id, status=status_filter)
        return [_enrich_with_latest_run(o, db, user.id) for o in rows]

    @router.get("/objectives/{objective_id}", response_model=ObjectiveResponse)
    def get_objective(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        obj = ks.get_objective(objective_id, user_id=user.id)
        if not obj:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return _enrich_with_latest_run(obj, db, user.id)

    @router.patch("/objectives/{objective_id}", response_model=ObjectiveResponse)
    def update_objective(
        request: Request,
        objective_id: str,
        body: UpdateObjectiveRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        if body.model and body.model not in backend_config.allowed_models:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model '{body.model}' is not in the allowed models list.",
            )
        updates = body.model_dump(exclude_unset=True)
        if "max_papers" in updates and updates["max_papers"] is not None:
            limits = request.app.state.max_papers_config
            updates["max_papers"] = min(int(updates["max_papers"]), int(limits["max_papers_limit"]))
        updated = ks.update_objective(objective_id, user.id, updates)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return _enrich_with_latest_run(updated, db, user.id)

    @router.post("/objectives/{objective_id}/pause", response_model=ObjectiveResponse)
    def pause_objective(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        updated = ks.set_objective_status(objective_id, user.id, "paused")
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return updated

    @router.post("/objectives/{objective_id}/resume", response_model=ObjectiveResponse)
    def resume_objective(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        updated = ks.set_objective_status(objective_id, user.id, "active")
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return updated

    @router.post("/objectives/{objective_id}/archive", response_model=ObjectiveResponse)
    def archive_objective(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        updated = ks.set_objective_status(objective_id, user.id, "archived")
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return updated

    @router.post("/objectives/{objective_id}/run-now", response_model=RunDetailResponse, status_code=status.HTTP_202_ACCEPTED)
    def run_objective_now(
        request: Request,
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        ks: KnowledgeService = Depends(get_knowledge),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict[str, Any]:
        profile = getattr(request.state, "profile", None)
        verified = bool(profile.get("email_verified")) if isinstance(profile, dict) else bool(user.email_verified)
        if backend_config.require_verified_email and not verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Please verify your email address before running research.",
            )
        obj = ks.get_objective(objective_id, user_id=user.id)
        if not obj:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        limits = db.get_app_settings() if hasattr(db, "get_app_settings") else request.app.state.max_papers_config
        request.app.state.max_papers_config = dict(limits)
        requested_max = obj.get("max_papers") or limits["default_max_papers"]
        options = {
            "max_papers": min(int(requested_max), int(limits["max_papers_limit"])),
            "citation_style": "apa",
            "model": obj.get("model") or llm_settings.model,
        }
        try:
            run, created = db.create_run_with_outbox(
                user_id=user.id,
                topic=obj["question"],
                options=options,
                idempotency_key=None,
                objective_id=objective_id,
                objective_version=int(obj.get("version") or 1),
                max_runs_per_hour=backend_config.max_runs_per_user_hour,
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Hourly research run quota exceeded.",
            ) from exc
        # Update last_run_id without pushing back scheduled next_run_at
        ks.set_objective_last_run(objective_id, run["id"])
        if created:
            try:
                q.enqueue({"run_id": run["id"]})
                db.mark_outbox_dispatched(run["id"])
            except Exception as exc:
                logger.error("Redis enqueue failed for objective run %s (outbox retained): %s", run["id"], exc)
        return run

    @router.get("/objectives/{objective_id}/runs", response_model=list[RunSummaryResponse])
    def list_objective_runs(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        if not ks.get_objective(objective_id, user_id=user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        all_runs = db.list_runs(user_id=user.id, limit=100, archived="all")
        return [r for r in all_runs if r.get("objective_id") == objective_id]

    @router.get("/objectives/{objective_id}/findings", response_model=list[FindingResponse])
    def list_objective_findings(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        if not ks.get_objective(objective_id, user_id=user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return ks.list_findings(user_id=user.id, objective_id=objective_id)

    @router.get("/objectives/{objective_id}/updates", response_model=list[ResearchUpdateResponse])
    def list_objective_updates(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        if not ks.get_objective(objective_id, user_id=user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return ks.list_updates(user_id=user.id, objective_id=objective_id)

    @router.get("/objectives/{objective_id}/papers")
    def list_objective_papers(
        objective_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        if not ks.get_objective(objective_id, user_id=user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return ks.list_objective_papers(objective_id, user.id)

    # ── Reusable Findings Library ────────────────────────────────────────────

    @router.get("/findings", response_model=list[FindingResponse])
    def list_findings(
        status_filter: str | None = Query(
            default=None,
            alias="status",
            pattern="^(active|updated|challenged|superseded|revoked)$",
        ),
        objective_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        return ks.list_findings(
            user_id=user.id,
            status=status_filter,
            objective_id=objective_id,
            limit=limit,
        )

    @router.get("/findings/search", response_model=list[FindingResponse])
    def search_findings(
        q: str = Query(..., min_length=1, max_length=300),
        limit: int = Query(default=20, ge=1, le=50),
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        return ks.search_findings(user_id=user.id, query=q, limit=limit)

    @router.get("/findings/{finding_id}/versions", response_model=list[FindingVersionResponse])
    def get_finding_versions(
        finding_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        versions = ks.get_finding_versions(finding_id=finding_id, user_id=user.id)
        if not versions:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found.")
        return versions

    @router.post("/findings/{finding_id}/revoke", response_model=FindingResponse)
    def revoke_finding(
        finding_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        revoked = ks.revoke_finding(finding_id=finding_id, user_id=user.id)
        if not revoked:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found.")
        return revoked

    # ── Updates Feed (In-App Notifications) ──────────────────────────────────

    @router.get("/updates", response_model=list[ResearchUpdateResponse])
    def list_updates(
        objective_id: str | None = Query(default=None),
        unread_only: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=100),
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> list[dict[str, Any]]:
        return ks.list_updates(
            user_id=user.id,
            objective_id=objective_id,
            unread_only=unread_only,
            limit=limit,
        )

    @router.post("/updates/{update_id}/read", response_model=ResearchUpdateResponse)
    def mark_update_read(
        update_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, Any]:
        updated = ks.mark_update_read(update_id=update_id, user_id=user.id)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Update not found.")
        return updated

    @router.post("/updates/read-all")
    def mark_all_updates_read(
        user: AuthenticatedUser = Depends(get_current_user),
        ks: KnowledgeService = Depends(get_knowledge),
    ) -> dict[str, int]:
        return {"marked_read": ks.mark_all_updates_read(user_id=user.id)}

    return router

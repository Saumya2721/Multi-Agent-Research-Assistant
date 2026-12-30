"""FastAPI application for the Multi-Agent Research Assistant."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware

from backend.api.admin_routes import create_admin_router, create_internal_router
from backend.api.auth_routes import create_auth_router
from backend.api.chat_routes import create_chat_router
from backend.api.documents_routes import create_documents_router
from backend.api.explainer_routes import create_explainer_router
from backend.api.memory_routes import create_memory_router
from backend.api.objectives_routes import create_objectives_router
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.services.auth_service import AuthService, create_default_auth_service
from backend.services.knowledge_service import (
    InMemoryKnowledgeService,
    KnowledgeService,
    create_default_knowledge_service,
)
from backend.services.memory_service import (
    InMemoryMemoryService,
    MemoryService,
    create_default_memory_service,
)
from backend.services.research import settings as llm_settings
from backend.api.schemas import (
    AnalyzeTopicRequest,
    AnalyzeTopicResponse,
    CreateRunRequest,
    ReportResponse,
    RerunRequest,
    RunDetailResponse,
    RunSummaryResponse,
    SimplifyReportResponse,
    SuggestSubtopicsRequest,
    SuggestSubtopicsResponse,
    UpdateRunRequest,
)
from backend.services.store import InMemoryStore, QuotaExceededError, ResearchStore, create_default_store
from llm.agents.topic_refiner import analyze_topic_scope, simplify_report, suggest_subtopics
from llm.rag.indexer import delete_collection

logger = logging.getLogger(__name__)


def create_app(
    store: ResearchStore | None = None,
    queue: RedisRunQueue | None = None,
    auth_service: AuthService | None = None,
    memory_service: MemoryService | None = None,
    knowledge_service: KnowledgeService | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Multi-Agent Research Assistant API",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=backend_config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    app.state.store = store or create_default_store()
    app.state.queue = queue or RedisRunQueue()
    app.state.auth_service = auth_service or create_default_auth_service()
    app.state.max_papers_config = {
        "default_max_papers": backend_config.default_max_papers,
        "max_papers_limit": backend_config.max_papers_limit,
    }
    if memory_service is not None:
        app.state.memory_service = memory_service
    elif isinstance(app.state.store, InMemoryStore):
        app.state.memory_service = InMemoryMemoryService()
    else:
        app.state.memory_service = create_default_memory_service()

    if knowledge_service is not None:
        app.state.knowledge_service = knowledge_service
    elif isinstance(app.state.store, InMemoryStore):
        app.state.knowledge_service = InMemoryKnowledgeService()
    else:
        app.state.knowledge_service = create_default_knowledge_service()

    app.include_router(create_auth_router(app.state.auth_service))
    app.include_router(create_admin_router(app.state.auth_service))
    app.include_router(create_internal_router())

    def get_store() -> ResearchStore:
        return app.state.store

    def get_queue() -> RedisRunQueue:
        return app.state.queue

    def get_memory_service() -> MemoryService:
        return app.state.memory_service

    def get_knowledge_service() -> KnowledgeService:
        return app.state.knowledge_service

    app.include_router(create_chat_router(get_store, memory_hook=app.state.memory_service))
    app.include_router(create_memory_router(get_memory_service))
    app.include_router(create_documents_router(get_store, get_knowledge_service, get_queue))
    app.include_router(create_explainer_router(get_store, get_queue))
    app.include_router(create_objectives_router(get_store, get_knowledge_service, get_queue))

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/config/limits")
    def get_config_limits(request: Request) -> dict[str, int | bool]:
        from llm.tools.manim_mcp import is_manim_mcp_enabled

        store = getattr(request.app.state, "store", None)
        if store is not None and hasattr(store, "get_app_settings"):
            cfg = store.get_app_settings()
            request.app.state.max_papers_config = dict(cfg)
            return {**cfg, "manim_render_enabled": is_manim_mcp_enabled()}
        return {**request.app.state.max_papers_config, "manim_render_enabled": is_manim_mcp_enabled()}

    @app.get("/readyz")
    def readyz(
        db: ResearchStore = Depends(get_store),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict[str, str]:
        db_ok = db.ping()
        redis_ok = q.ping()
        if not db_ok or not redis_ok:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"database": db_ok, "redis": redis_ok},
            )
        return {"status": "ready"}

    @app.post("/runs/analyze-topic", response_model=AnalyzeTopicResponse)
    def analyze_topic(
        body: AnalyzeTopicRequest,
        _user: AuthenticatedUser = Depends(get_current_user),
    ) -> dict:
        topic = body.topic.strip()
        result = analyze_topic_scope(topic)
        return {"topic": topic, **result}

    @app.post("/runs/suggest-subtopics", response_model=SuggestSubtopicsResponse)
    def get_subtopic_suggestions(
        body: SuggestSubtopicsRequest,
        _user: AuthenticatedUser = Depends(get_current_user),
    ) -> dict:
        return suggest_subtopics(
            topic=body.topic.strip(),
            expertise_level=body.expertise_level,
            count=body.count,
        )

    @app.post("/runs", response_model=RunDetailResponse, status_code=status.HTTP_202_ACCEPTED)
    def create_run(
        request: Request,
        body: CreateRunRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict:
        profile = getattr(request.state, "profile", None)
        verified = bool(profile.get("email_verified")) if isinstance(profile, dict) else bool(user.email_verified)
        if backend_config.require_verified_email and not verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Please verify your email address before running research.",
            )
        if body.model and body.model not in backend_config.allowed_models:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model '{body.model}' is not in the allowed models list.",
            )

        if body.idempotency_key:
            existing_run = db.get_run_by_idempotency_key(user.id, body.idempotency_key)
            if existing_run:
                return existing_run

        limits = db.get_app_settings() if hasattr(db, "get_app_settings") else request.app.state.max_papers_config
        request.app.state.max_papers_config = dict(limits)
        requested_max = body.max_papers if body.max_papers is not None else limits["default_max_papers"]
        effective_max = min(int(requested_max), int(limits["max_papers_limit"]))

        options = {
            "max_papers": effective_max,
            "citation_style": body.citation_style,
            "model": body.model or llm_settings.model,
            "expertise_level": body.expertise_level,
            "direction": (body.direction or "").strip(),
        }
        try:
            run, created = db.create_run_with_outbox(
                user_id=user.id,
                topic=body.topic,
                options=options,
                idempotency_key=body.idempotency_key,
                max_runs_per_hour=backend_config.max_runs_per_user_hour,
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Hourly research run quota exceeded.",
            ) from exc
        if created:
            try:
                q.enqueue({"run_id": run["id"]})
                db.mark_outbox_dispatched(run["id"])
            except Exception as exc:
                logger.error("Redis enqueue failed for run %s (outbox retained): %s", run["id"], exc)
        return run

    @app.get("/runs", response_model=list[RunSummaryResponse])
    def list_runs(
        limit: int = Query(default=24, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        q: str | None = Query(default=None, max_length=200),
        status_filter: str | None = Query(default=None, alias="status"),
        archived: str = Query(default="false", pattern="^(false|true|all)$"),
        tag: str | None = Query(default=None, max_length=40),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> list[dict]:
        return db.list_runs(
            user.id,
            limit=limit,
            offset=offset,
            q=q,
            status=status_filter,
            archived=archived,
            tag=tag,
        )

    @app.patch("/runs/{run_id}", response_model=RunDetailResponse)
    def update_run(
        run_id: str,
        body: UpdateRunRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict:
        updated = db.update_run_meta(run_id, user.id, body.model_dump(exclude_unset=True))
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        return updated

    @app.post("/runs/{run_id}/rerun", response_model=RunDetailResponse, status_code=status.HTTP_202_ACCEPTED)
    def rerun_research(
        request: Request,
        run_id: str,
        body: RerunRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict:
        profile = getattr(request.state, "profile", None)
        verified = bool(profile.get("email_verified")) if isinstance(profile, dict) else bool(user.email_verified)
        if backend_config.require_verified_email and not verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Please verify your email address before running research.",
            )
        original = db.get_run(run_id, user.id)
        if not original:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")

        if body.model and body.model not in backend_config.allowed_models:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model '{body.model}' is not in the allowed models list.",
            )
        model = body.model or (original.get("options") or {}).get("model") or llm_settings.model

        limits = db.get_app_settings() if hasattr(db, "get_app_settings") else request.app.state.max_papers_config
        request.app.state.max_papers_config = dict(limits)
        orig_opts = original.get("options") or {}
        requested_max = body.max_papers or orig_opts.get("max_papers") or limits["default_max_papers"]
        options = {
            "max_papers": min(int(requested_max), int(limits["max_papers_limit"])),
            "citation_style": orig_opts.get("citation_style", "apa"),
            "model": model,
            "expertise_level": body.expertise_level or orig_opts.get("expertise_level") or "intermediate",
            "direction": (
                body.direction.strip()
                if body.direction is not None
                else (orig_opts.get("direction") or "")
            ),
        }
        next_topic = body.topic.strip() if body.topic and body.topic.strip() else original["topic"]
        try:
            new_run, created = db.create_run_with_outbox(
                user_id=user.id,
                topic=next_topic,
                options=options,
                idempotency_key=None,
                max_runs_per_hour=backend_config.max_runs_per_user_hour,
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Hourly research run quota exceeded.",
            ) from exc
        if original.get("tags"):
            db.update_run_meta(new_run["id"], user.id, {"tags": list(original["tags"])})
        if created:
            try:
                q.enqueue({"run_id": new_run["id"]})
                db.mark_outbox_dispatched(new_run["id"])
            except Exception as exc:
                logger.error("Redis enqueue failed for rerun %s (outbox retained): %s", new_run["id"], exc)
        return new_run

    @app.get("/runs/{run_id}", response_model=RunDetailResponse)
    def get_run(
        run_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict:
        run = db.get_run(run_id, user.id)
        if not run:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        return run

    @app.get("/runs/{run_id}/report")
    def get_report(
        run_id: str,
        format: str = Query(default="json", pattern="^(json|markdown)$"),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ):
        report = db.get_report(run_id, user.id)
        if not report:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        if format == "markdown":
            return Response(
                content=report.get("formatted_markdown", ""),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="research_{run_id[:8]}.md"'},
            )
        return ReportResponse(**report)

    @app.post("/runs/{run_id}/simplify", response_model=SimplifyReportResponse)
    def simplify_run_report(
        run_id: str,
        refresh: bool = Query(default=False),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict:
        run = db.get_run(run_id, user.id)
        if not run:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        if run.get("status") != "succeeded":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only completed runs can be simplified.",
            )
        report = db.get_report(run_id, user.id)
        if not report:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found.")

        existing = (report.get("structured_synthesis") or {}).get("simplified_view")
        if existing and not refresh:
            return {"run_id": run_id, **existing, "cached": True}

        simplified = simplify_report(
            topic=run["topic"],
            synthesis=report.get("synthesis", ""),
            papers=report.get("papers", []),
            model=(run.get("options") or {}).get("model"),
        )
        db.save_simplified_view(run_id, user.id, simplified)
        return {"run_id": run_id, **simplified, "cached": False}

    @app.post("/runs/{run_id}/retry", response_model=RunDetailResponse, status_code=status.HTTP_202_ACCEPTED)
    def retry_run(
        run_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict:
        run = db.get_run(run_id, user.id)
        if not run:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        if run["status"] not in ("failed",):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only failed runs can be retried.",
            )
        if int(run.get("attempt_count", 0)) >= backend_config.max_retry_attempts:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Maximum retry attempts ({backend_config.max_retry_attempts}) reached.",
            )
        updated = db.retry_run(run_id, user.id, max_attempts=backend_config.max_retry_attempts)
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Run could not be requeued for retry.",
            )
        try:
            q.enqueue({"run_id": run_id})
            db.mark_outbox_dispatched(run_id)
        except Exception as exc:
            logger.error("Redis enqueue failed for retry %s (outbox retained): %s", run_id, exc)
        return updated

    @app.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_run(
        run_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> Response:
        deleted = db.delete_run(run_id, user.id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        if deleted.get("rag_collection"):
            delete_collection(deleted["rag_collection"])
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return app


_DEFAULT_APP: FastAPI | None = None


def __getattr__(name: str) -> Any:
    """Lazily build the default FastAPI app so importing `create_app` never touches live .env services."""
    global _DEFAULT_APP
    if name == "app":
        if _DEFAULT_APP is None:
            _DEFAULT_APP = create_app()
        return _DEFAULT_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

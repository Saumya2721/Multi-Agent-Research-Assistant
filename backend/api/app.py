"""FastAPI application for the Multi-Agent Research Assistant."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware

from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.services.research import query_papers, settings as llm_settings
from backend.api.schemas import (
    ChatMessageResponse,
    ChatRequest,
    CreateRunRequest,
    ReportResponse,
    RunDetailResponse,
    RunSummaryResponse,
)
from backend.services.store import ResearchStore, create_default_store
from llm.rag.indexer import delete_collection

logger = logging.getLogger(__name__)


def create_app(
    store: ResearchStore | None = None,
    queue: RedisRunQueue | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Multi-Agent Research Assistant API",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=backend_config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    app.state.store = store or create_default_store()
    app.state.queue = queue or RedisRunQueue()

    def get_store() -> ResearchStore:
        return app.state.store

    def get_queue() -> RedisRunQueue:
        return app.state.queue

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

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

    @app.post("/runs", response_model=RunDetailResponse, status_code=status.HTTP_202_ACCEPTED)
    def create_run(
        body: CreateRunRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict:
        if body.model and body.model not in backend_config.allowed_models:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model '{body.model}' is not in the allowed models list.",
            )

        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        recent_count = db.count_recent_runs(user.id, since)
        if recent_count >= backend_config.max_runs_per_user_hour:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Hourly research run quota exceeded.",
            )

        options = {
            "max_papers": body.max_papers,
            "citation_style": body.citation_style,
            "model": body.model or llm_settings.model,
        }
        run, created = db.create_run_with_outbox(
            user_id=user.id,
            topic=body.topic,
            options=options,
            idempotency_key=body.idempotency_key,
        )
        if created:
            try:
                q.enqueue({"run_id": run["id"]})
                db.mark_outbox_dispatched(run["id"])
            except Exception as exc:
                logger.error("Redis enqueue failed for run %s (outbox retained): %s", run["id"], exc)
        return run

    @app.get("/runs", response_model=list[RunSummaryResponse])
    def list_runs(
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> list[dict]:
        return db.list_runs(user.id, limit=limit, offset=offset)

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
        updated = db.retry_run(run_id, user.id)
        q.enqueue({"run_id": run_id})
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

    @app.get("/runs/{run_id}/messages", response_model=list[ChatMessageResponse])
    def list_messages(
        run_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> list[dict]:
        if not db.get_run(run_id, user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        return db.list_messages(run_id, user.id)

    @app.post("/runs/{run_id}/chat", response_model=ChatMessageResponse)
    def chat_with_run(
        run_id: str,
        body: ChatRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict:
        run = db.get_run(run_id, user.id)
        if not run:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        if run.get("rag_status") != "indexed" or not run.get("rag_collection"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Follow-up Q&A is unavailable because RAG indexing is not complete for this run.",
            )

        db.add_message(run_id, user.id, "user", body.question)
        result = query_papers(
            topic=run["topic"],
            question=body.question,
            run_id=run_id,
            collection_name=run["rag_collection"],
        )
        assistant_msg = db.add_message(
            run_id=run_id,
            user_id=user.id,
            role="assistant",
            content=result.get("answer", ""),
            sources=result.get("sources", []),
        )
        return assistant_msg

    return app


app = create_app()

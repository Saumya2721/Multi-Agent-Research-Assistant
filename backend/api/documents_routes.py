"""User PDF/document ingestion endpoints reusing the verified-claim & coverage pipeline."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from backend.api.schemas import RunDetailResponse
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.services.documents import DocumentValidationError, validate_and_extract_pdf
from backend.services.knowledge_service import KnowledgeService
from backend.services.research import settings as llm_settings
from backend.services.store import QuotaExceededError, ResearchStore

logger = logging.getLogger(__name__)

_READ_CHUNK_BYTES = 64 * 1024


def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an uploaded file in chunks and abort immediately if it exceeds max_bytes."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = upload.file.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"PDF exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _execute_document_upload(
    *,
    request: Request,
    file: UploadFile,
    topic: str | None,
    expertise_level: str,
    direction: str | None,
    objective_id: str | None,
    objective_version: int | None,
    user: AuthenticatedUser,
    db: ResearchStore,
    ks: KnowledgeService,
    q: RedisRunQueue,
) -> dict[str, Any]:
    profile = getattr(request.state, "profile", None)
    verified = bool(profile.get("email_verified")) if isinstance(profile, dict) else bool(user.email_verified)
    if backend_config.require_verified_email and not verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before uploading documents.",
        )

    pdf_bytes = _read_upload_bounded(file, llm_settings.max_pdf_bytes)
    try:
        paper = validate_and_extract_pdf(pdf_bytes, filename=file.filename)
    except DocumentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    level = expertise_level if expertise_level in ("beginner", "intermediate", "advanced") else "intermediate"
    clean_topic = (topic or "").strip() or paper["title"]
    clean_direction = (direction or "").strip()

    # Raw PDF bytes are NOT stored on disk, and extracted text is placed in the
    # transient service_role-only run_upload_payloads table (never research_runs.options).
    options: dict[str, Any] = {
        "max_papers": 1,
        "citation_style": "apa",
        "model": llm_settings.model,
        "expertise_level": level,
        "direction": clean_direction,
        "source": "user_upload",
        "document_id": paper["document_id"],
        "filename": file.filename or "document.pdf",
    }
    try:
        run, created = db.create_run_with_outbox(
            user_id=user.id,
            topic=clean_topic,
            options=options,
            idempotency_key=None,
            objective_id=objective_id,
            objective_version=objective_version,
            max_runs_per_hour=backend_config.max_runs_per_user_hour,
            upload_paper=paper,
        )
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Hourly research run quota exceeded.",
        ) from exc
    if objective_id and created:
        try:
            ks.set_objective_last_run(objective_id, run["id"])
        except Exception as ks_exc:
            logger.warning("Could not update objective last_run_id for upload %s: %s", run["id"], ks_exc)

    if created:
        try:
            q.enqueue({"run_id": run["id"]})
            db.mark_outbox_dispatched(run["id"])
        except Exception as exc:
            logger.error("Redis enqueue failed for upload run %s (outbox retained): %s", run["id"], exc)

    return run


def create_documents_router(get_store, get_knowledge, get_queue) -> APIRouter:
    router = APIRouter(tags=["documents"])

    @router.post("/runs/from-document", response_model=RunDetailResponse, status_code=status.HTTP_202_ACCEPTED)
    def run_from_document(
        request: Request,
        file: UploadFile = File(...),
        topic: str | None = Form(default=None),
        expertise_level: str = Form(default="intermediate"),
        direction: str | None = Form(default=None),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        ks: KnowledgeService = Depends(get_knowledge),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict[str, Any]:
        return _execute_document_upload(
            request=request,
            file=file,
            topic=topic,
            expertise_level=expertise_level,
            direction=direction,
            objective_id=None,
            objective_version=None,
            user=user,
            db=db,
            ks=ks,
            q=q,
        )

    @router.post(
        "/objectives/{objective_id}/documents",
        response_model=RunDetailResponse,
        status_code=status.HTTP_202_ACCEPTED,
    )
    def upload_document_to_objective(
        request: Request,
        objective_id: str,
        file: UploadFile = File(...),
        topic: str | None = Form(default=None),
        expertise_level: str = Form(default="intermediate"),
        direction: str | None = Form(default=None),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        ks: KnowledgeService = Depends(get_knowledge),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict[str, Any]:
        obj = ks.get_objective(objective_id, user_id=user.id)
        if not obj:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Objective not found.")
        return _execute_document_upload(
            request=request,
            file=file,
            topic=topic or obj["question"],
            expertise_level=expertise_level,
            direction=direction,
            objective_id=objective_id,
            objective_version=int(obj.get("version") or 1),
            user=user,
            db=db,
            ks=ks,
            q=q,
        )

    return router

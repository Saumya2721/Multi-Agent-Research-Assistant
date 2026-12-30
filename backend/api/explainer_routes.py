"""Manim Code & Video Explainer routes (multi-agent chunk curation -> storyboard -> codegen -> AST guard)."""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import RedirectResponse

from backend.api.schemas import (
    CreateExplainerRequest,
    ExplainerResponse,
    RenderExplainerRequest,
    UpdateExplainerRequest,
)
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.services.store import ResearchStore
from llm.explainer import generate_manim_code, run_explainer_pipeline, validate_manim_code
from llm.tools.manim_mcp import is_manim_mcp_enabled

logger = logging.getLogger(__name__)

_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_VIDEO_BUCKET = "explainer-videos"


def _slug(text: str) -> str:
    return (_SAFE_SLUG_RE.sub("_", (text or "explainer").lower()).strip("_")[:48]) or "explainer"


def _delete_video_object(storage_path: str | None) -> None:
    if not storage_path or not backend_config.supabase_configured:
        return
    try:
        from supabase import create_client

        client = create_client(backend_config.supabase_url, backend_config.supabase_service_role_key)
        client.storage.from_(_VIDEO_BUCKET).remove([storage_path])
    except Exception as exc:
        logger.warning("Could not delete explainer video object %s: %s", storage_path, exc)


def create_explainer_router(get_store, get_queue) -> APIRouter:
    router = APIRouter(tags=["explainers"])

    def _require_run(db: ResearchStore, run_id: str, user_id: str) -> dict[str, Any]:
        run = db.get_run(run_id, user_id)
        if not run:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        return run

    @router.get("/runs/{run_id}/explainers", response_model=list[ExplainerResponse])
    def list_explainers(
        run_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        _require_run(db, run_id, user.id)
        return db.list_explainers(run_id, user.id)

    @router.post(
        "/runs/{run_id}/explainers",
        response_model=ExplainerResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_explainer(
        run_id: str,
        body: CreateExplainerRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        run = _require_run(db, run_id, user.id)
        if run.get("status") != "succeeded":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Explainer can only be generated after the research run succeeds.",
            )
        report = db.get_report(run_id, user.id)
        if not report or not (report.get("papers") or []):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No paper sources are available for this run.",
            )

        rag_chunks = db.list_rag_chunks(run_id, user.id, limit=40) if hasattr(db, "list_rag_chunks") else []
        level = body.expertise_level or (run.get("options") or {}).get("expertise_level") or "intermediate"
        result = run_explainer_pipeline(
            topic=run["topic"],
            papers=report.get("papers") or [],
            rag_chunks=rag_chunks,
            paper_id=body.paper_id,
            expertise_level=level,
            use_latex=bool(body.use_latex),
            max_chunks=body.max_chunks,
            model=(run.get("options") or {}).get("model"),
        )
        return db.create_explainer(
            run_id=run_id,
            user_id=user.id,
            data={
                "paper_id": body.paper_id,
                "expertise_level": result["expertise_level"],
                "use_latex": bool(body.use_latex),
                "title": result["title"],
                "storyboard": result["storyboard"],
                "manim_code": result["manim_code"],
                "scene_class": result["scene_class"],
                "validation_status": result["validation_status"],
                "validation_errors": result["validation_errors"],
                "validation_warnings": result["validation_warnings"],
                "pipeline_methods": result["pipeline_methods"],
                "duration_seconds": result["duration_seconds"],
                "render_status": "not_requested",
            },
        )

    @router.patch("/runs/{run_id}/explainers/{explainer_id}", response_model=ExplainerResponse)
    def update_explainer(
        run_id: str,
        explainer_id: str,
        body: UpdateExplainerRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        run = _require_run(db, run_id, user.id)
        existing = db.get_explainer(run_id, explainer_id, user.id)
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Explainer not found.")

        updates: dict[str, Any] = {}
        use_latex = body.use_latex if body.use_latex is not None else bool(existing.get("use_latex", False))
        updates["use_latex"] = use_latex

        next_storyboard = existing.get("storyboard") or {}
        if body.storyboard is not None:
            next_storyboard = body.storyboard
            scenes = next_storyboard.get("scenes") or []
            total = sum(max(1, int(s.get("duration_seconds") or 10)) for s in scenes if isinstance(s, dict))
            next_storyboard = {**next_storyboard, "total_duration_seconds": total}
            updates["storyboard"] = next_storyboard
            updates["duration_seconds"] = total
            if next_storyboard.get("title"):
                updates["title"] = str(next_storyboard["title"])[:120]

        if body.title is not None and body.title.strip():
            updates["title"] = body.title.strip()[:120]

        next_code = existing.get("manim_code") or ""
        if body.regenerate_code:
            gen = generate_manim_code(
                storyboard=next_storyboard,
                use_latex=use_latex,
                model=(run.get("options") or {}).get("model"),
            )
            next_code = gen["code"]
            val = gen["validation"]
            methods = dict(existing.get("pipeline_methods") or {})
            methods["codegen"] = gen["method"]
            updates["pipeline_methods"] = methods
        elif body.manim_code is not None:
            next_code = body.manim_code
            val = validate_manim_code(next_code, use_latex=use_latex)
        else:
            val = validate_manim_code(next_code, use_latex=use_latex)

        updates["manim_code"] = next_code
        updates["validation_status"] = "valid" if val["valid"] else "invalid"
        updates["validation_errors"] = list(val.get("errors") or [])
        updates["validation_warnings"] = list(val.get("warnings") or [])
        if val.get("scene_classes"):
            updates["scene_class"] = val["scene_classes"][0]

        # Reset stale video if code changed
        if body.manim_code is not None or body.regenerate_code:
            updates["render_status"] = "not_requested"
            updates["render_error"] = None

        updated = db.update_explainer(run_id, explainer_id, user.id, updates)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Explainer not found.")
        return updated

    @router.get("/runs/{run_id}/explainers/{explainer_id}/script")
    def download_explainer_script(
        run_id: str,
        explainer_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> Response:
        _require_run(db, run_id, user.id)
        existing = db.get_explainer(run_id, explainer_id, user.id)
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Explainer not found.")
        filename = f"explainer_{_slug(existing.get('title') or explainer_id)}.py"
        return Response(
            content=existing.get("manim_code") or "",
            media_type="text/x-python",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @router.post(
        "/runs/{run_id}/explainers/{explainer_id}/render",
        response_model=ExplainerResponse,
        status_code=status.HTTP_202_ACCEPTED,
    )
    def render_explainer_video(
        run_id: str,
        explainer_id: str,
        body: RenderExplainerRequest | None = None,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
        q: RedisRunQueue = Depends(get_queue),
    ) -> dict[str, Any]:
        _require_run(db, run_id, user.id)
        existing = db.get_explainer(run_id, explainer_id, user.id)
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Explainer not found.")
        if existing.get("validation_status") != "valid":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot render invalid Manim code. Fix AST validation errors first.",
            )
        if not is_manim_mcp_enabled():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Server-side MP4 rendering is disabled. Download the .py script to run locally/Colab, "
                    "or enable ENABLE_MCP_MANIM=true with an isolated Manim MCP container."
                ),
            )

        quality = (body.quality if body else "low")
        updated = db.update_explainer(
            run_id,
            explainer_id,
            user.id,
            {"render_status": "queued", "render_error": None},
        )
        payload = {
            "event_type": "explainer.render",
            "run_id": run_id,
            "explainer_id": explainer_id,
            "user_id": user.id,
            "quality": quality,
        }
        try:
            q.enqueue(payload)
        except Exception as exc:
            logger.error("Redis enqueue failed for explainer render %s: %s", explainer_id, exc)
            db.update_explainer(
                run_id,
                explainer_id,
                user.id,
                {"render_status": "failed", "render_error": "Could not enqueue render job."},
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not enqueue video render job right now.",
            ) from exc
        return updated or existing

    @router.get("/runs/{run_id}/explainers/{explainer_id}/video")
    def get_explainer_video(
        run_id: str,
        explainer_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> Response:
        _require_run(db, run_id, user.id)
        existing = db.get_explainer(run_id, explainer_id, user.id)
        if not existing or existing.get("render_status") != "ready" or not existing.get("video_storage_path"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rendered video is not available.")
        if not backend_config.supabase_configured:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video storage is not configured.")
        try:
            from supabase import create_client

            client = create_client(backend_config.supabase_url, backend_config.supabase_service_role_key)
            signed = client.storage.from_(_VIDEO_BUCKET).create_signed_url(existing["video_storage_path"], 300)
            url = signed.get("signedURL") or signed.get("signed_url")
            if not url:
                raise RuntimeError("Missing signed URL")
            return RedirectResponse(url=url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
        except Exception as exc:
            logger.warning("Failed to create signed URL for %s: %s", explainer_id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not generate video download link.",
            ) from exc

    @router.delete("/runs/{run_id}/explainers/{explainer_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_explainer(
        run_id: str,
        explainer_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> Response:
        _require_run(db, run_id, user.id)
        deleted = db.delete_explainer(run_id, explainer_id, user.id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Explainer not found.")
        _delete_video_object(deleted.get("video_storage_path"))
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router

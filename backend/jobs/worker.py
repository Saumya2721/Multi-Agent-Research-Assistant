"""Private Redis worker that executes LangGraph research runs with leases and heartbeats."""

from __future__ import annotations

import logging
import socket
import threading
import time

from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.jobs.scheduler import run_scheduler_tick
from backend.services.knowledge_service import KnowledgeService, create_default_knowledge_service
from backend.services.research import settings as llm_settings, stream_research
from backend.services.store import ResearchStore, create_default_store
from llm.core.telemetry import RunTelemetry
from llm.rag.embeddings import active_embedding_model

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [worker] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)


def process_run(
    run_id: str,
    store: ResearchStore,
    worker_id: str,
    knowledge: KnowledgeService | None = None,
) -> None:
    """Execute a single research run under an attempt lease."""
    attempt = store.claim_attempt(
        run_id=run_id,
        worker_id=worker_id,
        lease_seconds=backend_config.worker_lease_seconds,
    )
    if not attempt:
        logger.info("Skipping run_id=%s (missing or already succeeded)", run_id)
        return

    attempt_id = attempt["id"]
    run = store.get_run(run_id)
    if not run:
        store.fail_attempt(run_id, attempt_id, "Run record not found after claiming attempt.")
        return

    stop_heartbeat = threading.Event()

    def _heartbeat_loop() -> None:
        while not stop_heartbeat.wait(backend_config.worker_heartbeat_seconds):
            try:
                store.heartbeat_attempt(attempt_id, backend_config.worker_lease_seconds)
            except Exception as exc:
                logger.warning("Heartbeat failed for attempt=%s: %s", attempt_id, exc)

    hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
    hb_thread.start()

    try:
        options = run.get("options") or {}
        initial_state = {
            "topic": run["topic"],
            "run_id": run_id,
            "user_id": run.get("user_id") or "",
            "workflow_version": llm_settings.workflow_version,
            "max_papers": options.get("max_papers", llm_settings.max_papers),
            "max_queries": options.get("max_queries", llm_settings.max_queries),
            "max_retries": options.get("max_retries", llm_settings.max_retries),
            "citation_style": options.get("citation_style", llm_settings.citation_style),
            "model": options.get("model", llm_settings.model),
            "expertise_level": options.get("expertise_level", "intermediate"),
            "direction": options.get("direction", ""),
            "rag_collection": run.get("rag_collection") or f"run_{run_id}",
            "branch_statuses": {},
            "retry_count": 0,
            "errors": [],
        }

        telemetry = RunTelemetry(run_id=run_id, workflow_version=llm_settings.workflow_version)
        final_state: dict = {"branch_statuses": {}}
        if options.get("source") == "user_upload":
            from backend.services.documents import run_single_document_pipeline

            uploaded_paper = (
                store.get_upload_payload(run_id)
                if hasattr(store, "get_upload_payload")
                else None
            )
            if uploaded_paper is None and isinstance(options.get("uploaded_paper"), dict):
                uploaded_paper = dict(options["uploaded_paper"])
            if uploaded_paper is None:
                raise RuntimeError("Uploaded document payload is missing.")

            store.update_run_stage(run_id, attempt_id, "analyzing_document")
            telemetry.record_node("document_pipeline")
            final_state = run_single_document_pipeline(
                paper=uploaded_paper,
                topic=run["topic"],
                run_id=run_id,
                user_id=run.get("user_id") or "",
                rag_collection=run.get("rag_collection") or f"run_{run_id}",
                model=options.get("model", llm_settings.model),
                expertise_level=options.get("expertise_level", "intermediate"),
                direction=options.get("direction", ""),
            )
        else:
            for step in stream_research(initial_state, stream_mode="updates"):
                for node_name, update in step.items():
                    telemetry.record_node(node_name)
                    stage = update.get("status")
                    if stage:
                        store.update_run_stage(run_id, attempt_id, stage)
                    for k, v in update.items():
                        if k == "errors" and k in final_state:
                            final_state[k] = final_state[k] + v
                        elif k == "branch_statuses" and isinstance(v, dict):
                            merged = dict(final_state.get("branch_statuses") or {})
                            merged.update(v)
                            final_state["branch_statuses"] = merged
                        else:
                            final_state[k] = v

        explicit_rag_status = final_state.get("rag_status")
        rag_branch = (final_state.get("branch_statuses") or {}).get("rag_indexing")
        if explicit_rag_status in ("indexed", "skipped", "failed"):
            rag_status = explicit_rag_status
        elif rag_branch == "completed" or final_state.get("rag_indexed"):
            rag_status = "indexed"
        elif rag_branch in ("skipped", "not_applicable") or final_state.get("status") == "rag_skipped":
            rag_status = "skipped"
        else:
            rag_status = "failed"

        telemetry_summary = telemetry.build_summary(final_state)
        is_upload = options.get("source") == "user_upload"
        if is_upload:
            telemetry_summary["source"] = "user_upload"
        search_scope = (
            {"providers": ["user_upload"], "paper_count": telemetry_summary["paper_count"]}
            if is_upload
            else {
                "queries": final_state.get("search_queries") or [],
                "providers": list((final_state.get("retrieval_diagnostics") or {}).keys()),
                "paper_count": telemetry_summary["paper_count"],
                "coverage_counts": telemetry_summary["coverage_counts"],
            }
        )

        store.save_run_results(
            run_id=run_id,
            attempt_id=attempt_id,
            papers=final_state.get("papers_completed", []),
            synthesis=final_state.get("synthesis", ""),
            formatted_markdown=final_state.get("formatted_output", ""),
            errors=final_state.get("errors", []),
            rag_status=rag_status,
            rag_collection=final_state.get("rag_collection") or run.get("rag_collection"),
            rag_chunk_count=int(final_state.get("rag_chunk_count", 0) or 0),
            embedding_model=active_embedding_model(),
            rag_skip_reason=final_state.get("rag_skip_reason"),
            branch_statuses=final_state.get("branch_statuses") or {},
            structured_synthesis=final_state.get("structured_synthesis") or {},
            claim_verification_summary=final_state.get("claim_verification_summary") or {},
            workflow_version=llm_settings.workflow_version,
            telemetry=telemetry_summary,
            search_scope=search_scope,
        )

        if is_upload and hasattr(store, "delete_upload_payload"):
            try:
                store.delete_upload_payload(run_id)
            except Exception as del_exc:
                logger.warning("Could not delete transient upload payload for run_id=%s: %s", run_id, del_exc)

        # Sprint 2: Canonical papers, reusable findings, and objective change detection
        if knowledge is not None and run.get("user_id"):
            try:
                struct_syn = final_state.get("structured_synthesis") or {}
                knowledge.ingest_run_knowledge(
                    user_id=run["user_id"],
                    run_id=run_id,
                    papers=final_state.get("papers_completed", []),
                    disagreements=struct_syn.get("disagreements") or [],
                    objective_id=run.get("objective_id"),
                )
                if run.get("objective_id"):
                    knowledge.record_objective_run_outcome(run["objective_id"], run_id, succeeded=True)
            except Exception as ks_exc:
                logger.warning("Knowledge ingestion failed for run_id=%s (report preserved): %s", run_id, ks_exc)

        logger.info(
            "Completed run_id=%s attempt_id=%s duration_ms=%s rag_status=%s",
            run_id,
            attempt_id,
            telemetry_summary["total_duration_ms"],
            rag_status,
        )
    except Exception as exc:
        logger.exception("Run failed run_id=%s attempt_id=%s", run_id, attempt_id)
        store.fail_attempt(run_id, attempt_id, str(exc))
        if knowledge is not None and run.get("objective_id"):
            try:
                knowledge.record_objective_run_outcome(
                    run["objective_id"],
                    run_id,
                    succeeded=False,
                    error_message=str(exc),
                )
            except Exception as ks_exc:
                logger.warning("Failed to record objective failure outcome: %s", ks_exc)
    finally:
        stop_heartbeat.set()
        hb_thread.join(timeout=2)


def sweep_outbox_once(store: ResearchStore, queue: RedisRunQueue, limit: int = 50) -> int:
    """Dispatch pending transactional outbox entries onto Redis."""
    dispatched = 0
    for item in store.list_pending_outbox(limit=limit):
        run_id = item.get("run_id")
        outbox_id = item.get("id")
        if not run_id:
            continue
        try:
            queue.enqueue(item.get("payload") or {"run_id": run_id})
            store.mark_outbox_dispatched(run_id)
            dispatched += 1
        except Exception as exc:
            logger.warning("Outbox dispatch failed for run_id=%s: %s", run_id, exc)
            if outbox_id:
                store.mark_outbox_failed(outbox_id, str(exc))
    return dispatched


def reclaim_stalled_once(store: ResearchStore, queue: RedisRunQueue) -> list[str]:
    """Reclaim expired worker leases and sweep any newly created outbox rows."""
    requeued = store.reclaim_stalled_attempts(max_attempts=backend_config.max_retry_attempts)
    if requeued:
        logger.warning("Reclaimed stalled runs: %s", requeued)
        sweep_outbox_once(store, queue)
    return requeued


def process_explainer_render(
    *,
    run_id: str,
    explainer_id: str,
    user_id: str,
    quality: str,
    store: ResearchStore,
) -> None:
    """Render an AST-validated Manim script via the isolated external Manim MCP server."""
    from llm.explainer.validator import validate_manim_code
    from llm.tools.manim_mcp import render_via_manim_mcp

    existing = store.get_explainer(run_id, explainer_id, user_id)
    if not existing:
        logger.info("Skipping explainer render (missing explainer_id=%s)", explainer_id)
        return

    val = validate_manim_code(existing.get("manim_code") or "", use_latex=bool(existing.get("use_latex", False)))
    if not val["valid"]:
        store.update_explainer(
            run_id,
            explainer_id,
            user_id,
            {"render_status": "failed", "render_error": "AST validation failed before render."},
        )
        return

    store.update_explainer(run_id, explainer_id, user_id, {"render_status": "rendering", "render_error": None})
    result = render_via_manim_mcp(
        code=existing.get("manim_code") or "",
        scene_class=existing.get("scene_class") or "PaperExplainer",
        user_id=user_id,
        quality=quality,
    )
    if result.get("status") == "ready":
        storage_path: str | None = None
        if result.get("video_bytes") and backend_config.supabase_configured:
            try:
                from supabase import create_client

                client = create_client(backend_config.supabase_url, backend_config.supabase_service_role_key)
                storage_path = f"{user_id}/{explainer_id}.mp4"
                client.storage.from_("explainer-videos").upload(
                    storage_path,
                    result["video_bytes"],
                    {"content-type": "video/mp4", "upsert": "true"},
                )
            except Exception as exc:
                store.update_explainer(
                    run_id,
                    explainer_id,
                    user_id,
                    {"render_status": "failed", "render_error": f"Video storage upload failed: {exc}"[:300]},
                )
                return
        store.update_explainer(
            run_id,
            explainer_id,
            user_id,
            {
                "render_status": "ready",
                "render_error": None,
                "video_storage_path": storage_path,
            },
        )
        logger.info("Rendered explainer video explainer_id=%s", explainer_id)
        return

    store.update_explainer(
        run_id,
        explainer_id,
        user_id,
        {
            "render_status": result.get("status", "failed"),
            "render_error": str(result.get("error") or "Render failed.")[:300],
        },
    )


def run_worker_loop() -> None:
    store = create_default_store()
    knowledge = create_default_knowledge_service()
    queue = RedisRunQueue()
    worker_id = f"{socket.gethostname()}-{int(time.time())}"
    logger.info("Worker %s started, listening on queue=%s", worker_id, queue.queue_key)

    stop_maint = threading.Event()

    def _maintenance_loop() -> None:
        interval = max(5, min(backend_config.outbox_sweep_seconds, backend_config.lease_reclaim_seconds))
        last_scheduler_tick = 0.0
        while not stop_maint.wait(interval):
            try:
                reclaim_stalled_once(store, queue)
                sweep_outbox_once(store, queue)
                now_mono = time.monotonic()
                if now_mono - last_scheduler_tick >= max(15, backend_config.scheduler_tick_seconds):
                    last_scheduler_tick = now_mono
                    scheduled = run_scheduler_tick(store, knowledge, queue, holder_id=worker_id)
                    if scheduled:
                        logger.info("Scheduler queued objective runs: %s", scheduled)
            except Exception as exc:
                logger.warning("Worker maintenance tick failed: %s", exc)

    maint_thread = threading.Thread(target=_maintenance_loop, daemon=True)
    maint_thread.start()

    try:
        while True:
            try:
                job = queue.dequeue(timeout_seconds=20)
                if job and job.get("event_type") == "explainer.render" and job.get("explainer_id"):
                    process_explainer_render(
                        run_id=str(job["run_id"]),
                        explainer_id=str(job["explainer_id"]),
                        user_id=str(job.get("user_id") or ""),
                        quality=str(job.get("quality") or "low"),
                        store=store,
                    )
                elif job and job.get("run_id"):
                    process_run(job["run_id"], store, worker_id, knowledge=knowledge)
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                logger.error("Worker loop error: %s", exc)
                time.sleep(2)
    except KeyboardInterrupt:
        logger.info("Worker %s shutting down gracefully", worker_id)
    finally:
        stop_maint.set()
        maint_thread.join(timeout=2)


if __name__ == "__main__":
    run_worker_loop()

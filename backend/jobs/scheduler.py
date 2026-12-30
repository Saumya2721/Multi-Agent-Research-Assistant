"""Durable Postgres-lease-locked objective scheduler reusing the existing Redis queue & worker."""

from __future__ import annotations

from datetime import datetime, timezone
import logging

from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.services.knowledge_service import KnowledgeService, compute_window_bucket
from backend.services.research import settings as llm_settings
from backend.services.store import QuotaExceededError, ResearchStore

logger = logging.getLogger(__name__)


def run_scheduler_tick(
    store: ResearchStore,
    knowledge: KnowledgeService,
    queue: RedisRunQueue,
    holder_id: str,
    now: datetime | None = None,
) -> list[str]:
    """Check due active research objectives once under a distributed lease.

    Enforces deterministic window-bucket idempotency, per-user hourly quotas,
    and avoids duplicate catch-up floods if ticks were missed.
    """
    if not knowledge.acquire_scheduler_lease("objective_scheduler", holder_id, lease_seconds=60):
        return []

    current = now or datetime.now(timezone.utc)
    due = knowledge.list_due_objectives(now_iso=current.isoformat())
    scheduled_run_ids: list[str] = []

    for obj in due:
        obj_id = obj["id"]
        user_id = obj["user_id"]
        cadence = obj.get("cadence", "weekly")
        if cadence == "manual":
            continue

        # Skip if objective already has a queued/running run
        if store.has_active_run_for_objective(user_id=user_id, objective_id=obj_id):
            logger.info("Skipping scheduled objective=%s (already has active run)", obj_id)
            continue

        limits = (
            store.get_app_settings()
            if hasattr(store, "get_app_settings")
            else {
                "default_max_papers": backend_config.default_max_papers,
                "max_papers_limit": backend_config.max_papers_limit,
            }
        )
        bucket = compute_window_bucket(cadence, now=current)
        idempotency_key = f"obj:{obj_id}:{bucket}"
        options = {
            "max_papers": min(
                int(obj.get("max_papers") or limits["default_max_papers"]),
                int(limits["max_papers_limit"]),
            ),
            "citation_style": "apa",
            "model": obj.get("model") or llm_settings.model,
        }
        try:
            run, created = store.create_run_with_outbox(
                user_id=user_id,
                topic=obj["question"],
                options=options,
                idempotency_key=idempotency_key,
                objective_id=obj_id,
                objective_version=int(obj.get("version") or 1),
                max_runs_per_hour=backend_config.max_runs_per_user_hour,
            )
        except QuotaExceededError:
            logger.warning("Deferring objective=%s user=%s (hourly quota exceeded)", obj_id, user_id)
            continue

        if created:
            knowledge.advance_objective_schedule(obj_id, cadence, run_id=run["id"])
            try:
                queue.enqueue({"run_id": run["id"]})
                store.mark_outbox_dispatched(run["id"])
            except Exception as exc:
                logger.error("Scheduler enqueue failed for run=%s (outbox retained): %s", run["id"], exc)
            scheduled_run_ids.append(run["id"])

    return scheduled_run_ids

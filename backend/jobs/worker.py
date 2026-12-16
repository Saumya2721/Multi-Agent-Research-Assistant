"""Private Redis worker that executes LangGraph research runs with leases and heartbeats."""

from __future__ import annotations

import logging
import socket
import threading
import time

from backend.core.config import backend_config
from backend.jobs.queue import RedisRunQueue
from backend.services.research import settings as llm_settings, stream_research
from backend.services.store import ResearchStore, create_default_store

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [worker] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)


def process_run(run_id: str, store: ResearchStore, worker_id: str) -> None:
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
            "max_papers": options.get("max_papers", llm_settings.max_papers),
            "citation_style": options.get("citation_style", llm_settings.citation_style),
            "model": options.get("model", llm_settings.model),
            "rag_collection": run.get("rag_collection") or f"run_{run_id}",
            "retry_count": 0,
            "errors": [],
        }

        final_state: dict = {}
        for step in stream_research(initial_state, stream_mode="updates"):
            for _node_name, update in step.items():
                stage = update.get("status")
                if stage:
                    store.update_run_stage(run_id, attempt_id, stage)
                for k, v in update.items():
                    if k == "errors" and k in final_state:
                        final_state[k] = final_state[k] + v
                    else:
                        final_state[k] = v

        rag_indexed = bool(final_state.get("rag_indexed", False))
        rag_status = "indexed" if rag_indexed else (
            "skipped" if final_state.get("status") == "rag_skipped" else "failed"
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
            embedding_model=llm_settings.hf_embedding_model,
        )
        logger.info("Completed run_id=%s attempt_id=%s", run_id, attempt_id)
    except Exception as exc:
        logger.exception("Run failed run_id=%s attempt_id=%s", run_id, attempt_id)
        store.fail_attempt(run_id, attempt_id, str(exc))
    finally:
        stop_heartbeat.set()
        hb_thread.join(timeout=2)


def run_worker_loop() -> None:
    store = create_default_store()
    queue = RedisRunQueue()
    worker_id = f"{socket.gethostname()}-{int(time.time())}"
    logger.info("Worker %s started, listening on queue=%s", worker_id, queue.queue_key)

    while True:
        try:
            job = queue.dequeue(timeout_seconds=5)
            if job and job.get("run_id"):
                process_run(job["run_id"], store, worker_id)
        except Exception as exc:
            logger.error("Worker loop error: %s", exc)
            time.sleep(2)


if __name__ == "__main__":
    run_worker_loop()

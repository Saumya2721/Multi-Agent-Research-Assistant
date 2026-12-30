"""Sprint 2 persistence service for canonical papers, reusable findings, objectives, updates & leases."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Protocol
from uuid import uuid4

from backend.core.config import backend_config
from backend.services.notifications import InAppNotificationChannel, NotificationDispatcher
from llm.agents.change_detector import detect_objective_changes
from llm.agents.knowledge_updater import (
    classify_finding_change,
    extract_findings_from_paper,
    resolve_paper_identity,
)
from llm.rag.findings_index import (
    index_finding_embedding,
    keyword_rank_findings,
    semantic_search_finding_ids,
)

logger = logging.getLogger(__name__)

CADENCE_DELTAS: dict[str, timedelta] = {
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
    "biweekly": timedelta(days=14),
    "monthly": timedelta(days=30),
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _utcnow()).isoformat()


def compute_next_run_at(cadence: str, from_dt: datetime | None = None) -> str | None:
    if cadence == "manual":
        return None
    delta = CADENCE_DELTAS.get(cadence, CADENCE_DELTAS["weekly"])
    return ((from_dt or _utcnow()) + delta).isoformat()


def compute_window_bucket(cadence: str, now: datetime | None = None) -> str:
    dt = (now or _utcnow()).astimezone(timezone.utc)
    if cadence == "daily":
        return dt.strftime("%Y-%m-%d")
    if cadence == "biweekly":
        iso_year, iso_week, _ = dt.isocalendar()
        return f"{iso_year}-BW{(iso_week - 1) // 2 + 1:02d}"
    if cadence == "monthly":
        return dt.strftime("%Y-%m")
    iso_year, iso_week, _ = dt.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def _derive_objective_health(obj: dict[str, Any]) -> str:
    status = obj.get("status", "active")
    if status in ("paused", "archived"):
        return status
    if int(obj.get("consecutive_failures", 0) or 0) > 0:
        return "failed"
    next_run = obj.get("next_run_at")
    if next_run and obj.get("cadence") != "manual":
        if str(next_run) < (_utcnow() - timedelta(hours=12)).isoformat():
            return "stale"
    return "healthy"


class KnowledgeService(Protocol):
    def ingest_run_knowledge(
        self,
        user_id: str,
        run_id: str,
        papers: list[dict[str, Any]],
        disagreements: list[str] | None = None,
        objective_id: str | None = None,
    ) -> dict[str, Any]: ...
    def list_findings(
        self,
        user_id: str,
        status: str | None = None,
        objective_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]: ...
    def search_findings(self, user_id: str, query: str, limit: int = 20) -> list[dict[str, Any]]: ...
    def get_finding_versions(self, finding_id: str, user_id: str) -> list[dict[str, Any]]: ...
    def revoke_finding(self, finding_id: str, user_id: str) -> dict[str, Any] | None: ...
    def create_objective(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]: ...
    def list_objectives(self, user_id: str, status: str | None = None) -> list[dict[str, Any]]: ...
    def get_objective(self, objective_id: str, user_id: str | None = None) -> dict[str, Any] | None: ...
    def update_objective(self, objective_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None: ...
    def set_objective_status(self, objective_id: str, user_id: str, status: str) -> dict[str, Any] | None: ...
    def list_objective_papers(self, objective_id: str, user_id: str) -> list[dict[str, Any]]: ...
    def list_due_objectives(self, now_iso: str | None = None) -> list[dict[str, Any]]: ...
    def advance_objective_schedule(self, objective_id: str, cadence: str, run_id: str | None = None) -> None: ...
    def set_objective_last_run(self, objective_id: str, run_id: str) -> None: ...
    def record_objective_run_outcome(
        self,
        objective_id: str,
        run_id: str,
        succeeded: bool,
        error_message: str | None = None,
    ) -> None: ...
    def list_updates(
        self,
        user_id: str,
        objective_id: str | None = None,
        unread_only: bool = False,
        limit: int = 50,
    ) -> list[dict[str, Any]]: ...
    def mark_update_read(self, update_id: str, user_id: str) -> dict[str, Any] | None: ...
    def mark_all_updates_read(self, user_id: str) -> int: ...
    def acquire_scheduler_lease(self, lease_name: str, holder_id: str, lease_seconds: int = 60) -> bool: ...


class InMemoryKnowledgeService:
    """Thread-friendly in-memory knowledge/objectives/updates store for unit tests & dev."""

    def __init__(self, dispatcher: NotificationDispatcher | None = None) -> None:
        self.papers: dict[str, dict[str, Any]] = {}
        self.paper_sources: dict[str, dict[str, Any]] = {}
        self.findings: dict[str, dict[str, Any]] = {}
        self.finding_versions: dict[str, list[dict[str, Any]]] = {}
        self.objectives: dict[str, dict[str, Any]] = {}
        self.objective_versions: dict[str, list[dict[str, Any]]] = {}
        self.objective_papers: dict[tuple[str, str], dict[str, Any]] = {}
        self.updates: dict[str, dict[str, Any]] = {}
        self.leases: dict[str, tuple[str, str]] = {}
        self.dispatcher = dispatcher or NotificationDispatcher(channels=[InAppNotificationChannel()])

    def _enrich_objective(self, obj: dict[str, Any]) -> dict[str, Any]:
        return {**obj, "health": _derive_objective_health(obj)}

    def ingest_run_knowledge(
        self,
        user_id: str,
        run_id: str,
        papers: list[dict[str, Any]],
        disagreements: list[str] | None = None,
        objective_id: str | None = None,
    ) -> dict[str, Any]:
        now = _iso()
        user_papers = [p for p in self.papers.values() if p["user_id"] == user_id]
        previous_obj_keys: set[str] = set()
        if objective_id:
            for (oid, pid), link in self.objective_papers.items():
                if oid == objective_id and pid in self.papers:
                    previous_obj_keys.add(self.papers[pid]["canonical_key"])

        resolved_papers: list[dict[str, Any]] = []
        revised_findings: list[dict[str, Any]] = []
        new_claims: list[dict[str, Any]] = []

        for raw in papers:
            ident = resolve_paper_identity(raw, existing_papers=user_papers)
            existing = None
            if ident.get("matched_paper_id"):
                existing = self.papers.get(ident["matched_paper_id"])
            if not existing:
                existing = next(
                    (p for p in user_papers if p["canonical_key"] == ident["canonical_key"]),
                    None,
                )

            if existing:
                existing["last_seen_at"] = now
                if ident.get("doi") and not existing.get("doi"):
                    existing["doi"] = ident["doi"]
                if ident.get("arxiv_id") and not existing.get("arxiv_id"):
                    existing["arxiv_id"] = ident["arxiv_id"]
                if (raw.get("citation_count") or 0) > (existing.get("citation_count") or 0):
                    existing["citation_count"] = int(raw["citation_count"])
                paper_row = existing
            else:
                pid = str(uuid4())
                paper_row = {
                    "id": pid,
                    "user_id": user_id,
                    "canonical_key": ident["canonical_key"],
                    "doi": ident.get("doi"),
                    "arxiv_id": ident.get("arxiv_id"),
                    "normalized_title": ident["normalized_title"],
                    "title": raw.get("title", "Untitled"),
                    "authors": list(raw.get("authors") or []),
                    "year": raw.get("year"),
                    "venue": raw.get("venue"),
                    "url": raw.get("url"),
                    "pdf_url": raw.get("pdf_url"),
                    "citation_count": int(raw.get("citation_count") or 0),
                    "resolution_status": ident["resolution_status"],
                    "metadata": {},
                    "first_seen_at": now,
                    "last_seen_at": now,
                }
                self.papers[pid] = paper_row
                user_papers.append(paper_row)

            # Provider source link
            src_key = f"{user_id}:{raw.get('source', 'unknown')}:{raw.get('paper_id', paper_row['id'])}"
            if src_key not in self.paper_sources:
                self.paper_sources[src_key] = {
                    "id": str(uuid4()),
                    "user_id": user_id,
                    "paper_id": paper_row["id"],
                    "provider": raw.get("source", "unknown"),
                    "provider_paper_id": str(raw.get("paper_id") or paper_row["id"]),
                    "url": raw.get("url"),
                    "pdf_url": raw.get("pdf_url"),
                    "created_at": now,
                }

            resolved_papers.append({**paper_row, "relevance_score": raw.get("relevance_score")})

            # Extract & version findings
            for cand in extract_findings_from_paper(
                raw,
                canonical_paper_key=paper_row["canonical_key"],
                run_id=run_id,
                paper_id=paper_row["id"],
                objective_id=objective_id,
            ):
                ex_f = next(
                    (
                        f for f in self.findings.values()
                        if f["user_id"] == user_id and f["finding_key"] == cand["finding_key"]
                    ),
                    None,
                )
                if ex_f is None:
                    fid = str(uuid4())
                    f_row = {
                        "id": fid,
                        "user_id": user_id,
                        "objective_id": objective_id,
                        "paper_id": paper_row["id"],
                        "run_id": run_id,
                        "finding_key": cand["finding_key"],
                        "statement": cand["statement"],
                        "status": cand["status"],
                        "confidence": cand["confidence"],
                        "verification_status": cand["verification_status"],
                        "scope": cand["scope"],
                        "current_version": 1,
                        "evidence": cand["evidence"],
                        "provenance": cand["provenance"],
                        "first_observed_at": now,
                        "last_observed_at": now,
                        "updated_at": now,
                    }
                    self.findings[fid] = f_row
                    self.finding_versions[fid] = [
                        {
                            "id": str(uuid4()),
                            "finding_id": fid,
                            "user_id": user_id,
                            "version": 1,
                            "run_id": run_id,
                            "statement": f_row["statement"],
                            "status": f_row["status"],
                            "confidence": f_row["confidence"],
                            "verification_status": f_row["verification_status"],
                            "change_reason": "initial_observation",
                            "evidence": f_row["evidence"],
                            "created_at": now,
                        }
                    ]
                    new_claims.append(
                        {"finding_id": fid, "statement": f_row["statement"], "status": f_row["status"]}
                    )
                else:
                    new_status, reason = classify_finding_change(ex_f, cand)
                    ex_f["last_observed_at"] = now
                    if new_status is not None:
                        next_ver = int(ex_f["current_version"]) + 1
                        ex_f["current_version"] = next_ver
                        ex_f["status"] = new_status
                        ex_f["confidence"] = cand["confidence"]
                        ex_f["verification_status"] = cand["verification_status"]
                        ex_f["scope"] = cand["scope"]
                        ex_f["evidence"] = cand["evidence"] or ex_f["evidence"]
                        ex_f["run_id"] = run_id
                        ex_f["updated_at"] = now
                        self.finding_versions.setdefault(ex_f["id"], []).append(
                            {
                                "id": str(uuid4()),
                                "finding_id": ex_f["id"],
                                "user_id": user_id,
                                "version": next_ver,
                                "run_id": run_id,
                                "statement": ex_f["statement"],
                                "status": new_status,
                                "confidence": ex_f["confidence"],
                                "verification_status": ex_f["verification_status"],
                                "change_reason": reason,
                                "evidence": ex_f["evidence"],
                                "created_at": now,
                            }
                        )
                        revised_findings.append(
                            {
                                "finding_id": ex_f["id"],
                                "statement": ex_f["statement"],
                                "status": new_status,
                                "reason": reason,
                                "version": next_ver,
                            }
                        )

        update_row = None
        if objective_id and objective_id in self.objectives:
            obj = self.objectives[objective_id]
            update_data = detect_objective_changes(
                objective_id=objective_id,
                run_id=run_id,
                previous_paper_keys=previous_obj_keys,
                current_papers=resolved_papers,
                revised_findings=revised_findings,
                new_claims=new_claims,
                disagreements=disagreements,
                notification_policy=obj.get("notification_policy"),
            )
            # Update objective_papers tracking
            for rp in resolved_papers:
                key = (objective_id, rp["id"])
                if key in self.objective_papers:
                    self.objective_papers[key]["last_seen_run_id"] = run_id
                    self.objective_papers[key]["last_seen_at"] = now
                    self.objective_papers[key]["status"] = "seen"
                else:
                    self.objective_papers[key] = {
                        "id": str(uuid4()),
                        "objective_id": objective_id,
                        "user_id": user_id,
                        "paper_id": rp["id"],
                        "first_seen_run_id": run_id,
                        "last_seen_run_id": run_id,
                        "status": "new",
                        "first_seen_at": now,
                        "last_seen_at": now,
                    }

            # Store update idempotently
            existing_upd = next(
                (
                    u for u in self.updates.values()
                    if u["user_id"] == user_id and u["idempotency_key"] == update_data["idempotency_key"]
                ),
                None,
            )
            if existing_upd:
                update_row = existing_upd
            else:
                uid = str(uuid4())
                update_row = {
                    "id": uid,
                    "user_id": user_id,
                    **update_data,
                    "notification_channels": [],
                    "notification_sent_at": None,
                    "read_at": None,
                    "created_at": now,
                }
                sent = self.dispatcher.dispatch(user_id, update_row)
                if sent:
                    update_row["notification_channels"] = sent
                    update_row["notification_sent_at"] = now
                self.updates[uid] = update_row

        return {
            "paper_count": len(resolved_papers),
            "new_findings": len(new_claims),
            "revised_findings": len(revised_findings),
            "update": update_row,
        }

    def list_findings(
        self,
        user_id: str,
        status: str | None = None,
        objective_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        rows = [dict(f) for f in self.findings.values() if f["user_id"] == user_id]
        if status:
            rows = [f for f in rows if f.get("status") == status]
        else:
            rows = [f for f in rows if f.get("status") != "revoked"]
        if objective_id:
            rows = [f for f in rows if f.get("objective_id") == objective_id]
        rows.sort(key=lambda r: r.get("last_observed_at", ""), reverse=True)
        return rows[:limit]

    def search_findings(self, user_id: str, query: str, limit: int = 20) -> list[dict[str, Any]]:
        candidates = self.list_findings(user_id=user_id, limit=200)
        return keyword_rank_findings(candidates, query=query, limit=limit)

    def get_finding_versions(self, finding_id: str, user_id: str) -> list[dict[str, Any]]:
        f = self.findings.get(finding_id)
        if not f or f["user_id"] != user_id:
            return []
        return list(self.finding_versions.get(finding_id, []))

    def revoke_finding(self, finding_id: str, user_id: str) -> dict[str, Any] | None:
        f = self.findings.get(finding_id)
        if not f or f["user_id"] != user_id:
            return None
        f["status"] = "revoked"
        f["updated_at"] = _iso()
        return dict(f)

    def create_objective(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        user_count = sum(
            1 for o in self.objectives.values()
            if o["user_id"] == user_id and o["status"] != "archived"
        )
        if user_count >= backend_config.max_objectives_per_user:
            raise ValueError(f"Maximum active objectives limit ({backend_config.max_objectives_per_user}) reached.")
        now = _iso()
        oid = str(uuid4())
        cadence = str(data.get("cadence") or "weekly")
        obj = {
            "id": oid,
            "user_id": user_id,
            "title": str(data["title"]).strip(),
            "question": str(data["question"]).strip(),
            "scope": dict(data.get("scope") or {}),
            "cadence": cadence,
            "notification_policy": dict(
                data.get("notification_policy")
                or {"on_new_paper": True, "on_contradiction": True, "min_relevance": 0.5}
            ),
            "status": "active",
            "version": 1,
            "consecutive_failures": 0,
            "max_papers": int(data.get("max_papers") or backend_config.default_max_papers),
            "model": data.get("model"),
            "next_run_at": data.get("next_run_at") or compute_next_run_at(cadence),
            "last_run_id": None,
            "last_successful_run_at": None,
            "last_error": None,
            "created_at": now,
            "updated_at": now,
        }
        self.objectives[oid] = obj
        self.objective_versions[oid] = [
            {
                "id": str(uuid4()),
                "objective_id": oid,
                "user_id": user_id,
                "version": 1,
                "snapshot": dict(obj),
                "created_at": now,
            }
        ]
        return self._enrich_objective(obj)

    def list_objectives(self, user_id: str, status: str | None = None) -> list[dict[str, Any]]:
        rows = [o for o in self.objectives.values() if o["user_id"] == user_id]
        if status:
            rows = [o for o in rows if o["status"] == status]
        rows.sort(key=lambda o: o["updated_at"], reverse=True)
        return [self._enrich_objective(o) for o in rows]

    def get_objective(self, objective_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        obj = self.objectives.get(objective_id)
        if not obj:
            return None
        if user_id is not None and obj["user_id"] != user_id:
            return None
        return self._enrich_objective(obj)

    def update_objective(self, objective_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        obj = self.objectives.get(objective_id)
        if not obj or obj["user_id"] != user_id:
            return None
        now = _iso()
        for key in ("title", "question", "scope", "cadence", "notification_policy", "max_papers", "model"):
            if key in updates and updates[key] is not None:
                obj[key] = updates[key]
        if "cadence" in updates and updates["cadence"] is not None:
            obj["next_run_at"] = compute_next_run_at(obj["cadence"])
        obj["version"] = int(obj["version"]) + 1
        obj["updated_at"] = now
        self.objective_versions.setdefault(objective_id, []).append(
            {
                "id": str(uuid4()),
                "objective_id": objective_id,
                "user_id": user_id,
                "version": obj["version"],
                "snapshot": dict(obj),
                "created_at": now,
            }
        )
        return self._enrich_objective(obj)

    def set_objective_status(self, objective_id: str, user_id: str, status: str) -> dict[str, Any] | None:
        obj = self.objectives.get(objective_id)
        if not obj or obj["user_id"] != user_id:
            return None
        obj["status"] = status
        if status == "active":
            obj["consecutive_failures"] = 0
            obj["next_run_at"] = compute_next_run_at(obj["cadence"])
        elif status in ("paused", "archived"):
            obj["next_run_at"] = None
        obj["updated_at"] = _iso()
        return self._enrich_objective(obj)

    def list_objective_papers(self, objective_id: str, user_id: str) -> list[dict[str, Any]]:
        if not self.get_objective(objective_id, user_id):
            return []
        result: list[dict[str, Any]] = []
        for (oid, pid), link in self.objective_papers.items():
            if oid == objective_id and pid in self.papers and self.papers[pid]["user_id"] == user_id:
                result.append({**self.papers[pid], "objective_status": link["status"], "first_seen_run_id": link["first_seen_run_id"], "last_seen_run_id": link["last_seen_run_id"]})
        result.sort(key=lambda p: p.get("last_seen_at", ""), reverse=True)
        return result

    def list_due_objectives(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        cutoff = now_iso or _iso()
        return [
            dict(o)
            for o in self.objectives.values()
            if o["status"] == "active" and o.get("next_run_at") and str(o["next_run_at"]) <= cutoff
        ]

    def advance_objective_schedule(self, objective_id: str, cadence: str, run_id: str | None = None) -> None:
        obj = self.objectives.get(objective_id)
        if not obj:
            return
        obj["next_run_at"] = compute_next_run_at(cadence)
        if run_id:
            obj["last_run_id"] = run_id
        obj["updated_at"] = _iso()

    def set_objective_last_run(self, objective_id: str, run_id: str) -> None:
        obj = self.objectives.get(objective_id)
        if not obj:
            return
        obj["last_run_id"] = run_id
        obj["updated_at"] = _iso()

    def record_objective_run_outcome(
        self,
        objective_id: str,
        run_id: str,
        succeeded: bool,
        error_message: str | None = None,
    ) -> None:
        obj = self.objectives.get(objective_id)
        if not obj:
            return
        now = _iso()
        obj["last_run_id"] = run_id
        if succeeded:
            obj["consecutive_failures"] = 0
            obj["last_successful_run_at"] = now
            obj["last_error"] = None
        else:
            fails = int(obj.get("consecutive_failures", 0)) + 1
            obj["consecutive_failures"] = fails
            obj["last_error"] = (error_message or "Run failed")[:400]
            if fails >= backend_config.objective_max_consecutive_failures:
                obj["status"] = "paused"
                obj["next_run_at"] = None
        obj["updated_at"] = now

    def list_updates(
        self,
        user_id: str,
        objective_id: str | None = None,
        unread_only: bool = False,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        rows = [dict(u) for u in self.updates.values() if u["user_id"] == user_id]
        if objective_id:
            rows = [u for u in rows if u["objective_id"] == objective_id]
        if unread_only:
            rows = [u for u in rows if u.get("read_at") is None and u.get("should_notify")]
        rows.sort(key=lambda u: u.get("created_at", ""), reverse=True)
        return rows[:limit]

    def mark_update_read(self, update_id: str, user_id: str) -> dict[str, Any] | None:
        u = self.updates.get(update_id)
        if not u or u["user_id"] != user_id:
            return None
        u["read_at"] = u.get("read_at") or _iso()
        return dict(u)

    def mark_all_updates_read(self, user_id: str) -> int:
        now = _iso()
        count = 0
        for u in self.updates.values():
            if u["user_id"] == user_id and u.get("read_at") is None:
                u["read_at"] = now
                count += 1
        return count

    def acquire_scheduler_lease(self, lease_name: str, holder_id: str, lease_seconds: int = 60) -> bool:
        now = _utcnow()
        exp = (now + timedelta(seconds=max(10, lease_seconds))).isoformat()
        current = self.leases.get(lease_name)
        if current is None or current[1] < now.isoformat() or current[0] == holder_id:
            self.leases[lease_name] = (holder_id, exp)
            return True
        return False


class SupabaseKnowledgeService:
    """Production Sprint 2 persistence service backed by Supabase Postgres + pgvector."""

    def __init__(self, dispatcher: NotificationDispatcher | None = None) -> None:
        from supabase import create_client

        self.client = create_client(
            backend_config.supabase_url,
            backend_config.supabase_service_role_key,
        )
        self.dispatcher = dispatcher or NotificationDispatcher()

    def _enrich_objective(self, obj: dict[str, Any]) -> dict[str, Any]:
        return {**obj, "health": _derive_objective_health(obj)}

    def ingest_run_knowledge(
        self,
        user_id: str,
        run_id: str,
        papers: list[dict[str, Any]],
        disagreements: list[str] | None = None,
        objective_id: str | None = None,
    ) -> dict[str, Any]:
        now = _iso()
        ex_papers_resp = self.client.table("papers").select("*").eq("user_id", user_id).execute()
        user_papers = ex_papers_resp.data or []

        previous_obj_keys: set[str] = set()
        if objective_id:
            op_resp = (
                self.client.table("objective_papers")
                .select("paper_id")
                .eq("objective_id", objective_id)
                .eq("user_id", user_id)
                .execute()
            )
            seen_ids = {r["paper_id"] for r in (op_resp.data or [])}
            previous_obj_keys = {p["canonical_key"] for p in user_papers if p["id"] in seen_ids}

        resolved_papers: list[dict[str, Any]] = []
        revised_findings: list[dict[str, Any]] = []
        new_claims: list[dict[str, Any]] = []

        for raw in papers:
            ident = resolve_paper_identity(raw, existing_papers=user_papers)
            existing = next(
                (
                    p for p in user_papers
                    if (ident.get("matched_paper_id") and p["id"] == ident["matched_paper_id"])
                    or p["canonical_key"] == ident["canonical_key"]
                ),
                None,
            )
            if existing:
                upd_payload = {"last_seen_at": now}
                if ident.get("doi") and not existing.get("doi"):
                    upd_payload["doi"] = ident["doi"]
                if ident.get("arxiv_id") and not existing.get("arxiv_id"):
                    upd_payload["arxiv_id"] = ident["arxiv_id"]
                paper_row = (
                    self.client.table("papers")
                    .update(upd_payload)
                    .eq("id", existing["id"])
                    .execute()
                    .data[0]
                )
            else:
                paper_row = (
                    self.client.table("papers")
                    .insert(
                        {
                            "user_id": user_id,
                            "canonical_key": ident["canonical_key"],
                            "doi": ident.get("doi"),
                            "arxiv_id": ident.get("arxiv_id"),
                            "normalized_title": ident["normalized_title"],
                            "title": raw.get("title", "Untitled"),
                            "authors": list(raw.get("authors") or []),
                            "year": raw.get("year"),
                            "venue": raw.get("venue"),
                            "url": raw.get("url"),
                            "pdf_url": raw.get("pdf_url"),
                            "citation_count": int(raw.get("citation_count") or 0),
                            "resolution_status": ident["resolution_status"],
                            "last_seen_at": now,
                        }
                    )
                    .execute()
                    .data[0]
                )
                user_papers.append(paper_row)

            self.client.table("paper_sources").upsert(
                {
                    "user_id": user_id,
                    "paper_id": paper_row["id"],
                    "provider": str(raw.get("source") or "unknown"),
                    "provider_paper_id": str(raw.get("paper_id") or paper_row["id"]),
                    "url": raw.get("url"),
                    "pdf_url": raw.get("pdf_url"),
                },
                on_conflict="user_id,provider,provider_paper_id",
            ).execute()

            resolved_papers.append({**paper_row, "relevance_score": raw.get("relevance_score")})

            for cand in extract_findings_from_paper(
                raw,
                canonical_paper_key=paper_row["canonical_key"],
                run_id=run_id,
                paper_id=paper_row["id"],
                objective_id=objective_id,
            ):
                ex_f_resp = (
                    self.client.table("findings")
                    .select("*")
                    .eq("user_id", user_id)
                    .eq("finding_key", cand["finding_key"])
                    .limit(1)
                    .execute()
                )
                if not ex_f_resp.data:
                    f_row = (
                        self.client.table("findings")
                        .insert(
                            {
                                "user_id": user_id,
                                "objective_id": objective_id,
                                "paper_id": paper_row["id"],
                                "run_id": run_id,
                                "finding_key": cand["finding_key"],
                                "statement": cand["statement"],
                                "status": cand["status"],
                                "confidence": cand["confidence"],
                                "verification_status": cand["verification_status"],
                                "scope": cand["scope"],
                                "current_version": 1,
                                "evidence": cand["evidence"],
                                "provenance": cand["provenance"],
                                "last_observed_at": now,
                            }
                        )
                        .execute()
                        .data[0]
                    )
                    self.client.table("finding_versions").insert(
                        {
                            "finding_id": f_row["id"],
                            "user_id": user_id,
                            "version": 1,
                            "run_id": run_id,
                            "statement": f_row["statement"],
                            "status": f_row["status"],
                            "confidence": f_row["confidence"],
                            "verification_status": f_row["verification_status"],
                            "change_reason": "initial_observation",
                            "evidence": f_row["evidence"],
                        }
                    ).execute()
                    index_finding_embedding(user_id, f_row["id"], f_row["statement"])
                    new_claims.append(
                        {"finding_id": f_row["id"], "statement": f_row["statement"], "status": f_row["status"]}
                    )
                else:
                    ex_f = ex_f_resp.data[0]
                    new_status, reason = classify_finding_change(ex_f, cand)
                    if new_status is not None:
                        next_ver = int(ex_f["current_version"]) + 1
                        self.client.table("findings").update(
                            {
                                "current_version": next_ver,
                                "status": new_status,
                                "confidence": cand["confidence"],
                                "verification_status": cand["verification_status"],
                                "scope": cand["scope"],
                                "evidence": cand["evidence"] or ex_f["evidence"],
                                "run_id": run_id,
                                "last_observed_at": now,
                            }
                        ).eq("id", ex_f["id"]).execute()
                        self.client.table("finding_versions").insert(
                            {
                                "finding_id": ex_f["id"],
                                "user_id": user_id,
                                "version": next_ver,
                                "run_id": run_id,
                                "statement": ex_f["statement"],
                                "status": new_status,
                                "confidence": cand["confidence"],
                                "verification_status": cand["verification_status"],
                                "change_reason": reason,
                                "evidence": cand["evidence"] or ex_f["evidence"],
                            }
                        ).execute()
                        revised_findings.append(
                            {
                                "finding_id": ex_f["id"],
                                "statement": ex_f["statement"],
                                "status": new_status,
                                "reason": reason,
                                "version": next_ver,
                            }
                        )
                    else:
                        self.client.table("findings").update({"last_observed_at": now}).eq("id", ex_f["id"]).execute()

        update_row = None
        if objective_id:
            obj = self.get_objective(objective_id, user_id=user_id)
            if obj:
                update_data = detect_objective_changes(
                    objective_id=objective_id,
                    run_id=run_id,
                    previous_paper_keys=previous_obj_keys,
                    current_papers=resolved_papers,
                    revised_findings=revised_findings,
                    new_claims=new_claims,
                    disagreements=disagreements,
                    notification_policy=obj.get("notification_policy"),
                )
                for rp in resolved_papers:
                    is_prev = rp["canonical_key"] in previous_obj_keys
                    self.client.table("objective_papers").upsert(
                        {
                            "objective_id": objective_id,
                            "user_id": user_id,
                            "paper_id": rp["id"],
                            "first_seen_run_id": run_id if not is_prev else None,
                            "last_seen_run_id": run_id,
                            "status": "seen" if is_prev else "new",
                            "last_seen_at": now,
                        },
                        on_conflict="objective_id,paper_id",
                    ).execute()
                ex_upd = (
                    self.client.table("research_updates")
                    .select("*")
                    .eq("user_id", user_id)
                    .eq("idempotency_key", update_data["idempotency_key"])
                    .limit(1)
                    .execute()
                )
                if ex_upd.data:
                    update_row = ex_upd.data[0]
                else:
                    update_row = (
                        self.client.table("research_updates")
                        .insert({"user_id": user_id, **update_data})
                        .execute()
                        .data[0]
                    )
                    sent = self.dispatcher.dispatch(user_id, update_row)
                    if sent:
                        self.client.table("research_updates").update(
                            {"notification_channels": sent, "notification_sent_at": now}
                        ).eq("id", update_row["id"]).execute()
                        update_row["notification_channels"] = sent
                        update_row["notification_sent_at"] = now

        return {
            "paper_count": len(resolved_papers),
            "new_findings": len(new_claims),
            "revised_findings": len(revised_findings),
            "update": update_row,
        }

    def list_findings(
        self,
        user_id: str,
        status: str | None = None,
        objective_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        q = self.client.table("findings").select("*").eq("user_id", user_id)
        if status:
            q = q.eq("status", status)
        else:
            q = q.neq("status", "revoked")
        if objective_id:
            q = q.eq("objective_id", objective_id)
        return q.order("last_observed_at", desc=True).limit(limit).execute().data or []

    def search_findings(self, user_id: str, query: str, limit: int = 20) -> list[dict[str, Any]]:
        hits = semantic_search_finding_ids(user_id=user_id, query=query, top_k=limit)
        if hits:
            hit_ids = [h["finding_id"] for h in hits]
            sim_map = {h["finding_id"]: h["similarity"] for h in hits}
            rows = (
                self.client.table("findings")
                .select("*")
                .eq("user_id", user_id)
                .neq("status", "revoked")
                .in_("id", hit_ids)
                .execute()
                .data
                or []
            )
            enriched = [{**r, "similarity": sim_map.get(r["id"], 0.0)} for r in rows]
            enriched.sort(key=lambda r: r.get("similarity", 0.0), reverse=True)
            return enriched[:limit]
        return keyword_rank_findings(self.list_findings(user_id=user_id, limit=200), query=query, limit=limit)

    def get_finding_versions(self, finding_id: str, user_id: str) -> list[dict[str, Any]]:
        return (
            self.client.table("finding_versions")
            .select("*")
            .eq("finding_id", finding_id)
            .eq("user_id", user_id)
            .order("version", desc=False)
            .execute()
            .data
            or []
        )

    def revoke_finding(self, finding_id: str, user_id: str) -> dict[str, Any] | None:
        resp = (
            self.client.table("findings")
            .update({"status": "revoked"})
            .eq("id", finding_id)
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def create_objective(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        cadence = str(data.get("cadence") or "weekly")
        existing = self.list_objectives(user_id=user_id)
        active_count = sum(1 for o in existing if o["status"] != "archived")
        if active_count >= backend_config.max_objectives_per_user:
            raise ValueError(f"Maximum active objectives limit ({backend_config.max_objectives_per_user}) reached.")
        payload = {
            "user_id": user_id,
            "title": str(data["title"]).strip(),
            "question": str(data["question"]).strip(),
            "scope": dict(data.get("scope") or {}),
            "cadence": cadence,
            "notification_policy": dict(
                data.get("notification_policy")
                or {"on_new_paper": True, "on_contradiction": True, "min_relevance": 0.5}
            ),
            "status": "active",
            "version": 1,
            "max_papers": int(data.get("max_papers") or backend_config.default_max_papers),
            "model": data.get("model"),
            "next_run_at": data.get("next_run_at") or compute_next_run_at(cadence),
        }
        row = self.client.table("research_objectives").insert(payload).execute().data[0]
        self.client.table("research_objective_versions").insert(
            {"objective_id": row["id"], "user_id": user_id, "version": 1, "snapshot": row}
        ).execute()
        return self._enrich_objective(row)

    def list_objectives(self, user_id: str, status: str | None = None) -> list[dict[str, Any]]:
        q = self.client.table("research_objectives").select("*").eq("user_id", user_id)
        if status:
            q = q.eq("status", status)
        rows = q.order("updated_at", desc=True).execute().data or []
        return [self._enrich_objective(o) for o in rows]

    def get_objective(self, objective_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        q = self.client.table("research_objectives").select("*").eq("id", objective_id)
        if user_id is not None:
            q = q.eq("user_id", user_id)
        resp = q.limit(1).execute()
        return self._enrich_objective(resp.data[0]) if resp.data else None

    def update_objective(self, objective_id: str, user_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        obj = self.get_objective(objective_id, user_id=user_id)
        if not obj:
            return None
        payload = {
            k: v for k, v in updates.items()
            if k in ("title", "question", "scope", "cadence", "notification_policy", "max_papers", "model") and v is not None
        }
        if "cadence" in payload:
            payload["next_run_at"] = compute_next_run_at(payload["cadence"])
        next_ver = int(obj["version"]) + 1
        payload["version"] = next_ver
        row = (
            self.client.table("research_objectives")
            .update(payload)
            .eq("id", objective_id)
            .eq("user_id", user_id)
            .execute()
            .data[0]
        )
        self.client.table("research_objective_versions").insert(
            {"objective_id": objective_id, "user_id": user_id, "version": next_ver, "snapshot": row}
        ).execute()
        return self._enrich_objective(row)

    def set_objective_status(self, objective_id: str, user_id: str, status: str) -> dict[str, Any] | None:
        obj = self.get_objective(objective_id, user_id=user_id)
        if not obj:
            return None
        payload: dict[str, Any] = {"status": status}
        if status == "active":
            payload["consecutive_failures"] = 0
            payload["next_run_at"] = compute_next_run_at(obj["cadence"])
        else:
            payload["next_run_at"] = None
        row = (
            self.client.table("research_objectives")
            .update(payload)
            .eq("id", objective_id)
            .eq("user_id", user_id)
            .execute()
            .data[0]
        )
        return self._enrich_objective(row)

    def list_objective_papers(self, objective_id: str, user_id: str) -> list[dict[str, Any]]:
        links = (
            self.client.table("objective_papers")
            .select("*")
            .eq("objective_id", objective_id)
            .eq("user_id", user_id)
            .execute()
            .data
            or []
        )
        if not links:
            return []
        pids = [l["paper_id"] for l in links]
        papers = (
            self.client.table("papers")
            .select("*")
            .eq("user_id", user_id)
            .in_("id", pids)
            .execute()
            .data
            or []
        )
        link_map = {l["paper_id"]: l for l in links}
        return [
            {
                **p,
                "objective_status": link_map[p["id"]]["status"],
                "first_seen_run_id": link_map[p["id"]]["first_seen_run_id"],
                "last_seen_run_id": link_map[p["id"]]["last_seen_run_id"],
            }
            for p in papers
        ]

    def list_due_objectives(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        cutoff = now_iso or _iso()
        return (
            self.client.table("research_objectives")
            .select("*")
            .eq("status", "active")
            .not_.is_("next_run_at", "null")
            .lte("next_run_at", cutoff)
            .execute()
            .data
            or []
        )

    def advance_objective_schedule(self, objective_id: str, cadence: str, run_id: str | None = None) -> None:
        payload: dict[str, Any] = {"next_run_at": compute_next_run_at(cadence)}
        if run_id:
            payload["last_run_id"] = run_id
        self.client.table("research_objectives").update(payload).eq("id", objective_id).execute()

    def set_objective_last_run(self, objective_id: str, run_id: str) -> None:
        self.client.table("research_objectives").update({"last_run_id": run_id}).eq("id", objective_id).execute()

    def record_objective_run_outcome(
        self,
        objective_id: str,
        run_id: str,
        succeeded: bool,
        error_message: str | None = None,
    ) -> None:
        obj = self.get_objective(objective_id)
        if not obj:
            return
        payload: dict[str, Any] = {"last_run_id": run_id}
        if succeeded:
            payload["consecutive_failures"] = 0
            payload["last_successful_run_at"] = _iso()
            payload["last_error"] = None
        else:
            fails = int(obj.get("consecutive_failures", 0)) + 1
            payload["consecutive_failures"] = fails
            payload["last_error"] = (error_message or "Run failed")[:400]
            if fails >= backend_config.objective_max_consecutive_failures:
                payload["status"] = "paused"
                payload["next_run_at"] = None
        self.client.table("research_objectives").update(payload).eq("id", objective_id).execute()

    def list_updates(
        self,
        user_id: str,
        objective_id: str | None = None,
        unread_only: bool = False,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        q = self.client.table("research_updates").select("*").eq("user_id", user_id)
        if objective_id:
            q = q.eq("objective_id", objective_id)
        if unread_only:
            q = q.is_("read_at", "null").eq("should_notify", True)
        return q.order("created_at", desc=True).limit(limit).execute().data or []

    def mark_update_read(self, update_id: str, user_id: str) -> dict[str, Any] | None:
        resp = (
            self.client.table("research_updates")
            .update({"read_at": _iso()})
            .eq("id", update_id)
            .eq("user_id", user_id)
            .execute()
        )
        return resp.data[0] if resp.data else None

    def mark_all_updates_read(self, user_id: str) -> int:
        resp = (
            self.client.table("research_updates")
            .update({"read_at": _iso()})
            .eq("user_id", user_id)
            .is_("read_at", "null")
            .execute()
        )
        return len(resp.data or [])

    def acquire_scheduler_lease(self, lease_name: str, holder_id: str, lease_seconds: int = 60) -> bool:
        resp = self.client.rpc(
            "acquire_scheduler_lease",
            {
                "p_lease_name": lease_name,
                "p_holder_id": holder_id,
                "p_lease_seconds": lease_seconds,
            },
        ).execute()
        return bool(resp.data)


def create_default_knowledge_service() -> KnowledgeService:
    if backend_config.supabase_configured:
        return SupabaseKnowledgeService()
    return InMemoryKnowledgeService()

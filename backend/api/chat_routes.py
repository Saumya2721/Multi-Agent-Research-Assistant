"""Multi-chat thread endpoints, undo/edit turns, and thread memory status."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status

from backend.api.memory_routes import is_admin_caller

from backend.api.schemas import (
    ChatMessageResponse,
    ChatRequest,
    ChatThreadResponse,
    CreateThreadRequest,
    EditAndRegenerateResponse,
    EditMessageRequest,
    RenameThreadRequest,
    ThreadMemoryResponse,
    UndoTurnResponse,
)
from backend.core.auth import AuthenticatedUser, get_current_user
from backend.services.research import query_papers
from backend.services.store import ResearchStore
from llm.memory.token_budget import TokenBudgetManager, estimate_tokens


def _run_chat_turn(
    db: ResearchStore,
    run: dict[str, Any],
    thread: dict[str, Any],
    user: AuthenticatedUser,
    question: str,
    history_before_question: list[dict[str, Any]],
    long_term_memories: list[str] | None = None,
) -> dict[str, Any]:
    """Execute grounded RAG Q&A with rolling summary & token budgeting, updating summary if needed."""
    result = query_papers(
        topic=run["topic"],
        question=question,
        run_id=run["id"],
        collection_name=run["rag_collection"],
        model=(run.get("options") or {}).get("model"),
        chat_history=history_before_question,
        existing_summary=thread.get("summary") or "",
        long_term_memories=long_term_memories,
        thread_id=thread["id"],
        expertise_level=(run.get("options") or {}).get("expertise_level", "intermediate"),
    )
    mem_meta = result.get("memory_meta") or {}
    if mem_meta.get("summary_updated") and mem_meta.get("summary"):
        db.update_thread_summary(
            thread_id=thread["id"],
            user_id=user.id,
            summary=str(mem_meta["summary"]),
            through_message_id=mem_meta.get("summary_through_message_id"),
        )
    assistant_meta = {
        "total_tokens": mem_meta.get("total_tokens", 0),
        "budget_remaining": mem_meta.get("budget_remaining", 0),
        "max_total_tokens": mem_meta.get("max_total_tokens", 6000),
        "is_truncated": bool(mem_meta.get("is_truncated", False)),
        "has_summary": bool(mem_meta.get("has_summary", False)),
        "summary_updated": bool(mem_meta.get("summary_updated", False)),
        "memories_used": mem_meta.get("memories_used", 0),
    }
    return db.add_message(
        run_id=run["id"],
        user_id=user.id,
        role="assistant",
        content=result.get("answer", ""),
        sources=result.get("sources", []),
        thread_id=thread["id"],
        metadata=assistant_meta,
    )


def _auto_title_if_default(db: ResearchStore, run_id: str, thread: dict[str, Any], user_id: str, first_question: str) -> None:
    if thread.get("title") in ("New Chat",):
        short = first_question.strip().replace("\n", " ")[:48]
        if short:
            db.rename_thread(run_id, thread["id"], user_id, short)


def create_chat_router(
    get_store,
    memory_hook=None,
) -> APIRouter:
    """Create chat threads router.

    `memory_hook` is an optional seam for Module M3 long-term memory retrieval/extraction.
    """
    router = APIRouter(tags=["chat-threads"])

    def _require_run(db: ResearchStore, run_id: str, user_id: str) -> dict[str, Any]:
        run = db.get_run(run_id, user_id)
        if not run:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        return run

    def _require_indexed_run(db: ResearchStore, run_id: str, user_id: str) -> dict[str, Any]:
        run = _require_run(db, run_id, user_id)
        if run.get("rag_status") != "indexed" or not run.get("rag_collection"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Follow-up Q&A is unavailable because RAG indexing is not complete for this run.",
            )
        return run

    def _require_thread(
        db: ResearchStore,
        run_id: str,
        thread_id: str,
        user_id: str,
        include_deleted: bool = False,
    ) -> dict[str, Any]:
        thread = db.get_thread(run_id, thread_id, user_id, include_deleted=include_deleted)
        if not thread:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat thread not found.")
        return thread

    @router.get("/runs/{run_id}/threads", response_model=list[ChatThreadResponse])
    def list_threads(
        run_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        _require_run(db, run_id, user.id)
        threads = db.list_threads(run_id, user.id)
        if not threads:
            default_thread = db.get_or_create_default_thread(run_id, user.id)
            if default_thread:
                threads = db.list_threads(run_id, user.id)
        return threads

    @router.post(
        "/runs/{run_id}/threads",
        response_model=ChatThreadResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_thread(
        run_id: str,
        body: CreateThreadRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        _require_run(db, run_id, user.id)
        thread = db.create_thread(run_id, user.id, title=body.title)
        if not thread:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        return thread

    @router.patch("/runs/{run_id}/threads/{thread_id}", response_model=ChatThreadResponse)
    def rename_thread(
        run_id: str,
        thread_id: str,
        body: RenameThreadRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        _require_run(db, run_id, user.id)
        updated = db.rename_thread(run_id, thread_id, user.id, body.title)
        if not updated:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat thread not found.")
        count = len(db.list_thread_messages(run_id, thread_id, user.id))
        return {**updated, "message_count": count}

    @router.delete("/runs/{run_id}/threads/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_thread(
        run_id: str,
        thread_id: str,
        permanent: bool = Query(default=False),
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> Response:
        _require_run(db, run_id, user.id)
        deleted = db.delete_thread(run_id, thread_id, user.id, permanent=permanent)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat thread not found.")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post("/runs/{run_id}/threads/{thread_id}/restore", response_model=ChatThreadResponse)
    def restore_thread(
        run_id: str,
        thread_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        _require_run(db, run_id, user.id)
        restored = db.restore_thread(run_id, thread_id, user.id)
        if not restored:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat thread not found.")
        count = len(db.list_thread_messages(run_id, thread_id, user.id))
        return {**restored, "message_count": count}

    @router.get("/runs/{run_id}/threads/{thread_id}/messages", response_model=list[ChatMessageResponse])
    def list_thread_messages(
        run_id: str,
        thread_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        _require_run(db, run_id, user.id)
        _require_thread(db, run_id, thread_id, user.id)
        return db.list_thread_messages(run_id, thread_id, user.id)

    @router.post("/runs/{run_id}/threads/{thread_id}/chat", response_model=ChatMessageResponse)
    def chat_in_thread(
        request: Request,
        run_id: str,
        thread_id: str,
        body: ChatRequest,
        background_tasks: BackgroundTasks,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        run = _require_indexed_run(db, run_id, user.id)
        thread = _require_thread(db, run_id, thread_id, user.id)
        history = db.list_thread_messages(run_id, thread_id, user.id)
        use_memories = bool(memory_hook) and not is_admin_caller(request, user)
        long_term_memories = None
        if use_memories and hasattr(memory_hook, "get_active_memory_texts"):
            long_term_memories = memory_hook.get_active_memory_texts(user.id, run_id)

        user_msg = db.add_message(
            run_id=run_id,
            user_id=user.id,
            role="user",
            content=body.question,
            thread_id=thread_id,
        )
        if not history:
            _auto_title_if_default(db, run_id, thread, user.id, body.question)

        assistant_msg = _run_chat_turn(
            db=db,
            run=run,
            thread=thread,
            user=user,
            question=body.question,
            history_before_question=history,
            long_term_memories=long_term_memories,
        )
        if use_memories and hasattr(memory_hook, "schedule_extraction"):
            memory_hook.schedule_extraction(
                background_tasks=background_tasks,
                user_id=user.id,
                run_id=run_id,
                thread_id=thread_id,
                user_message=user_msg["content"],
                assistant_message=assistant_msg["content"],
                topic=run.get("topic", ""),
                model=(run.get("options") or {}).get("model"),
            )
        return assistant_msg

    @router.delete("/runs/{run_id}/threads/{thread_id}/last-turn", response_model=UndoTurnResponse)
    def undo_last_turn(
        run_id: str,
        thread_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        _require_run(db, run_id, user.id)
        _require_thread(db, run_id, thread_id, user.id)
        result = db.undo_last_turn(run_id, thread_id, user.id)
        if result is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat thread not found.")
        return result

    @router.patch(
        "/runs/{run_id}/threads/{thread_id}/messages/{message_id}",
        response_model=EditAndRegenerateResponse,
    )
    def edit_and_regenerate_message(
        request: Request,
        run_id: str,
        thread_id: str,
        message_id: str,
        body: EditMessageRequest,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        run = _require_indexed_run(db, run_id, user.id)
        _require_thread(db, run_id, thread_id, user.id)
        try:
            outcome = db.edit_message_and_truncate(run_id, thread_id, message_id, user.id, body.content)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if outcome is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")

        updated_thread = _require_thread(db, run_id, thread_id, user.id)
        history_now = db.list_thread_messages(run_id, thread_id, user.id)
        history_before = [m for m in history_now if m["id"] != message_id]
        long_term_memories = None
        if memory_hook and not is_admin_caller(request, user) and hasattr(memory_hook, "get_active_memory_texts"):
            long_term_memories = memory_hook.get_active_memory_texts(user.id, run_id)

        assistant_msg = _run_chat_turn(
            db=db,
            run=run,
            thread=updated_thread,
            user=user,
            question=body.content,
            history_before_question=history_before,
            long_term_memories=long_term_memories,
        )
        return {
            "edited_message": outcome["message"],
            "assistant_message": assistant_msg,
            "deleted_count": outcome["deleted_count"],
            "summary_cleared": outcome["summary_cleared"],
        }

    @router.get("/runs/{run_id}/threads/{thread_id}/memory", response_model=ThreadMemoryResponse)
    def get_thread_memory(
        run_id: str,
        thread_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        _require_run(db, run_id, user.id)
        thread = _require_thread(db, run_id, thread_id, user.id)
        messages = db.list_thread_messages(run_id, thread_id, user.id)
        mgr = TokenBudgetManager()
        summary = thread.get("summary") or ""
        estimated = mgr.calculate_context_tokens(messages, summary=summary) if messages else estimate_tokens(summary)
        return {
            "thread_id": thread["id"],
            "run_id": run_id,
            "message_count": len(messages),
            "estimated_tokens": estimated,
            "max_total_tokens": mgr.budget.max_total_tokens,
            "has_summary": bool(summary.strip()),
            "summary": summary,
            "summary_through_message_id": thread.get("summary_through_message_id"),
        }

    # Backward-compatible default-thread endpoints
    @router.get("/runs/{run_id}/messages", response_model=list[ChatMessageResponse])
    def list_messages_compat(
        run_id: str,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> list[dict[str, Any]]:
        _require_run(db, run_id, user.id)
        thread = db.get_or_create_default_thread(run_id, user.id)
        if not thread:
            return []
        return db.list_thread_messages(run_id, thread["id"], user.id)

    @router.post("/runs/{run_id}/chat", response_model=ChatMessageResponse)
    def chat_with_run_compat(
        request: Request,
        run_id: str,
        body: ChatRequest,
        background_tasks: BackgroundTasks,
        user: AuthenticatedUser = Depends(get_current_user),
        db: ResearchStore = Depends(get_store),
    ) -> dict[str, Any]:
        run = _require_indexed_run(db, run_id, user.id)
        thread = db.get_or_create_default_thread(run_id, user.id)
        if not thread:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
        history = db.list_thread_messages(run_id, thread["id"], user.id)
        use_memories = bool(memory_hook) and not is_admin_caller(request, user)
        long_term_memories = None
        if use_memories and hasattr(memory_hook, "get_active_memory_texts"):
            long_term_memories = memory_hook.get_active_memory_texts(user.id, run_id)

        user_msg = db.add_message(
            run_id=run_id,
            user_id=user.id,
            role="user",
            content=body.question,
            thread_id=thread["id"],
        )
        assistant_msg = _run_chat_turn(
            db=db,
            run=run,
            thread=thread,
            user=user,
            question=body.question,
            history_before_question=history,
            long_term_memories=long_term_memories,
        )
        if use_memories and hasattr(memory_hook, "schedule_extraction"):
            memory_hook.schedule_extraction(
                background_tasks=background_tasks,
                user_id=user.id,
                run_id=run_id,
                thread_id=thread["id"],
                user_message=user_msg["content"],
                assistant_message=assistant_msg["content"],
                topic=run.get("topic", ""),
                model=(run.get("options") or {}).get("model"),
            )
        return assistant_msg

    return router

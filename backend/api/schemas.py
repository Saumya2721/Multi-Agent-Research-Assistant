"""Versioned Pydantic v2 schemas for the FastAPI research API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class CreateRunRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=300)
    max_papers: int = Field(default=8, ge=3, le=15)
    citation_style: Literal["apa"] = "apa"
    model: str | None = Field(default=None, max_length=120)
    idempotency_key: str | None = Field(default=None, max_length=128)

    @field_validator("topic")
    @classmethod
    def strip_topic(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Topic must be at least 2 non-whitespace characters.")
        return cleaned


class RunSummaryResponse(BaseModel):
    id: str
    topic: str
    status: Literal["queued", "running", "succeeded", "failed"]
    stage: str
    rag_status: Literal["pending", "indexed", "skipped", "failed"]
    rag_chunk_count: int = 0
    attempt_count: int = 0
    error_message: str | None = None
    created_at: datetime | str
    updated_at: datetime | str
    completed_at: datetime | str | None = None


class RunDetailResponse(RunSummaryResponse):
    options: dict[str, Any] = Field(default_factory=dict)
    embedding_model: str | None = None


class PaperSourceResponse(BaseModel):
    paper_id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    url: str | None = None
    pdf_url: str | None = None
    doi: str | None = None
    source: str
    citation_count: int = 0
    relevance_score: float | None = None
    abstract_only: bool = True
    summary: dict[str, Any] | None = None
    quotes: list[dict[str, Any]] = Field(default_factory=list)
    citation_string: str | None = None


class ReportResponse(BaseModel):
    run_id: str
    topic: str
    status: str
    rag_status: str
    rag_chunk_count: int = 0
    synthesis: str = ""
    formatted_markdown: str = ""
    papers: list[PaperSourceResponse] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)

    @field_validator("question")
    @classmethod
    def strip_question(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Question must not be empty.")
        return cleaned


class ChatSourceSnippet(BaseModel):
    title: str
    section: str
    text: str
    score: float


class ChatMessageResponse(BaseModel):
    id: str
    run_id: str
    role: Literal["user", "assistant"]
    content: str
    sources: list[ChatSourceSnippet] = Field(default_factory=list)
    created_at: datetime | str

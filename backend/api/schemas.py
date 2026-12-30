"""Versioned Pydantic v2 schemas for the FastAPI research API."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_]{3,24}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SYMBOLS = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def validate_new_password_strength(password: str) -> str:
    """Enforce strong password rules on signup and password reset only (never on login)."""
    if (
        len(password) < 8
        or not any(ch.islower() for ch in password)
        or not any(ch.isupper() for ch in password)
        or not any(ch.isdigit() for ch in password)
        or not any(ch in _SYMBOLS for ch in password)
    ):
        raise ValueError(
            "Password must be at least 8 characters and include uppercase, lowercase, a number, and a symbol."
        )
    return password


def _normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not _EMAIL_RE.match(cleaned) or len(cleaned) > 254:
        raise ValueError("Please enter a valid email address.")
    return cleaned


class SignUpRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=24)
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        cleaned = v.strip()
        if not _USERNAME_RE.match(cleaned):
            raise ValueError("Username must be 3–24 characters (letters, numbers, underscore only).")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _normalize_email(v)

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        return validate_new_password_strength(v)

    @model_validator(mode="after")
    def passwords_match(self) -> "SignUpRequest":
        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class SignInRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _normalize_email(v)


class EmailRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        return _normalize_email(v)


class SessionExchangeRequest(BaseModel):
    access_token: str = Field(..., min_length=10)
    refresh_token: str | None = None


class ExchangeCodeRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=1024)
    code_verifier: str | None = Field(default=None, max_length=256)


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        return validate_new_password_strength(v)

    @model_validator(mode="after")
    def passwords_match(self) -> "ResetPasswordRequest":
        if self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        return self


class UpdateProfileRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=24)

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        cleaned = v.strip()
        if not _USERNAME_RE.match(cleaned):
            raise ValueError("Username must be 3–24 characters (letters, numbers, underscore only).")
        return cleaned


class UserProfileResponse(BaseModel):
    id: str
    username: str
    email: str
    email_verified: bool = False
    avatar_url: str | None = None
    role: str = "user"
    suspended_at: datetime | str | None = None
    created_at: datetime | str | None = None


class AuthResponse(BaseModel):
    user: UserProfileResponse | None = None
    email_verification_required: bool = False
    message: str = ""


class CreateRunRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=300)
    max_papers: int | None = Field(default=None, ge=1, le=15)
    citation_style: Literal["apa"] = "apa"
    model: str | None = Field(default=None, max_length=120)
    expertise_level: Literal["beginner", "intermediate", "advanced"] = "intermediate"
    direction: str | None = Field(default=None, max_length=240)
    idempotency_key: str | None = Field(default=None, max_length=128)

    @field_validator("topic")
    @classmethod
    def strip_topic(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Topic must be at least 2 non-whitespace characters.")
        return cleaned


class UpdateRunRequest(BaseModel):
    is_pinned: bool | None = None
    is_archived: bool | None = None
    tags: list[str] | None = None

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in v[:10]:
            tag = str(raw).strip()[:30]
            if tag and tag.lower() not in seen:
                seen.add(tag.lower())
                cleaned.append(tag)
        return cleaned


class RerunRequest(BaseModel):
    topic: str | None = Field(default=None, min_length=2, max_length=300)
    max_papers: int | None = Field(default=None, ge=1, le=15)
    model: str | None = Field(default=None, max_length=120)
    expertise_level: Literal["beginner", "intermediate", "advanced"] | None = None
    direction: str | None = Field(default=None, max_length=240)


class AnalyzeTopicRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=300)


class AnalyzeTopicResponse(BaseModel):
    topic: str
    is_broad: bool
    reason: str
    provider: str


class SuggestSubtopicsRequest(BaseModel):
    topic: str = Field(..., min_length=2, max_length=300)
    expertise_level: Literal["beginner", "intermediate", "advanced"] = "intermediate"
    count: int = Field(default=5, ge=3, le=6)


class SubtopicSuggestion(BaseModel):
    title: str
    why: str = ""


class SuggestSubtopicsResponse(BaseModel):
    topic: str
    expertise_level: str
    subtopics: list[SubtopicSuggestion] = Field(default_factory=list)
    provider: str


class SimplifyReportResponse(BaseModel):
    run_id: str
    plain_summary: str
    analogies: list[str] = Field(default_factory=list)
    glossary: list[dict[str, str]] = Field(default_factory=list)
    start_here: list[str] = Field(default_factory=list)
    provider: str = "fallback"
    cached: bool = False


class RunSummaryResponse(BaseModel):
    id: str
    topic: str
    status: Literal["queued", "running", "succeeded", "failed"]
    stage: str
    rag_status: Literal["pending", "indexed", "skipped", "failed"]
    rag_skip_reason: str | None = None
    rag_chunk_count: int = 0
    paper_count: int = 0
    is_pinned: bool = False
    is_archived: bool = False
    tags: list[str] = Field(default_factory=list)
    attempt_count: int = 0
    workflow_version: str = "v1"
    branch_statuses: dict[str, str] = Field(default_factory=dict)
    error_message: str | None = None
    objective_id: str | None = None
    objective_version: int | None = None
    created_at: datetime | str
    updated_at: datetime | str
    completed_at: datetime | str | None = None


class RunDetailResponse(RunSummaryResponse):
    options: dict[str, Any] = Field(default_factory=dict)
    embedding_model: str | None = None
    telemetry: dict[str, Any] = Field(default_factory=dict)

    @field_validator("options", mode="before")
    @classmethod
    def strip_internal_options(cls, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        return {k: v for k, v in value.items() if k != "uploaded_paper"}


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
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] | None = None
    quotes: list[dict[str, Any]] = Field(default_factory=list)
    evidence_spans: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[dict[str, Any]] = Field(default_factory=list)
    code_links: list[dict[str, Any]] = Field(default_factory=list)
    citation_string: str | None = None


class ReportResponse(BaseModel):
    run_id: str
    topic: str
    status: str
    rag_status: str
    rag_skip_reason: str | None = None
    rag_chunk_count: int = 0
    workflow_version: str = "v1"
    branch_statuses: dict[str, str] = Field(default_factory=dict)
    claim_verification_summary: dict[str, Any] = Field(default_factory=dict)
    search_scope: dict[str, Any] = Field(default_factory=dict)
    synthesis: str = ""
    structured_synthesis: dict[str, Any] = Field(default_factory=dict)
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
    thread_id: str | None = None
    role: Literal["user", "assistant"]
    content: str
    sources: list[ChatSourceSnippet] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | str


class CreateThreadRequest(BaseModel):
    title: str = Field(default="New Chat", min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        cleaned = v.strip()
        return cleaned or "New Chat"


class RenameThreadRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Thread title must not be empty.")
        return cleaned


class EditMessageRequest(BaseModel):
    content: str = Field(..., min_length=2, max_length=1000)

    @field_validator("content")
    @classmethod
    def strip_content(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Message content must not be empty.")
        return cleaned


class ChatThreadResponse(BaseModel):
    id: str
    run_id: str
    title: str
    summary: str = ""
    summary_through_message_id: str | None = None
    message_count: int = 0
    deleted_at: datetime | str | None = None
    created_at: datetime | str
    updated_at: datetime | str


class UndoTurnResponse(BaseModel):
    removed_message_ids: list[str] = Field(default_factory=list)
    restored_prompt: str | None = None
    summary_cleared: bool = False


class EditAndRegenerateResponse(BaseModel):
    edited_message: ChatMessageResponse
    assistant_message: ChatMessageResponse
    deleted_count: int = 0
    summary_cleared: bool = False


class ThreadMemoryResponse(BaseModel):
    thread_id: str
    run_id: str
    message_count: int = 0
    estimated_tokens: int = 0
    max_total_tokens: int = 6000
    has_summary: bool = False
    summary: str = ""
    summary_through_message_id: str | None = None


class CreateMemoryRequest(BaseModel):
    kind: Literal["preference", "decision", "fact"] = "preference"
    content: str = Field(..., min_length=6, max_length=320)
    importance: float = Field(default=0.85, ge=0.0, le=1.0)
    run_id: str | None = None

    @field_validator("content")
    @classmethod
    def strip_content(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 6:
            raise ValueError("Memory content must be at least 6 characters.")
        return cleaned


class UpdateMemoryRequest(BaseModel):
    kind: Literal["preference", "decision", "fact"] | None = None
    content: str | None = Field(default=None, min_length=6, max_length=320)
    importance: float | None = Field(default=None, ge=0.0, le=1.0)
    is_active: bool | None = None

    @field_validator("content")
    @classmethod
    def strip_optional_content(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if len(cleaned) < 6:
            raise ValueError("Memory content must be at least 6 characters.")
        return cleaned


class AgentMemoryResponse(BaseModel):
    id: str
    run_id: str | None = None
    kind: Literal["preference", "decision", "fact"]
    content: str
    importance: float
    is_active: bool = True
    disabled_at: datetime | str | None = None
    last_accessed_at: datetime | str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | str
    updated_at: datetime | str


# ── Sprint 2: Research Objectives, Findings & Updates ─────────────────────────


class NotificationPolicy(BaseModel):
    on_new_paper: bool = True
    on_contradiction: bool = True
    min_relevance: float = Field(default=0.5, ge=0.0, le=1.0)


class CreateObjectiveRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=120)
    question: str = Field(..., min_length=4, max_length=400)
    cadence: Literal["daily", "weekly", "biweekly", "monthly", "manual"] = "weekly"
    max_papers: int | None = Field(default=None, ge=1, le=15)
    model: str | None = Field(default=None, max_length=120)
    scope: dict[str, Any] = Field(default_factory=dict)
    notification_policy: NotificationPolicy = Field(default_factory=NotificationPolicy)


class UpdateObjectiveRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=120)
    question: str | None = Field(default=None, min_length=4, max_length=400)
    cadence: Literal["daily", "weekly", "biweekly", "monthly", "manual"] | None = None
    max_papers: int | None = Field(default=None, ge=1, le=15)
    model: str | None = Field(default=None, max_length=120)
    scope: dict[str, Any] | None = None
    notification_policy: NotificationPolicy | None = None


class ObjectiveResponse(BaseModel):
    id: str
    title: str
    question: str
    scope: dict[str, Any] = Field(default_factory=dict)
    cadence: str
    notification_policy: dict[str, Any] = Field(default_factory=dict)
    status: Literal["active", "paused", "archived"]
    health: str = "healthy"
    version: int = 1
    consecutive_failures: int = 0
    max_papers: int = 4
    model: str | None = None
    next_run_at: datetime | str | None = None
    last_run_id: str | None = None
    last_run_status: str | None = None
    last_run_stage: str | None = None
    last_successful_run_at: datetime | str | None = None
    last_error: str | None = None
    created_at: datetime | str
    updated_at: datetime | str


class FindingResponse(BaseModel):
    id: str
    objective_id: str | None = None
    paper_id: str | None = None
    run_id: str | None = None
    finding_key: str
    statement: str
    status: str
    confidence: float
    verification_status: str
    scope: str
    current_version: int = 1
    similarity: float | None = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    first_observed_at: datetime | str
    last_observed_at: datetime | str


class FindingVersionResponse(BaseModel):
    id: str
    finding_id: str
    version: int
    run_id: str | None = None
    statement: str
    status: str
    confidence: float
    verification_status: str
    change_reason: str | None = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime | str


class ResearchUpdateResponse(BaseModel):
    id: str
    objective_id: str
    run_id: str | None = None
    summary: str
    material_change: bool = False
    new_papers: list[dict[str, Any]] = Field(default_factory=list)
    new_claims: list[dict[str, Any]] = Field(default_factory=list)
    revised_findings: list[dict[str, Any]] = Field(default_factory=list)
    disagreements: list[str] = Field(default_factory=list)
    should_notify: bool = False
    notification_channels: list[str] = Field(default_factory=list)
    notification_sent_at: datetime | str | None = None
    read_at: datetime | str | None = None
    created_at: datetime | str


# ── Manim Code & Video Explainer Schemas (Module V2 / MC3) ───────────────────


class CreateExplainerRequest(BaseModel):
    paper_id: str | None = Field(default=None, max_length=256)
    expertise_level: Literal["beginner", "intermediate", "advanced"] | None = None
    use_latex: bool = False
    max_chunks: int = Field(default=6, ge=2, le=8)


class UpdateExplainerRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    storyboard: dict[str, Any] | None = None
    manim_code: str | None = Field(default=None, max_length=60000)
    use_latex: bool | None = None
    regenerate_code: bool = False


class RenderExplainerRequest(BaseModel):
    quality: Literal["low", "medium", "high"] = "low"


class ExplainerResponse(BaseModel):
    id: str
    run_id: str
    paper_id: str | None = None
    expertise_level: str = "intermediate"
    use_latex: bool = False
    title: str
    storyboard: dict[str, Any] = Field(default_factory=dict)
    manim_code: str = ""
    scene_class: str = "PaperExplainer"
    validation_status: Literal["valid", "invalid"] = "invalid"
    validation_errors: list[str] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)
    pipeline_methods: dict[str, str] = Field(default_factory=dict)
    render_status: Literal["not_requested", "queued", "rendering", "ready", "failed", "unavailable"] = "not_requested"
    render_error: str | None = None
    video_storage_path: str | None = None
    duration_seconds: int = 0
    created_at: datetime | str
    updated_at: datetime | str

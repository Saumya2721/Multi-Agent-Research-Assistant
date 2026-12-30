"""
Central configuration for the Multi-Agent Research Assistant.
All settings are in one place — change MODEL to swap LLMs, adjust max_papers, etc.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

_LLM_ENV = Path(__file__).resolve().parents[1] / ".env"
_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(_LLM_ENV, override=False)
load_dotenv(_ROOT_ENV, override=False)

# ── LLM Model & Workflow Version ────────────────────────────────────────────
# Change MODEL to swap the Groq model used for all LLM calls.
MODEL = "groq/compound"
WORKFLOW_VERSION = "v2.0"


@dataclass
class Settings:
    """Application-wide settings. Override via environment variables."""

    # Groq
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    model: str = field(default_factory=lambda: os.getenv("MODEL", MODEL))

    # Pipeline
    workflow_version: str = os.getenv("WORKFLOW_VERSION", WORKFLOW_VERSION)
    max_papers: int = int(os.getenv("MAX_PAPERS", "8"))
    max_queries: int = int(os.getenv("MAX_QUERIES", "3"))
    max_retries: int = 1  # retry limit for the retrieve → broaden loop

    # Citation
    citation_style: str = os.getenv("CITATION_STYLE", "apa")

    # Jev Decision API (tool calling, query rewriting, reranking, intent routing)
    typesafe_api_key: str = field(
        default_factory=lambda: os.getenv("TYPESAFE_API_KEY") or os.getenv("JEV_API_KEY", "")
    )
    jev_api_base_url: str = field(
        default_factory=lambda: os.getenv("JEV_API_BASE_URL")
        or os.getenv("TYPESAFE_API_BASE", "https://api.jev.ai/v1")
    )
    jev_model: str = field(
        default_factory=lambda: os.getenv("JEV_MODEL")
        or os.getenv("DECISION_MODEL_MODEL", "jev-decision-1")
    )
    jev_timeout_seconds: int = int(os.getenv("JEV_TIMEOUT_SECONDS", "15"))

    # Network & PDF safety limits
    request_timeout: int = int(os.getenv("REQUEST_TIMEOUT", "30"))
    max_pdf_bytes: int = int(os.getenv("MAX_PDF_BYTES", str(15 * 1024 * 1024)))  # 15 MB
    max_pdf_pages: int = int(os.getenv("MAX_PDF_PAGES", "60"))

    # Cache
    cache_ttl_hours: int = int(os.getenv("CACHE_TTL_HOURS", "24"))
    cache_db_path: str = os.getenv("CACHE_DB_PATH", "research_cache.db")

    # RAG / Embeddings (Cloudflare Workers AI preferred; HuggingFace fallback)
    cloudflare_account_id: str = field(
        default_factory=lambda: os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
    )
    embedding_api_key: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_API_KEY", "")
    )
    embedding_model: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_MODEL", "@cf/baai/bge-small-en-v1.5")
    )
    embedding_dimension: int = int(os.getenv("EMBEDDING_DIMENSION", "384"))
    embedding_batch_size: int = int(os.getenv("EMBEDDING_BATCH_SIZE", "32"))

    hf_api_key: str = field(default_factory=lambda: os.getenv("HF_API_KEY", ""))
    hf_embedding_model: str = os.getenv("HF_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")

    # Vector store: "auto" (pgvector if Supabase configured, else chroma if CHROMA_API_KEY set) | "pgvector" | "chroma"
    vector_store: str = field(default_factory=lambda: os.getenv("VECTOR_STORE", "auto").strip().lower())
    chroma_api_key: str = field(default_factory=lambda: os.getenv("CHROMA_API_KEY", ""))
    chroma_tenant: str = field(default_factory=lambda: os.getenv("CHROMA_TENANT", ""))
    chroma_database: str = field(default_factory=lambda: os.getenv("CHROMA_DATABASE", "default_database"))
    chroma_persist_dir: str = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

    # Sprint 3A: Optional scholarly provider & code artifact flags
    enable_openalex: bool = field(
        default_factory=lambda: os.getenv("ENABLE_OPENALEX", "false").strip().lower() in ("1", "true", "yes")
    )
    enable_github_lookup: bool = field(
        default_factory=lambda: os.getenv("ENABLE_GITHUB_LOOKUP", "false").strip().lower() in ("1", "true", "yes")
    )
    github_token: str = field(default_factory=lambda: os.getenv("GITHUB_TOKEN", ""))


settings = Settings()

"""
Central configuration for the Multi-Agent Research Assistant.
All settings are in one place — change MODEL to swap LLMs, adjust max_papers, etc.
"""

import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()

# ── LLM Model ────────────────────────────────────────────────────────────────
# Change this single variable to swap the Groq model used for all LLM calls.
MODEL = "groq/compound"


@dataclass
class Settings:
    """Application-wide settings. Override via environment variables."""

    # Groq
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    model: str = field(default_factory=lambda: os.getenv("MODEL", MODEL))

    # Pipeline
    max_papers: int = int(os.getenv("MAX_PAPERS", "8"))
    max_queries: int = int(os.getenv("MAX_QUERIES", "3"))
    max_retries: int = 1  # retry limit for the retrieve → broaden loop

    # Citation
    citation_style: str = os.getenv("CITATION_STYLE", "apa")

    # Jev Decision API (tool calling, query rewriting, reranking, intent routing)
    typesafe_api_key: str = field(
        default_factory=lambda: os.getenv("TYPESAFE_API_KEY") or os.getenv("JEV_API_KEY", "")
    )
    jev_api_base_url: str = os.getenv("JEV_API_BASE_URL", "https://api.jev.ai/v1")
    jev_model: str = os.getenv("JEV_MODEL", "jev-decision-1")
    jev_timeout_seconds: int = int(os.getenv("JEV_TIMEOUT_SECONDS", "15"))

    # Network & PDF safety limits
    request_timeout: int = int(os.getenv("REQUEST_TIMEOUT", "30"))
    max_pdf_bytes: int = int(os.getenv("MAX_PDF_BYTES", str(15 * 1024 * 1024)))  # 15 MB
    max_pdf_pages: int = int(os.getenv("MAX_PDF_PAGES", "60"))

    # Cache
    cache_ttl_hours: int = int(os.getenv("CACHE_TTL_HOURS", "24"))
    cache_db_path: str = os.getenv("CACHE_DB_PATH", "research_cache.db")

    # RAG / Embeddings
    hf_api_key: str = field(default_factory=lambda: os.getenv("HF_API_KEY", ""))
    hf_embedding_model: str = os.getenv("HF_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
    chroma_api_key: str = field(default_factory=lambda: os.getenv("CHROMA_API_KEY", ""))
    chroma_tenant: str = field(default_factory=lambda: os.getenv("CHROMA_TENANT", ""))
    chroma_database: str = field(default_factory=lambda: os.getenv("CHROMA_DATABASE", "default_database"))
    chroma_persist_dir: str = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")


settings = Settings()

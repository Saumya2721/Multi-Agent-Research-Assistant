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

    # Network
    request_timeout: int = int(os.getenv("REQUEST_TIMEOUT", "30"))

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

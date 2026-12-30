"""Backend service configuration for FastAPI and Redis worker."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

_BACKEND_ENV = Path(__file__).resolve().parents[1] / ".env"
_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(_BACKEND_ENV, override=False)
load_dotenv(_ROOT_ENV, override=False)


@dataclass
class BackendConfig:
    """Configuration for API server, Supabase auth/DB, Redis, and quotas."""

    # Supabase
    supabase_url: str = field(default_factory=lambda: os.getenv("SUPABASE_URL", ""))
    supabase_anon_key: str = field(default_factory=lambda: os.getenv("SUPABASE_ANON_KEY", ""))
    supabase_service_role_key: str = field(
        default_factory=lambda: os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    )
    supabase_jwt_secret: str = field(default_factory=lambda: os.getenv("SUPABASE_JWT_SECRET", ""))

    # Redis
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    redis_queue_key: str = field(default_factory=lambda: os.getenv("REDIS_QUEUE_KEY", "research:runs"))

    # CORS
    cors_origins: list[str] = field(
        default_factory=lambda: [
            origin.strip()
            for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(",")
            if origin.strip()
        ]
    )

    # Auth cookies & redirects
    frontend_url: str = field(
        default_factory=lambda: os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
    )
    cookie_secure: bool = field(
        default_factory=lambda: os.getenv("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes")
    )
    cookie_samesite: str = field(
        default_factory=lambda: os.getenv("COOKIE_SAMESITE", "lax").strip().lower()
    )
    cookie_domain: str | None = field(
        default_factory=lambda: os.getenv("COOKIE_DOMAIN", "").strip() or None
    )
    require_verified_email: bool = field(
        default_factory=lambda: os.getenv("REQUIRE_VERIFIED_EMAIL", "true").strip().lower() in ("1", "true", "yes")
    )
    google_oauth_enabled: bool = field(
        default_factory=lambda: os.getenv("GOOGLE_OAUTH_ENABLED", "false").strip().lower() in ("1", "true", "yes")
    )
    google_client_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", "").strip())
    google_client_secret: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", "").strip())
    enable_gmail_alerts: bool = field(
        default_factory=lambda: os.getenv("ENABLE_GMAIL_ALERTS", "false").strip().lower() in ("1", "true", "yes")
    )
    gmail_sender_email: str = field(default_factory=lambda: os.getenv("GMAIL_SENDER_EMAIL", "").strip())
    gmail_client_id: str = field(default_factory=lambda: os.getenv("GMAIL_CLIENT_ID", "").strip())
    gmail_client_secret: str = field(default_factory=lambda: os.getenv("GMAIL_CLIENT_SECRET", "").strip())
    gmail_refresh_token: str = field(default_factory=lambda: os.getenv("GMAIL_REFRESH_TOKEN", "").strip())
    internal_service_key: str = field(default_factory=lambda: os.getenv("INTERNAL_SERVICE_KEY", "").strip())
    trust_proxy_headers: bool = field(
        default_factory=lambda: os.getenv("TRUST_PROXY_HEADERS", "false").strip().lower() in ("1", "true", "yes")
    )
    auth_rate_limit_per_minute: int = int(os.getenv("AUTH_RATE_LIMIT_PER_MINUTE", "10"))
    access_cookie_name: str = "mara_access_token"
    refresh_cookie_name: str = "mara_refresh_token"
    access_cookie_max_age: int = int(os.getenv("ACCESS_COOKIE_MAX_AGE", "3600"))
    refresh_cookie_max_age: int = int(os.getenv("REFRESH_COOKIE_MAX_AGE", str(60 * 60 * 24 * 30)))

    # Quotas & guardrails
    max_runs_per_user_hour: int = int(os.getenv("MAX_RUNS_PER_USER_HOUR", "20"))
    default_max_papers: int = int(os.getenv("DEFAULT_MAX_PAPERS", "4"))
    max_papers_limit: int = int(os.getenv("MAX_PAPERS_LIMIT", "4"))
    allowed_models: list[str] = field(
        default_factory=lambda: [
            m.strip()
            for m in os.getenv(
                "ALLOWED_MODELS",
                "groq/compound,llama-3.3-70b-versatile,llama-3.1-8b-instant",
            ).split(",")
            if m.strip()
        ]
    )
    worker_lease_seconds: int = int(os.getenv("WORKER_LEASE_SECONDS", "300"))
    worker_heartbeat_seconds: int = int(os.getenv("WORKER_HEARTBEAT_SECONDS", "20"))
    max_retry_attempts: int = int(os.getenv("MAX_RETRY_ATTEMPTS", "3"))
    outbox_sweep_seconds: int = int(os.getenv("OUTBOX_SWEEP_SECONDS", "15"))
    lease_reclaim_seconds: int = int(os.getenv("LEASE_RECLAIM_SECONDS", "30"))
    memory_per_user_limit: int = int(os.getenv("MEMORY_PER_USER_LIMIT", "500"))
    memory_importance_threshold: float = float(os.getenv("MEMORY_IMPORTANCE_THRESHOLD", "0.7"))
    max_objectives_per_user: int = int(os.getenv("MAX_OBJECTIVES_PER_USER", "25"))
    objective_max_consecutive_failures: int = int(os.getenv("OBJECTIVE_MAX_CONSECUTIVE_FAILURES", "3"))
    scheduler_tick_seconds: int = int(os.getenv("SCHEDULER_TICK_SECONDS", "60"))

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_role_key)


backend_config = BackendConfig()

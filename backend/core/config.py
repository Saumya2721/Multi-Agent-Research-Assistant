"""Backend service configuration for FastAPI and Redis worker."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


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

    # Quotas & guardrails
    max_runs_per_user_hour: int = int(os.getenv("MAX_RUNS_PER_USER_HOUR", "20"))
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

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_role_key)


backend_config = BackendConfig()

"""Redis job queue for dispatching research runs to private workers."""

from __future__ import annotations

import json
import logging
from typing import Any

import redis

from backend.core.config import backend_config

logger = logging.getLogger(__name__)


class RedisRunQueue:
    """Thin wrapper around Redis list LPUSH/BRPOP for research job delivery."""

    def __init__(self, url: str | None = None, queue_key: str | None = None) -> None:
        self.url = url or backend_config.redis_url
        self.queue_key = queue_key or backend_config.redis_queue_key
        self._client: redis.Redis | None = None

    def _get_client(self) -> redis.Redis:
        if self._client is None:
            self._client = redis.Redis.from_url(self.url, decode_responses=True)
        return self._client

    def ping(self) -> bool:
        try:
            return bool(self._get_client().ping())
        except Exception as exc:
            logger.warning("Redis ping failed: %s", exc)
            return False

    def enqueue(self, payload: dict[str, Any]) -> None:
        self._get_client().lpush(self.queue_key, json.dumps(payload))

    def dequeue(self, timeout_seconds: int = 5) -> dict[str, Any] | None:
        item = self._get_client().brpop(self.queue_key, timeout=timeout_seconds)
        if not item:
            return None
        _, raw = item
        return json.loads(raw)

"""Redis connections: db 1 holds sessions, OIDC state, idempotency records and rate limits
(db 0 is the Celery broker)."""
from __future__ import annotations

from functools import lru_cache

import redis

from shared.config import get_settings


@lru_cache
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url(1), decode_responses=True, socket_timeout=5, health_check_interval=30)


@lru_cache
def get_broker_redis() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url(0), decode_responses=True, socket_timeout=5)

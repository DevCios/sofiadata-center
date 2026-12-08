from __future__ import annotations

import time
import uuid
from functools import lru_cache

import redis

from rmm_core.config import get_settings


class RuntimeStateStore:
    """Redis-backed rate limiter & immediate session revocation cache.

    Falls back to in-memory state ONLY when APP_ENV == 'test' so unit tests
    can verify behavior without external Redis; in development/production it
    connects directly to Redis.
    """

    def __init__(self, redis_url: str, *, use_memory_fallback: bool = False) -> None:
        self._use_memory = use_memory_fallback
        self._client: redis.Redis | None = None
        if not use_memory_fallback:
            self._client = redis.Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
        self._mem_counters: dict[str, tuple[int, float]] = {}
        self._mem_revoked: dict[str, float] = {}
        self._mem_nonces: dict[str, float] = {}

    def ping(self) -> bool:
        if self._use_memory:
            return True
        if self._client is None:
            return False
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def check_rate_limit(self, key: str, *, limit: int, window_seconds: int) -> bool:
        """Returns True if allowed, False if limit exceeded."""
        namespaced = f"rl:{key}"
        if self._use_memory:
            now = time.time()
            count, expires = self._mem_counters.get(namespaced, (0, now + window_seconds))
            if now > expires:
                count = 0
                expires = now + window_seconds
            count += 1
            self._mem_counters[namespaced] = (count, expires)
            return count <= limit

        if self._client is None:
            return True
        try:
            pipe = self._client.pipeline()
            pipe.incr(namespaced)
            pipe.expire(namespaced, window_seconds, nx=True)
            results = pipe.execute()
            return int(results[0]) <= limit
        except Exception:
            # Fail-open on transient Redis outage only for rate-limit counter; DB enforces lockout
            return True

    def failures_exceeded(self, key: str, *, limit: int) -> bool:
        """True when `record_failure` was called `limit` times in the current window."""
        namespaced = f"rl:{key}"
        if self._use_memory:
            count, expires = self._mem_counters.get(namespaced, (0, 0.0))
            return time.time() <= expires and count >= limit
        if self._client is None:
            return False
        try:
            value = self._client.get(namespaced)
            return int(str(value or 0)) >= limit
        except Exception:
            # Same fail-open policy as check_rate_limit; the DB lockout still applies.
            return False

    def record_failure(self, key: str, *, window_seconds: int) -> None:
        """Count one failed attempt; the window starts at the first failure."""
        namespaced = f"rl:{key}"
        if self._use_memory:
            now = time.time()
            count, expires = self._mem_counters.get(namespaced, (0, now + window_seconds))
            if now > expires:
                count, expires = 0, now + window_seconds
            self._mem_counters[namespaced] = (count + 1, expires)
            return
        if self._client is None:
            return
        try:
            pipe = self._client.pipeline()
            pipe.incr(namespaced)
            pipe.expire(namespaced, window_seconds, nx=True)
            pipe.execute()
        except Exception:
            return

    def revoke_session_id(self, session_id: uuid.UUID, ttl_seconds: int) -> None:
        key = f"revoked_sid:{session_id}"
        if self._use_memory:
            self._mem_revoked[key] = time.time() + ttl_seconds
            return
        if self._client is None:
            return
        try:
            self._client.setex(key, ttl_seconds, "1")
        except Exception:
            return

    def is_session_revoked(self, session_id: uuid.UUID) -> bool:
        key = f"revoked_sid:{session_id}"
        if self._use_memory:
            expires = self._mem_revoked.get(key)
            if expires is None:
                return False
            if time.time() > expires:
                self._mem_revoked.pop(key, None)
                return False
            return True
        if self._client is None:
            return False
        try:
            return bool(self._client.exists(key))
        except Exception:
            return False

    def register_nonce(self, scope: str, nonce: str, *, ttl_seconds: int = 120) -> bool:
        """Atomically register a request nonce for anti-replay protection.

        Returns True if the nonce is fresh and newly registered, False if it was already seen.
        """
        key = f"nonce:{scope}:{nonce}"
        if self._use_memory:
            now = time.time()
            expires = self._mem_nonces.get(key)
            if expires is not None and now <= expires:
                return False
            self._mem_nonces[key] = now + ttl_seconds
            return True
        if self._client is None:
            return True
        try:
            created = self._client.set(key, "1", nx=True, ex=ttl_seconds)
            return bool(created)
        except Exception:
            # Fail-closed on replay store outage in production to protect agent endpoint
            return False


@lru_cache(maxsize=1)
def get_state_store() -> RuntimeStateStore:
    settings = get_settings()
    return RuntimeStateStore(
        settings.redis_url,
        use_memory_fallback=(settings.app_env == "test"),
    )

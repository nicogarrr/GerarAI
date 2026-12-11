"""Single-use nonce store for the signed identity bridge (anti-replay).

Every bound signature carries a random nonce that must be consumed exactly
once. Storage is Redis ``SET NX EX`` (atomic check-and-mark with TTL).

Availability posture: when Redis is unreachable the store may degrade to a
process-local TTL cache so a Redis outage does not become an auth outage —
but ONLY outside production (local/test). In production the store fails
closed with :class:`NonceBackendUnavailable` (HTTP 503 at the caller, like
the rate limiter), because the local cache only blocks replays seen by THIS
process and the single-use guarantee would silently weaken.

Exception: safe reads (``fail_open=True``). A replayed *read* cannot change
state: the signature still binds tenant, user, timestamp (max-age enforced),
method, path and body hash, so a replayed request can only re-fetch the
exact data its signed identity was already allowed to read, inside the
timestamp window, and the per-process rate limit still bounds how often it
can be replayed. The caller must only set ``fail_open=True`` for safe
methods on non-expensive paths (GET/HEAD reads that trigger no LLM call,
no external fan-out and no state change); every other request keeps
failing closed. A fail-open is logged (``nonce_backend_degraded_fail_open``)
so an outage stays visible.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time

from app.core.errors import exc_summary

logger = logging.getLogger(__name__)

_local_nonces: dict[str, float] = {}
_local_lock = asyncio.Lock()


class NonceBackendUnavailable(RuntimeError):
    """Redis is down and production must not degrade to a local counter."""


async def consume_nonce(
    nonce_key: str,
    *,
    ttl_seconds: int,
    redis_url: str,
    use_redis: bool = True,
    allow_local_fallback: bool = True,
    fail_open: bool = False,
) -> bool:
    """Return True when ``nonce_key`` is fresh (first and only use).

    Returns False when the nonce was already consumed inside the TTL window.
    When Redis is unreachable and ``allow_local_fallback`` is False, raises
    :class:`NonceBackendUnavailable` instead of degrading to the local TTL
    cache. Production callers must pass ``allow_local_fallback=False``.

    When Redis is unreachable, ``allow_local_fallback`` is False and
    ``fail_open`` is True, the nonce check is skipped (returns True) and the
    degradation is logged. Only callers that have established the request
    is a safe read may pass ``fail_open=True`` (see module docstring): a
    replayed read re-fetches data the signed identity could already read,
    while a replayed write could repeat a state change.
    """
    if use_redis:
        try:
            from app.core.redis_client import short_async_redis

            async with short_async_redis(redis_url) as client:
                acquired = await client.set(
                    nonce_key, "1", nx=True, ex=max(int(ttl_seconds), 1)
                )
            return bool(acquired)
        except Exception as exc:  # noqa: BLE001 — fail closed or local fallback
            if not allow_local_fallback:
                if fail_open:
                    # Safe read only: the signature (tenant/user/timestamp/
                    # method/path/body) was already verified by the caller,
                    # so a replay can only re-fetch the same read.
                    logger.warning(
                        "nonce_backend_degraded_fail_open nonce_key_hash=%s cause=%s",
                        hashlib.sha256(nonce_key.encode()).hexdigest()[:16],
                        exc_summary(exc),
                    )
                    return True
                raise NonceBackendUnavailable(
                    "nonce store unreachable"
                ) from exc

    now = time.time()
    async with _local_lock:
        for key, expires in list(_local_nonces.items()):
            if expires <= now:
                _local_nonces.pop(key, None)
        if nonce_key in _local_nonces:
            return False
        _local_nonces[nonce_key] = now + max(int(ttl_seconds), 1)
        return True


def reset_local_nonces() -> None:
    """Test helper: clear the in-process nonce cache."""
    _local_nonces.clear()

"""Huecos de cobertura de app/llm/response_cache.py (ramas de error y config).

Hermetico: sin red ni Redis real. Cada test fija una rama concreta del cache:
validacion de argumentos, bypass, fallos fail-open, cierre y purga.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.core.config import Settings
from app.llm import (
    LLMResponse,
    LLMResponseCache,
    Message,
    Usage,
    build_response_cache,
    decode_response,
    is_cacheable,
    load_cache_settings,
)
from app.llm import response_cache as rc


def run(coro):
    return asyncio.run(coro)


def _resp(finish_reason="stop", **kw) -> LLMResponse:
    return LLMResponse(
        message=Message(role="assistant", content="hola"),
        usage=Usage(),
        model="m",
        provider="p",
        finish_reason=finish_reason,
        **kw,
    )


def _ok(**kw) -> LLMResponse:
    return _resp("stop", **kw)


class _Client:
    def __init__(self, *, get=None, fail_get=False, fail_eval=False, fail_delete=False):
        self._get = get
        self.fail_get = fail_get
        self.fail_eval = fail_eval
        self.fail_delete = fail_delete
        self.deleted: list[str] = []
        self.closed = False

    async def get(self, key):
        if self.fail_get:
            raise RuntimeError("boom")
        return self._get

    async def eval(self, *args):
        if self.fail_eval:
            raise RuntimeError("boom")
        return 1

    async def delete(self, key):
        if self.fail_delete:
            raise RuntimeError("boom")
        self.deleted.append(key)

    async def aclose(self):
        self.closed = True


# -- validacion -------------------------------------------------------------


@pytest.mark.parametrize("kw", [{"ttl_seconds": 0}, {"max_entries": 0}, {"log_every": 0}])
def test_invalid_arguments_are_rejected(kw):
    with pytest.raises(ValueError):
        LLMResponseCache(**kw)


def test_decode_rejects_non_object_and_bytes_are_decoded():
    with pytest.raises(ValueError):
        decode_response(b"[1, 2]")
    with pytest.raises(ValueError):
        decode_response(json.dumps({"v": 999}).encode())


@pytest.mark.parametrize(
    "response,fallback,expected",
    [
        (_ok(), False, True),
        (_ok(), True, False),
        (_resp("length"), False, False),
        (_resp(None), False, True),
        (_ok(warnings=["w"]), False, False),
    ],
)
def test_is_cacheable_branches(response, fallback, expected):
    assert is_cacheable(response, used_fallback=fallback) is expected


# -- configuracion ----------------------------------------------------------


def test_bool_value_prefers_settings_field_then_env_then_default(monkeypatch):
    monkeypatch.setenv("LLM_RESPONSE_CACHE_ENABLED", "true")
    # Un bool en Settings gana sobre el entorno.
    from types import SimpleNamespace

    with_field = SimpleNamespace(llm_response_cache_enabled=False)
    assert rc._bool_value(with_field, "llm_response_cache_enabled", "ENABLED", True) is False  # type: ignore[arg-type]
    settings = Settings(_env_file=None)
    # Sin campo en Settings: entorno, y por ultimo el valor por defecto.
    monkeypatch.delenv("LLM_RESPONSE_CACHE_ENABLED", raising=False)
    assert rc._bool_value(settings, "nada", "ENABLED", True) is True
    monkeypatch.setenv("LLM_RESPONSE_CACHE_ENABLED", "off")
    assert rc._bool_value(settings, "nada", "ENABLED", True) is False
    monkeypatch.setenv("LLM_RESPONSE_CACHE_ENABLED", "yes")
    assert rc._bool_value(settings, "nada", "ENABLED", False) is True


def test_blank_env_value_counts_as_unset(monkeypatch):
    monkeypatch.setenv("LLM_RESPONSE_CACHE_TTL_SECONDS", "   ")
    assert load_cache_settings(Settings(_env_file=None)).ttl_seconds == 900


def test_build_response_cache_when_enabled(monkeypatch):
    monkeypatch.setenv("LLM_RESPONSE_CACHE_ENABLED", "true")
    cache = build_response_cache(Settings(_env_file=None), redis_factory=lambda: _Client())
    assert isinstance(cache, LLMResponseCache)


# -- instrumentacion --------------------------------------------------------


def test_stats_reset_and_record_skip():
    cache = LLMResponseCache()
    cache.record_skip("motivo")
    assert cache.stats().get("skip") == 1
    cache.reset_stats()
    assert cache.stats() == {}


# -- Redis fail-open --------------------------------------------------------


def test_redis_factory_failure_is_fail_open_and_remembered():
    def boom():
        raise RuntimeError("sin redis")

    cache = LLMResponseCache(redis_factory=boom)
    assert run(cache.get("k")) is None
    assert run(cache.get("k")) is None  # segunda vez: cliente marcado como fallido
    assert run(cache.store("k", _ok())) is False
    assert cache.stats().get("error") == 1
    run(cache.evict("k"))  # sin cliente: no hace nada


def test_read_write_and_delete_errors_never_raise():
    client = _Client(fail_get=True, fail_eval=True, fail_delete=True)
    cache = LLMResponseCache(redis_factory=lambda: client)
    assert run(cache.get("k")) is None
    assert run(cache.store("k", _ok())) is False
    run(cache.evict("k"))
    assert cache.stats()["error"] >= 2
    assert cache.stats()["evict"] == 1


def test_store_skips_uncacheable_without_touching_redis():
    client = _Client()
    cache = LLMResponseCache(redis_factory=lambda: client)
    assert run(cache.store("k", _ok(), used_fallback=True)) is False
    assert run(cache.store("k", _ok())) is True
    assert cache.stats()["write"] == 1


def test_evict_deletes_the_key():
    client = _Client()
    cache = LLMResponseCache(redis_factory=lambda: client)
    run(cache.evict("k"))
    assert client.deleted == ["k"]


def test_aclose_variants():
    cache = LLMResponseCache()
    run(cache.aclose())  # sin cliente

    client = _Client()
    cache = LLMResponseCache(redis_factory=lambda: client)
    run(cache.get("k"))
    run(cache.aclose())
    assert client.closed is True

    class _NoCloser:
        async def get(self, key):
            return None

    cache = LLMResponseCache(redis_factory=lambda: _NoCloser())
    run(cache.get("k"))
    run(cache.aclose())

    class _SyncCloser:
        def __init__(self):
            self.n = 0

        async def get(self, key):
            return None

        def close(self):
            self.n += 1

    sync = _SyncCloser()
    cache = LLMResponseCache(redis_factory=lambda: sync)
    run(cache.get("k"))
    run(cache.aclose())
    assert sync.n == 1

    class _BadCloser(_SyncCloser):
        def close(self):
            raise RuntimeError("x")

    bad = _BadCloser()
    cache = LLMResponseCache(redis_factory=lambda: bad)
    run(cache.get("k"))
    run(cache.aclose())  # no propaga


# -- purga ------------------------------------------------------------------


def test_purge_returns_zero_when_disabled(monkeypatch):
    monkeypatch.setenv("LLM_RESPONSE_CACHE_ENABLED", "false")
    assert rc.purge_llm_response_cache(Settings(_env_file=None), redis_factory=lambda: None) == 0


def test_purge_with_no_keys_and_failing_close(monkeypatch):
    monkeypatch.setenv("LLM_RESPONSE_CACHE_ENABLED", "true")

    class _Sync:
        deleted: list[str] = []

        def scan_iter(self, match, count=500):
            return iter([])

        def delete(self, *keys):
            self.deleted.extend(keys)
            return 0

        def close(self):
            raise RuntimeError("x")

    fake = _Sync()
    assert rc.purge_llm_response_cache(Settings(_env_file=None), redis_factory=lambda: fake) == 0
    assert any(key.endswith(":index") for key in fake.deleted)


# -- tenant, traza y cliente por defecto ------------------------------------


def test_current_cache_tenant_follows_the_scope():
    assert rc.current_cache_tenant() is None
    with rc.tenant_cache_scope(5):
        assert rc.current_cache_tenant() == "5"
    assert rc.current_cache_tenant() is None


def test_tracing_failure_never_breaks_the_call(monkeypatch):
    from app.services import tracing

    def boom(**kwargs):
        raise RuntimeError("trace down")

    monkeypatch.setattr(tracing, "trace_generation", boom)
    client = _Client()
    cache = LLMResponseCache(redis_factory=lambda: client)
    assert run(cache.store("k", _ok(), model="m", task="t")) is True


def test_default_client_is_built_from_settings_url(monkeypatch):
    import redis.asyncio as redis_asyncio

    seen = {}

    def fake_from_url(url, **kwargs):
        seen["url"] = url
        seen["kwargs"] = kwargs
        return _Client()

    monkeypatch.setattr(redis_asyncio, "from_url", fake_from_url)
    cache = LLMResponseCache(connect_timeout=0.1, socket_timeout=0.2)
    assert run(cache.store("k", _ok())) is True
    assert seen["kwargs"]["socket_connect_timeout"] == 0.1
    assert seen["kwargs"]["socket_timeout"] == 0.2
    assert "url" in seen

"""Ramas sin cubrir de app/llm/base.py: breakers, marcadores, evict_cached y envelope."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import httpx
import pytest

from app.llm import base
from app.llm.adapters import OpenAICompatibleProvider
from app.llm.errors import ProviderResponseError


class _BadText:
    status_code = 502

    @property
    def text(self):
        raise RuntimeError("cuerpo ilegible")


class _BadText429(_BadText):
    status_code = 429


def _provider(**kw) -> OpenAICompatibleProvider:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={}))
    return OpenAICompatibleProvider(
        api_key="k",
        base_url="https://example.test/v1",
        default_model="m",
        provider_name="p",
        client=httpx.AsyncClient(transport=transport),
        **kw,
    )


@pytest.fixture(autouse=True)
def _clean_breakers():
    registries = (
        base._free_quota_breaker, base._interactive_quota_breaker,
        base._free_tier_breaker, base._payment_required_breaker,
        base._free_quota_breaker_until, base._interactive_quota_breaker_until,
        base._free_tier_breaker_until, base._payment_required_breaker_until,
    )
    for registry in registries:
        registry.clear()
    yield
    for registry in registries:
        registry.clear()


def test_breaker_snapshot_lists_active_and_skips_expired():
    now = time.monotonic()
    base._free_quota_breaker[("p", "m", "fp")] = now + 60
    base._free_quota_breaker[("p", "old", "fp")] = now - 5  # vencido: no aparece
    base._free_tier_breaker[("p", "m2")] = now + 30
    base._free_tier_breaker_until[("p", "m2")] = 123.0
    snapshot = base.breaker_snapshot()
    kinds = {(item["kind"], item["model"]) for item in snapshot}
    assert kinds == {("quota", "m"), ("origin", "m2")}
    origin = next(item for item in snapshot if item["kind"] == "origin")
    assert origin["until"] == 123.0
    assert all(item["seconds_remaining"] > 0 for item in snapshot)


def test_unreadable_body_is_not_a_quota_or_origin_error():
    assert base._is_free_tier_origin_error(_BadText()) is False  # type: ignore[arg-type]
    assert base._is_quota_exhausted_429(_BadText429()) is False  # type: ignore[arg-type]


def test_constructor_validation():
    router = SimpleNamespace(resolve=lambda request: "m")
    with pytest.raises(ValueError, match="timeout_seconds"):
        OpenAICompatibleProvider(
            api_key="k", base_url="https://x.test", default_model="m", timeout_seconds=0
        )
    with pytest.raises(ValueError, match="max_retries"):
        OpenAICompatibleProvider(
            api_key="k", base_url="https://x.test", default_model="m", max_retries=-1
        )
    assert router.resolve(None) == "m"


def test_response_json_rejects_non_json_and_non_object():
    provider = _provider()
    with pytest.raises(ProviderResponseError, match="non-JSON"):
        provider._response_json(httpx.Response(200, text="no es json"))
    with pytest.raises(ProviderResponseError, match="invalid response envelope"):
        provider._response_json(httpx.Response(200, json=[1, 2]))
    assert provider._response_json(httpx.Response(200, json={"a": 1})) == {"a": 1}


class _Child(base.LLMProvider):
    name = "child"

    def __init__(self):
        super().__init__(model_router=SimpleNamespace(resolve=lambda r: "m"))
        self.evicted = []

    async def complete(self, request):  # pragma: no cover - no se llama
        raise NotImplementedError

    async def evict_cached(self, response):
        self.evicted.append(response.cache_key)


class _Parent(base.LLMProvider):
    name = "parent"

    def __init__(self, child, pair, listed):
        super().__init__(model_router=SimpleNamespace(resolve=lambda r: "m"))
        self.child = child
        self.pair = pair  # tupla (proveedor, algo): se usa el primer elemento
        self.listed = listed  # lista con un proveedor y un valor ajeno
        self.empty = ()  # tupla vacia

    async def complete(self, request):  # pragma: no cover
        raise NotImplementedError


def test_evict_cached_delegates_to_contained_providers():
    child_a, child_b, child_c = _Child(), _Child(), _Child()
    parent = _Parent(child_a, (child_b, "extra"), [child_c, "ajeno"])
    parent.empty_tuple_child = ((),)  # tupla anidada vacia: child None
    asyncio.run(parent.evict_cached(SimpleNamespace(cache_key="clave")))
    assert child_a.evicted == child_b.evicted == child_c.evicted == ["clave"]


def test_evict_cached_is_a_noop_without_cache_key():
    child = _Child()
    parent = _Parent(child, (child, "x"), [child])
    asyncio.run(parent.evict_cached(SimpleNamespace(cache_key=None)))
    assert child.evicted == []


def test_send_without_injected_client_opens_its_own(monkeypatch):
    seen = {}

    class _Client:
        def __init__(self, timeout=None):
            seen["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None, json=None):
            seen["url"] = url
            return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(base.httpx, "AsyncClient", _Client)
    provider = OpenAICompatibleProvider(
        api_key="k", base_url="https://example.test/v1", default_model="m", provider_name="p"
    )
    monkeypatch.setattr("app.llm.free_only.enforce_free_only", lambda url, payload: None)
    response = asyncio.run(
        provider._send("https://example.test/v1/x", headers={}, payload={"model": "m"})
    )
    assert response.json() == {"ok": True}
    assert seen["url"] == "https://example.test/v1/x"

"""Ruta de chat OpenCode Go: /inference/go/openai/v1 (doc oficial) con la vieja /zen/go/v1 aceptada.

Solo configuracion y transporte simulado: ninguna llamada de red.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

import httpx
import pytest

from app.core.config import Settings
from app.llm import LLMRequest, Message
from app.llm import thesis_inference_quota as q
from app.llm.factory import create_llm_provider
from app.llm.opencode_usage import fetch_go_usage
from app.llm.tenant_config import PROVIDER_CATALOG
from app.llm.thesis_go import THESIS_GO_ENDPOINT, create_thesis_narrative_provider

NEW = "https://opencode.ai/inference/go/openai/v1"
OLD = "https://opencode.ai/zen/go/v1"
USAGE_NEW = "https://opencode.ai/inference/go/v1/usage"
REPO = Path(__file__).resolve().parents[2]


# Forma de la respuesta real medida el 2026-12-07 contra la ruta nueva (sin texto de usuario).
_REAL_SHAPE = {
    "id": "gw-x", "object": "chat.completion", "model": "deepseek-v4.1-flash",
    "choices": [{"index": 0, "finish_reason": "stop", "message": {
        "role": "assistant", "content": "ok", "reasoning_content": "razonamiento"}}],
    "usage": {"prompt_tokens": 35, "completion_tokens": 13, "total_tokens": 48,
              "prompt_tokens_details": {"cached_tokens": 0},
              "completion_tokens_details": {"reasoning_tokens": 10}, "cost": 0,
              "opencode": {"billing_source": "go", "list_cost": 1.3e-05}},
}


def _s(**kw) -> Settings:
    return Settings(_env_file=None, opencode_go_api_key="k", **kw)


def test_defaults_use_the_new_route():
    s = _s()
    assert s.opencode_go_base_url == NEW
    assert s.thesis_go_base_url == NEW
    assert s.chat_go_subscription_base_url == NEW
    assert PROVIDER_CATALOG["opencode-go"].base_url == NEW
    assert THESIS_GO_ENDPOINT == NEW


def test_default_provider_posts_to_new_chat_completions():
    seen = {}

    def handler(req):
        seen["url"] = str(req.url)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json=_REAL_SHAPE)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            p = create_llm_provider(_s(), client=c)
            return await p.complete(LLMRequest(messages=[Message("user", "hola")]))

    asyncio.run(go())
    assert seen["url"] == NEW + "/chat/completions"
    assert seen["auth"] == "Bearer k"


@pytest.mark.parametrize("base", [NEW, OLD, NEW + "/", OLD + "/"])
def test_thesis_accepts_new_and_legacy_endpoint(base):
    p = create_thesis_narrative_provider(_s(
        thesis_go_enabled=True, thesis_go_api_key="t", thesis_go_base_url=base,
        thesis_go_model="deepseek-v4.1-flash"))
    assert p.name == "opencode-go"
    assert p._base_url == base.rstrip("/")  # noqa: SLF001


@pytest.mark.parametrize("base", [
    "https://opencode.ai/zen/v1", "https://opencode.ai/inference/go/v1",
    "https://opencode.ai.evil.test/inference/go/openai/v1",
    "http://opencode.ai/inference/go/openai/v1", "https://opencode.ai/inference/go/openai/v1/x"])
def test_thesis_rejects_other_endpoints(base):
    p = create_thesis_narrative_provider(_s(
        thesis_go_enabled=True, thesis_go_api_key="t", thesis_go_base_url=base,
        thesis_go_model="deepseek-v4.1-flash"))
    assert getattr(p, "reason", "") == "thesis_go_endpoint_not_approved"


@pytest.fixture
def store(monkeypatch):
    from tests.test_thesis_inference_attempt_quota import Store
    st = Store()
    monkeypatch.setattr(q, "_redis", lambda: st, raising=False)
    return st


@pytest.mark.parametrize("url", [NEW + "/chat/completions", OLD + "/chat/completions"])
def test_quota_destination_accepts_both(url, monkeypatch):
    calls = []
    monkeypatch.setattr(q, "_reserve", lambda *a: calls.append(a))
    with q.scope(14):
        q.reserve_request(url, {"model": q.MODEL, "max_tokens": 700})
    assert len(calls) == 1


@pytest.mark.parametrize("url", [
    "http://opencode.ai/inference/go/openai/v1/chat/completions",
    "https://opencode.ai.evil.test/inference/go/openai/v1/chat/completions",
    "https://opencode.ai/inference/go/v1/chat/completions",
    "https://opencode.ai/inference/go/openai/v1/embeddings",
    "https://opencode.ai/inference/openai/v1/chat/completions",
])
def test_quota_destination_rejects_lookalikes(url, monkeypatch):
    calls = []
    monkeypatch.setattr(q, "_reserve", lambda *a: calls.append(a))
    with q.scope(14), pytest.raises(q.ThesisInferenceQuotaError):
        q.reserve_request(url, {"model": q.MODEL, "max_tokens": 700})
    assert not calls


def _usage(base, handler):
    original = httpx.AsyncClient
    httpx.AsyncClient = lambda **kw: original(transport=httpx.MockTransport(handler), **kw)
    try:
        return asyncio.run(fetch_go_usage(base, "k", session="s"))
    finally:
        httpx.AsyncClient = original


def test_usage_new_base_uses_documented_usage_url():
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(200, json={"usage": {}})

    assert _usage(NEW, h) == {"usage": {}}
    assert seen == [USAGE_NEW]


def test_usage_legacy_base_still_works():
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(200, json={"usage": {}})

    assert _usage(OLD, h) == {"usage": {}}
    assert seen == [OLD + "/usage"]


@pytest.mark.parametrize("base", [
    "https://opencode.ai.evil.test/inference/go/openai/v1",
    "http://opencode.ai/inference/go/openai/v1",
    "https://opencode.ai/inference/go/v1", "https://opencode.ai/zen/v1", ""])
def test_usage_never_sends_key_elsewhere(base):
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json={"usage": {}})

    assert _usage(base, h) is None
    assert not seen


@pytest.mark.parametrize("rel", [
    "docker-compose.yml", "docker-compose.prod.yml", ".env.production.example",
    "docker.env.example", "lib/env.ts"])
def test_deploy_files_default_to_new_route(rel):
    text = (REPO / rel).read_text(encoding="utf-8")
    assert NEW in text
    checked = 0
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if re.search(r"(OPENCODE_GO|THESIS_GO|CHAT_GO_SUBSCRIPTION)_BASE_URL", line) or (
            "SUBSCRIPTION_BASE_URL" in line
        ):
            checked += 1
            assert OLD not in line, (rel, line)
    assert checked

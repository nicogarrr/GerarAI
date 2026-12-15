"""LLM_PROVIDER=gemini: Gemini unico, sin OpenCode Go en ninguna ruta."""

import asyncio
import json

import httpx

from app.core.config import Settings
from app.llm.cascade import CascadeProvider
from app.llm.chat_provider import create_background_llm_provider, create_chat_llm_provider
from app.llm.contracts import LLMRequest, Message
from app.llm.factory import GEMINI_ONLY_MODELS, create_llm_provider
from app.llm.free_interactive import create_free_interactive_provider
from app.llm.readiness import llm_configuration_issue
from app.llm.thesis_go import create_thesis_narrative_provider

OK = {
    "id": "r1",
    "model": "m",
    "choices": [{"message": {"role": "assistant", "content": "hola"}, "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}


def _settings(**kw) -> Settings:
    base = dict(
        _env_file=None,
        llm_provider="gemini",
        gemini_api_key="gemini-key",
        gemini_free_plan_confirmed=True,
        # Todo lo demas encendido a proposito: nada debe colarse.
        opencode_go_api_key="go-key",
        groq_api_key="groq-key",
        groq_free_plan_confirmed=True,
        groq_zdr_confirmed=True,
        openrouter_api_key="or-key",
        chat_go_subscription_enabled=True,
        thesis_go_enabled=True,
        thesis_go_api_key="go-key",
        gemini_chat_fallback_enabled=False,
        groq_chat_fallback_enabled=True,
        openrouter_chat_fallback_enabled=True,
        opencode_free_chat_fallback_enabled=True,
    )
    base.update(kw)
    return Settings(**base)


def _hosts(provider) -> list[str]:
    members = getattr(provider, "members", (provider,))
    return [str(getattr(m, "_base_url", "")) for m in members]


def test_gemini_only_chain_is_flash_lite_then_flash() -> None:
    provider = create_llm_provider(_settings())
    assert isinstance(provider, CascadeProvider)
    assert provider.member_names == ["gemini", "gemini"]
    request = LLMRequest(messages=[Message("user", "hola")], task="chat")
    models = [m.model_router.resolve(request) for m in provider.members]
    assert models == list(GEMINI_ONLY_MODELS)
    assert all("generativelanguage.googleapis.com" in h for h in _hosts(provider))


def test_gemini_only_all_routes_avoid_opencode() -> None:
    settings = _settings()
    for provider in (
        create_chat_llm_provider(settings),
        create_background_llm_provider(settings),
        create_free_interactive_provider(settings),
        create_thesis_narrative_provider(settings),
    ):
        assert provider.name != "disabled"
        assert all("opencode.ai" not in h for h in _hosts(provider))
        names = getattr(provider, "member_names", [provider.name])
        assert set(names) == {"gemini"}


def test_gemini_only_flags_and_readiness() -> None:
    settings = _settings()
    assert settings.gemini_only
    assert settings.gemini_chat_fallback_active
    assert not settings.groq_chat_fallback_active
    assert not settings.openrouter_chat_fallback_active
    assert not settings.opencode_free_chat_fallback_active
    assert llm_configuration_issue(settings) is None
    assert llm_configuration_issue(_settings(gemini_api_key="")) == "gemini_api_key_not_configured"
    assert (
        llm_configuration_issue(_settings(gemini_free_plan_confirmed=False))
        == "gemini_free_plan_not_confirmed"
    )


def test_gemini_only_without_key_fails_closed_not_go() -> None:
    provider = create_llm_provider(_settings(gemini_api_key=""))
    assert provider.name == "disabled"
    assert provider.reason == "gemini_not_configured"  # type: ignore[attr-defined]


def test_gemini_only_live_call_hits_only_google() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append((request.url.host, payload["model"]))
        return httpx.Response(200, json=OK)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = create_chat_llm_provider(_settings(), client=client)
    response = asyncio.run(
        provider.complete(LLMRequest(messages=[Message("user", "hola")], task="chat"))
    )
    assert response.provider == "gemini"
    assert calls == [("generativelanguage.googleapis.com", "gemini-3.5-flash-lite")]

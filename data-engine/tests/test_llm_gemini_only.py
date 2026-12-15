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


def test_gemini_only_availability_ignores_stale_opencode_quota(monkeypatch) -> None:
    """Breaker viejo de Go + Gemini libre: Enviar habilitado, proveedor Gemini."""
    import time

    from app.llm import base
    from app.services.llm_availability import availability

    monkeypatch.setitem(
        base._interactive_quota_breaker,
        ("opencode-go", "deepseek-v4.1-flash"),
        time.monotonic() + 999_999,
    )
    monkeypatch.setitem(
        base._interactive_quota_breaker,
        ("opencode-go-subscription", "deepseek-v4.1-flash"),
        time.monotonic() + 999_999,
    )
    for feature in ("chat", "thesis", "analysis", "debate"):
        result = availability(feature, _settings())  # type: ignore[arg-type]
        assert result["can_start"] is True, (feature, result)
        assert result["state"] == "unverified", (feature, result)
        assert result["provider"] == "gemini", (feature, result)
        assert result["resets_at"] is None


def test_gemini_only_degraded_names_gemini_and_wait_is_not_go(monkeypatch) -> None:
    """Un modelo Gemini en cuota y otro libre: degradado can_start, sin espera de Go."""
    import time

    from app.llm import base
    from app.services.llm_availability import availability

    monkeypatch.setitem(
        base._interactive_quota_breaker,
        ("gemini", GEMINI_ONLY_MODELS[0]),
        time.monotonic() + 3600,
    )
    monkeypatch.setitem(
        base._interactive_quota_breaker,
        ("opencode-go", "deepseek-v4.1-flash"),
        time.monotonic() + 999_999,
    )
    result = availability("chat", _settings())
    assert result["state"] == "degraded"
    assert result["can_start"] is True
    assert result["provider"] == "gemini"
    assert result["reason"] == "quota"
    assert result["retry_after_seconds"] <= 3600


def test_gemini_only_readiness_ok_despite_opencode_quota(monkeypatch) -> None:
    """Readiness llm=ok si Gemini responde; nunca degraded:quota por Go."""
    import time

    import main
    from app.llm import base

    monkeypatch.setitem(
        base._interactive_quota_breaker,
        ("opencode-go", "deepseek-v4.1-flash"),
        time.monotonic() + 999_999,
    )
    settings = _settings(opencode_go_base_url="http://127.0.0.1:4098/v1")
    assert main._llm_quota_degraded(settings) is False
    assert main._probe_llm(settings) == "ok"


def test_gemini_only_headline_translation_never_pins_opencode(monkeypatch) -> None:
    """Titulares: la cadena gratuita no fija opencode-go en Gemini unico."""
    from app.services import public_headline_translation as headlines

    monkeypatch.setattr(headlines, "get_settings", lambda: _settings())
    chain = headlines.free_provider_chain()
    assert len(chain) == 1
    provider, model = chain[0]
    assert model is None
    assert set(getattr(provider, "member_names", [provider.name])) == {"gemini"}
    assert all("opencode.ai" not in h for h in _hosts(provider))


import pytest


@pytest.mark.parametrize("feature", ["chat", "thesis", "analysis", "debate"])
def test_real_quota_pause_still_reports_pause(monkeypatch, feature) -> None:
    """Sin candidato libre la pausa por cuota sigue siendo pausa (fail-fast).

    Mismo contrato en las cuatro rutas, con breakers locales como única
    lectura: sin proveedor real ni lector de cuota de Go.
    """
    import time

    from app.llm import base
    from app.services.llm_availability import availability

    for model in GEMINI_ONLY_MODELS:
        monkeypatch.setitem(
            base._interactive_quota_breaker,
            ("gemini", model),
            time.monotonic() + 3600,
        )
    result = availability(feature, _settings())  # type: ignore[arg-type]
    assert result["state"] == "paused"
    assert result["can_start"] is False
    assert result["reason"] == "quota"
    assert result["provider"] == "gemini"
    assert result["resets_at"] is None


def test_gemini_only_translates_rag_query_and_analyzes_second_order(monkeypatch) -> None:
    from app.services import second_order_news_service as news
    from app.services.knowledge_rag import query_translation

    calls = []
    settings = _settings(opencode_go_model="not-an-approved-go-model")

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append((request.url.host, payload["model"]))
        text = '{"themes":[]}' if payload.get("response_format") else "What does Buffett say about moats?"
        data = {**OK, "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]}
        return httpx.Response(200, json=data)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            def factory(config=None):
                return create_llm_provider(config or settings, client=client)

            monkeypatch.setattr(query_translation, "_cache", {})
            monkeypatch.setattr(query_translation, "create_llm_provider", factory)
            monkeypatch.setattr(news, "get_settings", lambda: settings)
            monkeypatch.setattr(news, "create_llm_provider", factory)
            translated, note = await query_translation.english_variant(
                "¿Qué dice Buffett sobre las ventajas competitivas?", settings=settings,
            )
            assert (translated, note) == ("What does Buffett say about moats?", None)
            translated, note = await query_translation.english_variant(
                "¿Qué dice Buffett sobre las ventajas competitivas?",
                settings=_settings(gemini_free_plan_confirmed=False),
            )
            assert translated is None and note
            extraction, response = await news._extract_with_llm("Subió el precio del cobre.")
            assert extraction.themes == []
            assert response.provider == "gemini"

    asyncio.run(run())
    assert calls == [("generativelanguage.googleapis.com", GEMINI_ONLY_MODELS[0])] * 2


def test_llm_settings_match_the_gemini_chain_even_without_go(monkeypatch) -> None:
    from sqlalchemy.orm import Session

    from app.api.routes import settings as routes

    settings = _settings(opencode_go_api_key=None, opencode_go_model="not-the-chat-model")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    with Session() as db:
        view = routes.LLMSettingsResponse.model_validate(routes.get_llm_settings(db))

    assert view.provider == "gemini"
    assert (view.model, view.fallback_model) == GEMINI_ONLY_MODELS
    assert view.reasoning_effort == "low"
    assert view.configured and view.api_key_configured
    assert view.api_key_last4 is None


def test_go_credentials_cannot_enable_gemini_in_settings(monkeypatch) -> None:
    from sqlalchemy.orm import Session

    from app.api.routes import settings as routes

    for config, has_key in (
        (_settings(gemini_api_key=None), False),
        (_settings(gemini_free_plan_confirmed=False), True),
        (_settings(llm_enabled=False), True),
    ):
        monkeypatch.setattr(routes, "get_settings", lambda config=config: config)
        with Session() as db:
            view = routes.LLMSettingsResponse.model_validate(routes.get_llm_settings(db))

        assert view.provider == "gemini"
        assert view.status == "disabled"
        assert not view.configured and not view.enabled
        assert view.api_key_configured is has_key
        assert view.model is None and view.fallback_model is None

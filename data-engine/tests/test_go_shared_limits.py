"""Solo dobles HTTP, sin cuenta ni tráfico real. Misma ruta que el despliegue Go."""

from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest

from app.core.config import Settings
from app.llm import LLMRequest, Message, base
from app.llm.chat_provider import create_background_llm_provider, create_chat_llm_provider
from app.llm.errors import ProviderHTTPError
from app.llm.factory import create_llm_provider
from app.llm.free_interactive import create_free_interactive_provider
from app.llm.run_guard import LLMGuardAbort
from app.llm.thesis_go import create_thesis_narrative_provider
from app.services.llm_availability import availability

GO_MODEL = "deepseek-v4.1-flash"
GO_URL = "https://opencode.ai/inference/go/openai/v1/chat/completions"


def _config(**kwargs):
    config = dict(
        llm_enabled=True,
        llm_provider="opencode-go",
        chat_go_subscription_enabled=True,
        opencode_go_api_key="test-subscription-only",
        opencode_go_model=GO_MODEL,
        opencode_go_fallback_model="",
        llm_model_overrides={},
        llm_free_only=False,
        thesis_go_enabled=False,
        opencode_free_chat_fallback_enabled=False,
        gemini_chat_fallback_enabled=False,
    )
    return Settings(**{"_env_file": None, **config, **kwargs})


def _reply(model=GO_MODEL, content="La diversificación reparte el riesgo entre distintos activos."):
    return httpx.Response(
        200,
        json={
            "id": "test",
            "model": model,
            "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 130, "completion_tokens": 20, "total_tokens": 150},
        },
    )


@pytest.mark.parametrize("first", ["chat", "thesis"])
@pytest.mark.parametrize("status", [402, 429])
def test_go_limit_is_per_credential_across_cerebro_thesis_and_debate(first, status):
    requests = []

    def exhausted(req):
        requests.append(str(req.url))
        return httpx.Response(
            status, json={"error": "weekly usage limit reached"}, headers={"Retry-After": "7200"}
        )

    async def probe():
        cfg = _config()
        async with httpx.AsyncClient(transport=httpx.MockTransport(exhausted)) as client:
            chat = create_chat_llm_provider(cfg, client=client)
            thesis = create_thesis_narrative_provider(cfg, client=client)
            # La tesis v2 desactiva reintentos, no el registro del corte de cuota.
            thesis.retry_rate_limited = False
            for provider in (chat, thesis) if first == "chat" else (thesis, chat):
                with pytest.raises(ProviderHTTPError) as err:
                    await provider.complete(LLMRequest([Message("user", "prueba")], task="chat"))
                assert err.value.status_code == status
            assert requests == [GO_URL]
            for feature in ("chat", "thesis", "debate", "analysis"):
                state = availability(feature, cfg)
                assert not state["can_start"] and 7100 < state["retry_after_seconds"] <= 7200
                assert availability(feature, _config(opencode_go_api_key="other-test-key"))["can_start"]
            assert "test-subscription-only" not in repr(base.breaker_snapshot())

    asyncio.run(probe())


def test_thesis_and_chat_share_a_go_limit_not_their_gemini_answers():
    requests = []

    def respond(req):
        requests.append(json.loads(req.content)["model"])
        if str(req.url) == GO_URL:
            return httpx.Response(429, json={"error": "monthly quota exhausted"})
        return _reply("gemini-3.5-flash-lite")

    async def probe():
        cfg = _config(
            gemini_chat_fallback_enabled=True, gemini_api_key="test-gemini", gemini_free_plan_confirmed=True
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            thesis = create_thesis_narrative_provider(cfg, client=client)
            narrative = await thesis.complete(LLMRequest([Message("user", "tesis")], task="deep_thesis"))
            assert narrative.provider == "gemini" and narrative.model == "gemini-3.5-flash-lite"
            assert narrative.fallback_trail == (f"opencode-go:{GO_MODEL}:ProviderHTTPError429",)
            for feature in ("thesis", "chat"):
                state = availability(feature, cfg)
                assert state["can_start"] and state["state"] == "degraded" and state["provider"] == "gemini"
            chat = create_chat_llm_provider(cfg, client=client)
            result = await chat.complete(LLMRequest([Message("user", "prueba")], task="chat"))
            assert result.provider == "gemini" and result.fallback_trail[0].endswith("ProviderHTTPError429")
            assert requests == [GO_MODEL, "gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]

    asyncio.run(probe())


def test_no_run_guard_no_call_even_from_chat():
    calls = []

    def respond(req):
        calls.append(str(req.url))
        return _reply()

    async def probe():
        cfg = _config(llm_run_guard_required=True, opencode_free_chat_fallback_enabled=True)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            for factory in (
                create_chat_llm_provider,
                create_thesis_narrative_provider,
                create_background_llm_provider,
                create_llm_provider,
                create_free_interactive_provider,
            ):
                with pytest.raises(LLMGuardAbort, match="guard_required_but_inactive"):
                    await factory(cfg, client=client).complete(
                        LLMRequest([Message("user", "prueba")], task="chat")
                    )
            assert calls == []

    asyncio.run(probe())


def test_usage_seed_only_pauses_and_times_its_own_credential():
    cfg = _config()
    other = _config(opencode_go_api_key="test-unrelated")
    pair = [("opencode-go", GO_MODEL)]
    base.seed_quota_breakers(pair, other.opencode_go_api_key, time.time() + 7200)
    for feature in ("chat", "analysis", "debate", "thesis"):
        assert not availability(feature, other)["can_start"]
        assert availability(feature, cfg)["can_start"]
    base.seed_quota_breakers(pair, cfg.opencode_go_api_key, time.time() + 300)
    for feature in ("chat", "analysis", "debate", "thesis"):
        assert 290 < availability(feature, cfg)["retry_after_seconds"] <= 300
        assert 7190 < availability(feature, other)["retry_after_seconds"] <= 7200


def test_transient_throttle_in_thesis_does_not_pause_chat():
    posts = []

    def reply(req):
        posts.append(str(req.url))
        if len(posts) == 1:
            return httpx.Response(429, json={"error": "rate limited"}, headers={"Retry-After": "5"})
        return _reply()

    async def probe():
        cfg = _config()
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            writer = create_thesis_narrative_provider(cfg, client=client)
            writer.retry_rate_limited = False
            with pytest.raises(ProviderHTTPError):
                await writer.complete(LLMRequest([Message("user", "tesis")], task="deep_thesis"))
            assert availability("chat", cfg)["can_start"]
            chat = create_chat_llm_provider(cfg, client=client)
            result = await chat.complete(LLMRequest([Message("user", "prueba")], task="chat"))
            assert result.model == GO_MODEL and posts == [GO_URL, GO_URL]

    asyncio.run(probe())


@pytest.mark.parametrize("free_backup", [True, False])
def test_required_guard_blocks_backup_when_an_existing_quota_breaker_skips_go(free_backup):
    calls = []

    def respond(req):
        calls.append(str(req.url))
        return _reply()

    async def probe():
        cfg = _config(
            llm_run_guard_required=True,
            opencode_free_chat_fallback_enabled=free_backup,
            gemini_chat_fallback_enabled=not free_backup,
            gemini_api_key="test-gemini",
            gemini_free_plan_confirmed=True,
        )
        base.seed_quota_breakers([("opencode-go", GO_MODEL)], cfg.opencode_go_api_key, time.time() + 300)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            chat = create_chat_llm_provider(cfg, client=client)
            with pytest.raises(LLMGuardAbort, match="guard_required_but_inactive"):
                await chat.complete(LLMRequest([Message("user", "prueba")], task="chat"))
            assert calls == []

    asyncio.run(probe())


def test_chat_uses_go_again_after_its_reset_not_an_additional_ninety_seconds(monkeypatch):
    attempted = []

    def respond(req):
        model = json.loads(req.content)["model"]
        attempted.append(model)
        if len(attempted) == 1:
            return httpx.Response(429, json={"error": "weekly quota exhausted"}, headers={"Retry-After": "3"})
        return _reply(model)

    async def probe():
        cfg = _config(
            gemini_chat_fallback_enabled=True, gemini_api_key="test-gemini", gemini_free_plan_confirmed=True
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            chat = create_chat_llm_provider(cfg, client=client)
            request = LLMRequest([Message("user", "prueba")], task="chat")
            assert (await chat.complete(request)).provider == "gemini"
            assert (await chat.complete(request)).provider == "gemini"
            assert attempted == [GO_MODEL, "gemini-3.5-flash-lite", "gemini-3.5-flash-lite"]
            (key,) = base._interactive_quota_breaker
            monkeypatch.setitem(base._interactive_quota_breaker, key, time.monotonic() - 1)
            assert (await chat.complete(request)).model == GO_MODEL
            assert attempted[-1] == GO_MODEL

    asyncio.run(probe())


@pytest.mark.parametrize(
    "factory",
    [
        create_background_llm_provider,
        create_thesis_narrative_provider,
        create_free_interactive_provider,
        create_chat_llm_provider,
    ],
)
def test_platform_backup_names_every_failed_provider_in_order_without_message_or_credentials(factory):
    attempts = []
    free = "deepseek-v4.1-flash-free"
    gemini = "gemini-3.5-flash-lite"

    def respond(req):
        model = json.loads(req.content)["model"]
        attempts.append(model)
        if model == GO_MODEL:
            return httpx.Response(429, json={"error": "weekly quota exhausted: private-example"})
        if model == free:
            return httpx.Response(403, json={"error": "not eligible: private-example"})
        assert model == gemini
        return _reply(gemini)

    async def probe():
        cfg = _config(
            opencode_free_chat_fallback_enabled=True,
            gemini_chat_fallback_enabled=True,
            gemini_api_key="test-gemini",
            gemini_free_plan_confirmed=True,
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            chain = factory(cfg, client=client)
            request = LLMRequest([Message("user", "consulta privada de prueba")], task="chat")
            result = await chain.complete(request)
            assert result.provider == "gemini" and result.model == gemini
            assert attempts == [GO_MODEL, free, gemini]
            primary = "opencode-go-subscription" if factory is create_chat_llm_provider else "opencode-go"
            assert result.fallback_trail == (
                f"{primary}:{GO_MODEL}:ProviderHTTPError429",
                f"opencode-free:{free}:ProviderHTTPError403",
            )
            assert "private-example" not in repr(result.fallback_trail)

    asyncio.run(probe())

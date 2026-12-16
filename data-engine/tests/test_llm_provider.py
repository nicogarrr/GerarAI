import asyncio
import json
from decimal import Decimal

import httpx
import pytest

from app.core.config import Settings
from app.llm import (
    MODEL_ALIASES,
    DisabledProvider,
    LLMRequest,
    Message,
    OpenAICompatibleProvider,
    ProviderDisabledError,
    ProviderHTTPError,
    ProviderResponseError,
    TaskModelRouter,
    create_llm_provider,
    parse_json_response,
)
from app.llm.model_aliases import ModelAlias, ModelAliasRegistry
from app.services.llm_router import ROUTES, ModelRoute, route_model, route_table


def run(coroutine):
    return asyncio.run(coroutine)


def test_factory_is_deterministically_disabled_without_opencode_key():
    provider = create_llm_provider(
        Settings(_env_file=None, opencode_go_api_key=None)
    )

    assert isinstance(provider, DisabledProvider)
    assert provider.reason == "opencode_go_api_key_not_configured"
    with pytest.raises(ProviderDisabledError, match="opencode_go_api_key_not_configured"):
        run(provider.complete(LLMRequest(messages=[Message("user", "Hello")])))


def test_factory_routes_opencode_go_and_rejects_standalone_openrouter():
    provider = create_llm_provider(
        Settings(
            _env_file=None,
            opencode_go_api_key="test-secret",
            opencode_go_base_url="https://opencode.ai/zen/go/v1",
            opencode_go_model="space-bunny-free",
        )
    )

    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.name == "opencode-go"
    with pytest.raises(ValueError, match="OpenCode Go, the free cascade or Gemini only"):
        create_llm_provider(
            Settings(
                _env_file=None,
                llm_provider="openrouter",
                opencode_go_api_key="test-secret",
            )
        )


def test_task_router_uses_one_opencode_model_for_every_task():
    assert all(route.model == "deepseek-v4.1-flash" for route in ROUTES.values())
    assert route_model("deep_thesis").model == "deepseek-v4.1-flash"
    assert route_model("cheap_extraction").model == "deepseek-v4.1-flash"
    assert (
        TaskModelRouter(default_model="space-bunny-free")
        .resolve(LLMRequest(messages=[Message("user", "Extract")], task="chat"))
        == "deepseek-v4.1-flash"
    )


def test_opencode_model_alias_resolves_to_chat_completions_model():
    assert MODEL_ALIASES.resolve(
        "deepseek-v4.1-flash-free", provider="opencode-go"
    ) == "deepseek-v4.1-flash-free"
    rows = {row["model"]: row for row in route_table()}
    assert rows["deepseek-v4.1-flash"]["provider"] == "opencode-go"
    assert rows["deepseek-v4.1-flash"]["provider_model_id"] == "deepseek-v4.1-flash"


def test_active_route_validation_rejects_other_providers():
    with pytest.raises(ValueError, match="not active provider"):
        MODEL_ALIASES.validate_active_routes(
            [ModelRoute("broken", "deepseek-v4.1-flash-free", "test")],
            provider="openrouter",
        )

    disabled = ModelAlias(
        internal_alias="disabled-model",
        provider="opencode-go",
        provider_model_id="disabled-model",
        enabled=False,
        context_window=1,
        input_cost=Decimal("0"),
        output_cost=Decimal("0"),
        supported_capabilities=frozenset({"text"}),
    )
    registry = ModelAliasRegistry([disabled])
    with pytest.raises(ValueError, match="is disabled"):
        registry.validate_active_routes(
            [ModelRoute("disabled", "disabled-model", "test")],
            provider="opencode-go",
        )


def test_opencode_go_completion_uses_chat_completions_endpoint():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert request.url == "https://opencode.test/zen/go/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-secret"
        assert request.headers["x-opencode-session"] == "cavaai-prod"
        assert payload["model"] == "deepseek-v4.1-flash"
        return httpx.Response(
            200,
            json={
                "id": "opencode-request",
                "model": "deepseek-v4.1-flash-free",
                "choices": [
                    {"message": {"content": "ok"}, "finish_reason": "stop"}
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_llm_provider(
                Settings(
                    _env_file=None,
                    opencode_go_api_key="test-secret",
                    opencode_go_base_url="https://opencode.test/zen/go/v1",
                ),
                client=client,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")], task="chat")
            )

    assert run(scenario()).text == "ok"


def test_openai_compatible_provider_rejects_missing_usage():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "deepseek-v4-flash",
                "choices": [
                    {"message": {"content": "ok"}, "finish_reason": "stop"}
                ],
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="test-secret",
                base_url="https://opencode.test/zen/go/v1",
                default_model="deepseek-v4-flash",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")])
            )

    with pytest.raises(ProviderResponseError, match="missing token usage"):
        run(scenario())


def test_openai_compatible_provider_rejects_incomplete_usage():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "deepseek-v4-flash",
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {"completion_tokens": 1},
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="test-secret",
                base_url="https://opencode.test/zen/go/v1",
                default_model="deepseek-v4-flash",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
            )
            return await provider.complete(LLMRequest(messages=[Message("user", "Extract")]))

    with pytest.raises(ProviderResponseError, match="invalid prompt token usage"):
        run(scenario())


def test_openai_compatible_provider_caps_requested_max_tokens():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["max_tokens"] == 8
        return httpx.Response(
            200,
            json={
                "model": "deepseek-v4-flash",
                "choices": [
                    {"message": {"content": "ok"}, "finish_reason": "stop"}
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="test-secret",
                base_url="https://opencode.test/zen/go/v1",
                default_model="deepseek-v4-flash",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
                max_output_tokens=8,
            )
            return await provider.complete(
                LLMRequest(
                    messages=[Message("user", "Extract")],
                    max_tokens=1_000_000,
                )
            )

    assert run(scenario()).text == "ok"




def test_fallback_model_recovers_when_primary_model_fails():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload["model"])
        if payload["model"] == "space-bunny-free":
            return httpx.Response(403, json={"error": "Model access is disabled"})
        return httpx.Response(
            200,
            json={
                "id": "fallback-request",
                "model": payload["model"],
                "choices": [
                    {"message": {"content": "ok"}, "finish_reason": "stop"}
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="test-secret",
                base_url="https://opencode.test/zen/v1",
                default_model="space-bunny-free",
                fallback_model="muse-spark-1.3-contributor-free",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")])
            )

    assert run(scenario()).text == "ok"
    assert calls == ["space-bunny-free", "muse-spark-1.3-contributor-free"]


def _ok_response(model: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "opencode-request",
            "model": model,
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 1,
                "completion_tokens": 1,
                "total_tokens": 2,
            },
        },
    )


def test_reasoning_effort_goes_to_allowlisted_model_only():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(payload)
        if payload["model"] == "deepseek-v4.1-flash":
            return httpx.Response(500, json={"error": "boom"})
        return _ok_response(payload["model"])

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_llm_provider(
                Settings(
                    _env_file=None,
                    opencode_go_api_key="test-secret",
                    opencode_go_base_url="https://opencode.test/zen/go/v1",
                    opencode_go_fallback_model="muse-spark-1.3-contributor-free",
                ),
                client=client,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")], task="chat")
            )

    assert run(scenario()).text == "ok"
    assert seen[0]["model"] == "deepseek-v4.1-flash"
    assert seen[0]["reasoning_effort"] == "low"
    # El fallback (muse-spark) no esta en la lista por defecto y no debe
    # recibir el parametro.
    assert seen[-1]["model"] == "muse-spark-1.3-contributor-free"
    assert "reasoning_effort" not in seen[-1]


def test_reasoning_effort_is_omitted_when_disabled():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _ok_response("space-bunny-free")

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_llm_provider(
                Settings(
                    _env_file=None,
                    opencode_go_api_key="test-secret",
                    opencode_go_base_url="https://opencode.test/zen/go/v1",
                    opencode_go_reasoning_effort="",
                ),
                client=client,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")], task="chat")
            )

    assert run(scenario()).text == "ok"
    assert "reasoning_effort" not in seen[0]


def test_reasoning_effort_models_list_is_configurable():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _ok_response(seen[-1]["model"])

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_llm_provider(
                Settings(
                    _env_file=None,
                    opencode_go_api_key="test-secret",
                    opencode_go_base_url="https://opencode.test/zen/go/v1",
                    opencode_go_reasoning_effort="high",
                    opencode_go_reasoning_effort_models="otro-modelo, deepseek-v4.1-flash ",
                ),
                client=client,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")], task="chat")
            )

    assert run(scenario()).text == "ok"
    assert seen[0]["reasoning_effort"] == "high"


def test_fallback_is_skipped_when_it_matches_the_resolved_model():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return httpx.Response(403, json={"error": "Model access is disabled"})

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="test-secret",
                base_url="https://opencode.test/zen/v1",
                default_model="space-bunny-free",
                fallback_model="space-bunny-free",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")])
            )

    with pytest.raises(ProviderHTTPError):
        run(scenario())
    assert calls == ["space-bunny-free"]


def test_fallback_error_propagates_when_fallback_also_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": "Model access is disabled"})

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="test-secret",
                base_url="https://opencode.test/zen/v1",
                default_model="space-bunny-free",
                fallback_model="muse-spark-1.3-contributor-free",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")])
            )

    with pytest.raises(ProviderHTTPError):
        run(scenario())


def test_factory_wires_fallback_model_from_settings():
    provider = create_llm_provider(
        Settings(_env_file=None, opencode_go_api_key="test-secret")
    )
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider._fallback_model is None

    provider = create_llm_provider(
        Settings(
            _env_file=None,
            opencode_go_api_key="test-secret",
            opencode_go_fallback_model="muse-spark-1.3-contributor-free",
        )
    )
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider._fallback_model == "muse-spark-1.3-contributor-free"


def test_structured_output_uses_openai_compatible_contract():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["model"] == "deepseek-v4-flash"
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={
                "id": "structured-request",
                "model": payload["model"],
                "choices": [
                    {
                        "message": {"content": '{"material": true}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="test-secret",
                base_url="https://opencode.test/zen/go/v1",
                default_model="deepseek-v4-flash",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
            )
            return await provider.generate_json(
                LLMRequest(messages=[Message("user", "Classify")])
            )

    assert run(scenario()) == {"material": True}


def test_settings_and_errors_never_include_api_keys():
    settings = Settings(_env_file=None, opencode_go_api_key="opencode-secret")
    assert "opencode-secret" not in repr(settings)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "rejected"})

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleProvider(
                api_key="never-leak-this",
                base_url="https://opencode.test/zen/go/v1",
                default_model="deepseek-v4-flash",
                provider_name="opencode-go",
                client=client,
                max_retries=0,
            )
            with pytest.raises(ProviderHTTPError) as exc_info:
                await provider.complete(LLMRequest(messages=[Message("user", "Hello")]))
            return str(exc_info.value)

    assert "never-leak-this" not in run(scenario())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"direct": true}', {"direct": True}),
        ('Before\n```json\n{"fenced": [1, 2]}\n```\nAfter', {"fenced": [1, 2]}),
        ('Explanation first. [{"value": 1}] trailing text', [{"value": 1}]),
    ],
)
def test_parse_json_response_handles_common_model_wrappers(text, expected):
    assert parse_json_response(text) == expected


def test_request_reasoning_effort_overrides_provider_default():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return _ok_response("deepseek-v4.1-flash")

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_llm_provider(
                Settings(
                    _env_file=None,
                    opencode_go_api_key="test-secret",
                    opencode_go_base_url="https://opencode.test/zen/go/v1",
                ),
                client=client,
            )
            return await provider.complete(
                LLMRequest(
                    messages=[Message("user", "Extract")],
                    task="deep_thesis",
                    reasoning_effort="none",
                )
            )

    run(scenario())
    # El override de la request gana al default "high" del proveedor.
    assert seen[0]["reasoning_effort"] == "none"


def test_request_reasoning_effort_respects_model_allowlist():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(payload)
        if payload["model"] == "deepseek-v4.1-flash":
            return httpx.Response(500, json={"error": "boom"})
        return _ok_response(payload["model"])

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_llm_provider(
                Settings(
                    _env_file=None,
                    opencode_go_api_key="test-secret",
                    opencode_go_base_url="https://opencode.test/zen/go/v1",
                    opencode_go_fallback_model="muse-spark-1.3-contributor-free",
                ),
                client=client,
            )
            return await provider.complete(
                LLMRequest(
                    messages=[Message("user", "Extract")],
                    task="deep_thesis",
                    reasoning_effort="none",
                )
            )

    run(scenario())
    assert seen[0]["reasoning_effort"] == "none"
    # El fallback (fuera de la lista) no recibe el parametro ni por override.
    assert "reasoning_effort" not in seen[-1]


def test_reasoning_tokens_are_captured_from_completion_details():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "opencode-request",
                "model": "deepseek-v4.1-flash",
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "completion_tokens_details": {"reasoning_tokens": 7},
                },
            },
        )

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = create_llm_provider(
                Settings(
                    _env_file=None,
                    opencode_go_api_key="test-secret",
                    opencode_go_base_url="https://opencode.test/zen/go/v1",
                ),
                client=client,
            )
            return await provider.complete(
                LLMRequest(messages=[Message("user", "Extract")], task="chat")
            )

    response = run(scenario())
    assert response.usage.reasoning_tokens == 7
    assert response.usage.output_tokens == 20


def test_reasoning_effort_request_validation():
    import pytest

    with pytest.raises(ValueError):
        LLMRequest(messages=[Message("user", "x")], reasoning_effort="  ")

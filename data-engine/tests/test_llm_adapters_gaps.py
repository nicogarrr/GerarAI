"""Ramas sin cubrir de app/llm/adapters.py: parseo de bloques, avisos, errores de envelope."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.llm import LLMRequest, LLMResponseCache, Message
from app.llm.adapters import (
    DisabledProvider,
    OpenAICompatibleProvider,
    _join_text_blocks,
    _warning_text,
    parse_tool_calls,
)
from app.llm.errors import ProviderEmptyResponseError, ProviderResponseError


def _provider(body, **kw) -> OpenAICompatibleProvider:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=body)

    provider = OpenAICompatibleProvider(
        api_key="secret-k",
        base_url="https://example.test/v1",
        default_model="m",
        provider_name="p",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        max_retries=0,
        **kw,
    )
    provider.seen = seen  # type: ignore[attr-defined]
    return provider


def _body(content="hola", usage=None, **msg):
    usage = {"prompt_tokens": 3, "completion_tokens": 2} if usage is None else usage
    return {"choices": [{"message": {"content": content, **msg}}], "usage": usage}


def _req(**kw) -> LLMRequest:
    return LLMRequest(messages=[Message("user", "pregunta")], **kw)


def test_join_text_blocks_variants():
    assert _join_text_blocks("texto") == "texto"
    assert _join_text_blocks([{"text": "a"}, {"text": 5}, "x", {"text": "b"}]) == "ab"
    assert _join_text_blocks(None) == ""
    assert _join_text_blocks(42) == ""


def test_warning_text_variants():
    assert _warning_text("  aviso ", "w") == ["w:aviso"]
    assert _warning_text("   ", "w") == []
    assert _warning_text(["a", " ", {"message": "m"}, {"code": "c"}, {"type": "t"}, {"x": 1}, 7], "w") == [
        "w:a", "w:m", "w:c", "w:t",
    ]
    assert _warning_text({"message": "dict"}, "w") == ["w:dict"]
    assert _warning_text({"code": "cod"}, "w") == ["w:cod"]
    assert _warning_text({"message": ""}, "w") == []
    assert _warning_text(3, "w") == []


def test_tool_call_arguments_variants():
    def call(arguments):
        return [{"id": "1", "function": {"name": "f", "arguments": arguments}}]

    assert parse_tool_calls(call({"a": 1}))[0].arguments == {"a": 1}
    assert parse_tool_calls(call(None))[0].arguments == {}
    assert parse_tool_calls(call("  "))[0].arguments == {}
    assert parse_tool_calls(call('{"a": 2}'))[0].arguments == {"a": 2}
    with pytest.raises(ProviderResponseError, match="invalid JSON"):
        parse_tool_calls(call("{no json"))
    with pytest.raises(ProviderResponseError, match="non-object"):
        parse_tool_calls(call("[1]"))
    with pytest.raises(ProviderResponseError, match="unsupported arguments"):
        parse_tool_calls(call(5))


def test_disabled_provider_repr_and_refusal():
    provider = DisabledProvider("motivo-x")
    assert "motivo-x" in repr(provider)
    from app.llm.errors import ProviderDisabledError

    with pytest.raises(ProviderDisabledError, match="motivo-x"):
        asyncio.run(provider.complete(_req()))


def test_constructor_validation():
    kw = {"default_model": "m"}
    with pytest.raises(ValueError, match="api_key"):
        OpenAICompatibleProvider(api_key="", base_url="https://x.test", **kw)
    with pytest.raises(ValueError, match="HTTP"):
        OpenAICompatibleProvider(api_key="k", base_url="ftp://x.test", **kw)
    with pytest.raises(ValueError, match="max_output_tokens"):
        OpenAICompatibleProvider(api_key="k", base_url="https://x.test", max_output_tokens=0, **kw)


def test_repr_does_not_expose_the_api_key():
    text = repr(_provider(_body()))
    assert "secret-k" not in text and "example.test" in text


def test_missing_assistant_message_and_empty_message():
    with pytest.raises(ProviderResponseError, match="no assistant message"):
        asyncio.run(_provider({"choices": []}).complete(_req()))
    with pytest.raises(ProviderEmptyResponseError):
        asyncio.run(_provider(_body(content="")).complete(_req()))


def test_usage_errors():
    with pytest.raises(ProviderResponseError, match="missing token usage"):
        asyncio.run(_provider({"choices": [{"message": {"content": "x"}}]}).complete(_req()))
    with pytest.raises(ProviderResponseError, match="prompt token"):
        asyncio.run(_provider(_body(usage={"prompt_tokens": -1, "completion_tokens": 1})).complete(_req()))
    with pytest.raises(ProviderResponseError, match="completion token"):
        asyncio.run(_provider(_body(usage={"prompt_tokens": 1, "completion_tokens": "x"})).complete(_req()))


def test_strip_response_format_appends_contract_and_unwraps_fenced_json():
    from app.llm import ResponseFormat

    provider = _provider(_body(content='```json\n{"a": 1}\n```'), strip_response_format=True)
    request = LLMRequest(
        messages=[Message("user", "dame json"), Message("assistant", "ok")],
        response_format=ResponseFormat.json_schema({"type": "object"}),
    )
    response = asyncio.run(provider.complete(request))
    assert response.message.content == '{"a": 1}'
    payload = provider.seen[0]  # type: ignore[attr-defined]
    assert "response_format" not in payload
    # El ultimo mensaje no era de usuario: se anade uno nuevo con el contrato.
    assert payload["messages"][-1]["role"] == "user"
    assert "esquema JSON" in payload["messages"][-1]["content"]


def test_evict_cached_uses_the_response_cache():
    class _Cache(LLMResponseCache):
        def __init__(self):
            super().__init__(namespace="t")
            self.evicted: list[str] = []

        async def evict(self, key):
            self.evicted.append(key)

    cache = _Cache()
    provider = _provider(_body(), response_cache=cache)

    class _R:
        cache_key = "abc"

    asyncio.run(provider.evict_cached(_R()))
    asyncio.run(provider.evict_cached(object()))
    assert cache.evicted == ["abc"]

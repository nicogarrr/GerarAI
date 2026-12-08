"""Proveedor BYOK de Anthropic (Claude): adaptador nativo de la Messages API.

La capa de compatibilidad OpenAI de Anthropic se declara no orientada a
produccion por la propia Anthropic: el adaptador habla /v1/messages con
x-api-key + anthropic-version. Sin tool calling (fail closed).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.llm.adapters import (
    ANTHROPIC_API_VERSION,
    AnthropicMessagesProvider,
)
from app.llm.base import LLMRequest
from app.llm.contracts import Message, ResponseFormat, ToolDefinition
from app.llm.errors import (
    ProviderDisabledError,
    ProviderEmptyResponseError,
    ProviderResponseError,
)


class _Router:
    def __init__(self, model: str):
        self._model = model

    def resolve(self, request: LLMRequest) -> str:
        return self._model


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class _FakeClient:
    """Cliente httpx falso: graba la llamada y devuelve el sobre dado."""

    def __init__(self, payload: dict):
        self._payload = payload
        self.calls: list[dict] = []

    async def post(self, url, *, headers=None, json=None, timeout=None, **kw):  # noqa: A002
        self.calls.append({"url": url, "headers": headers or {}, "payload": json})
        return _FakeResponse(self._payload)


OK_BODY = {
    "id": "msg_01",
    "model": "claude-haiku-5-5",
    "content": [{"type": "text", "text": "Hola"}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 10, "output_tokens": 4},
}


def _provider(client, **overrides) -> AnthropicMessagesProvider:
    kwargs = {
        "api_key": "sk-ant-tenant-key",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-haiku-5-5",
        "provider_name": "anthropic",
        "client": client,
        "max_retries": 0,
    }
    kwargs.update(overrides)
    provider = AnthropicMessagesProvider(**kwargs)
    provider.model_router = _Router(overrides.get("default_model", "claude-haiku-5-5"))
    return provider


def _request(messages, **overrides) -> LLMRequest:
    base = {"messages": messages, "task": "chat"}
    base.update(overrides)
    return LLMRequest(**base)


def _complete(provider, request):
    return asyncio.run(provider.complete(request))


def test_envelope_messages_api_con_system_y_max_tokens_obligatorio():
    client = _FakeClient(OK_BODY)
    provider = _provider(client)
    response = _complete(
        provider,
        _request([Message("system", "Eres serio."), Message("user", "Hola")]),
    )
    call = client.calls[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    payload = call["payload"]
    assert payload["model"] == "claude-haiku-5-5"
    assert payload["system"] == "Eres serio."
    assert payload["messages"] == [{"role": "user", "content": "Hola"}]
    assert payload["max_tokens"] > 0  # obligatorio en la Messages API
    assert response.text == "Hola"
    assert response.usage.input_tokens == 10
    assert response.usage.output_tokens == 4
    assert response.degraded is False
    assert response.finish_reason == "end_turn"


def test_auth_es_x_api_key_y_version_nunca_bearer():
    client = _FakeClient(OK_BODY)
    provider = _provider(client)
    _complete(provider, _request([Message("user", "Hola")]))
    headers = client.calls[0]["headers"]
    assert headers["x-api-key"] == "sk-ant-tenant-key"
    assert headers["anthropic-version"] == ANTHROPIC_API_VERSION
    assert "Authorization" not in headers
    # Y la clave no viaja en la URL ni en el sobre.
    assert "sk-ant" not in client.calls[0]["url"]
    assert "sk-ant" not in json.dumps(client.calls[0]["payload"])


def test_turnos_consecutivos_se_fusionan():
    client = _FakeClient(OK_BODY)
    provider = _provider(client)
    _complete(
        provider,
        _request(
            [
                Message("user", "Primera."),
                Message("user", "Segunda."),
                Message("assistant", "Respuesta."),
                Message("user", "Tercera."),
            ]
        ),
    )
    messages = client.calls[0]["payload"]["messages"]
    assert messages == [
        {"role": "user", "content": "Primera.\n\nSegunda."},
        {"role": "assistant", "content": "Respuesta."},
        {"role": "user", "content": "Tercera."},
    ]


def test_contrato_json_viaja_en_el_prompt_y_se_desenvuelve():
    body = {
        **OK_BODY,
        "content": [{"type": "text", "text": '```json\n{"a": 1}\n```'}],
    }
    client = _FakeClient(body)
    provider = _provider(client)
    response = _complete(
        provider,
        _request(
            [Message("user", "Dame el analisis")],
            response_format=ResponseFormat.json_object(),
        ),
    )
    sent = client.calls[0]["payload"]
    assert "response_format" not in sent  # la Messages API no lo tiene
    # El contrato viaja en el ultimo mensaje de usuario (sin el, un modelo
    # prosaico responderia texto libre y los validadores fallarian).
    assert "objeto JSON valido" in sent["messages"][-1]["content"]
    assert json.loads(response.text) == {"a": 1}


def test_tools_se_rechazan_en_claro_nunca_se_sueltan():
    client = _FakeClient(OK_BODY)
    provider = _provider(client)
    tool = ToolDefinition(name="buscar", description="d", parameters={})
    with pytest.raises(ProviderDisabledError):
        _complete(provider, _request([Message("user", "Hola")], tools=[tool]))
    assert client.calls == []  # no hubo llamada de red


def test_truncado_max_tokens_marca_degradado():
    body = {**OK_BODY, "stop_reason": "max_tokens"}
    client = _FakeClient(body)
    provider = _provider(client)
    response = _complete(provider, _request([Message("user", "Hola")]))
    assert response.finish_reason == "max_tokens"
    assert response.degraded is True


def test_respuesta_sin_bloques_o_vacia_es_error_honesto():
    client = _FakeClient({"usage": {"input_tokens": 1, "output_tokens": 1}})
    provider = _provider(client)
    with pytest.raises(ProviderResponseError):
        _complete(provider, _request([Message("user", "Hola")]))

    client2 = _FakeClient({**OK_BODY, "content": []})
    provider2 = _provider(client2)
    with pytest.raises(ProviderEmptyResponseError):
        _complete(provider2, _request([Message("user", "Hola")]))


def test_usage_invalido_es_error_honesto():
    body = {**OK_BODY, "usage": {"input_tokens": -3, "output_tokens": 1}}
    client = _FakeClient(body)
    provider = _provider(client)
    with pytest.raises(ProviderResponseError):
        _complete(provider, _request([Message("user", "Hola")]))


def test_capabilities_declaradas_sin_tools_ni_reasoning():
    assert "text" in AnthropicMessagesProvider.supported_capabilities
    assert "structured_output" in AnthropicMessagesProvider.supported_capabilities
    assert "tool_calling" not in AnthropicMessagesProvider.supported_capabilities
    assert "reasoning" not in AnthropicMessagesProvider.supported_capabilities


def test_catalogo_anthropic_url_oficial_cerrada():
    from app.llm.tenant_config import PROVIDER_CATALOG, models_endpoint, validate_base_url

    spec = PROVIDER_CATALOG["anthropic"]
    assert spec.base_url == "https://api.anthropic.com/v1"
    assert spec.default_model == "claude-haiku-5-5"
    # Un proveedor de catalogo ignora cualquier base_url alternativa: siempre
    # la oficial (una URL ajena podria cobrar como otro o capturar la clave).
    assert validate_base_url("anthropic", "https://evil.example.com/v1") == spec.base_url
    assert models_endpoint(spec.base_url) == "https://api.anthropic.com/v1/models"


def test_factory_construye_adaptador_anthropic_para_tenant():
    from app.core.config import Settings
    from app.llm.factory import create_llm_provider
    from app.llm.tenant_config import TenantLLMConfig, tenant_llm_config_scope

    settings = Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret="local-fallback-secret-with-at-least-32-bytes",
    )
    config = TenantLLMConfig(
        provider="anthropic",
        base_url="https://api.anthropic.com/v1",
        model="claude-haiku-5-5",
        api_key="sk-ant-tenant-key",
        api_key_last4="key",
    )
    with tenant_llm_config_scope(config):
        provider = create_llm_provider(settings)
    assert isinstance(provider, AnthropicMessagesProvider)
    assert provider.billing_scope == "tenant"


def test_max_tokens_del_sobre_se_topa_con_el_tope_del_proveedor():
    client = _FakeClient(OK_BODY)
    provider = _provider(client, max_output_tokens=100)
    _complete(provider, _request([Message("user", "Hola")], max_tokens=999999))
    assert client.calls[0]["payload"]["max_tokens"] == 100


def test_temperatura_nunca_viaja_en_el_sobre():
    # Desde anthropic-version 2026-10-21 la Messages API devuelve 400 si
    # aparecen temperature/top_p/top_k (docs oficiales de versioning): el
    # adaptador nunca los envia, aunque el llamador los pida.
    client = _FakeClient(OK_BODY)
    provider = _provider(client)
    _complete(provider, _request([Message("user", "Hola")], temperature=0.3))
    payload = client.calls[0]["payload"]
    assert "temperature" not in payload
    assert "top_p" not in payload
    assert "top_k" not in payload


def test_extra_headers_nunca_pisan_la_auth_real():
    client = _FakeClient(OK_BODY)
    provider = _provider(
        client,
        extra_headers={"x-api-key": "sk-ant-falsa", "anthropic-version": "1999-01-01"},
    )
    _complete(provider, _request([Message("user", "Hola")]))
    headers = client.calls[0]["headers"]
    assert headers["x-api-key"] == "sk-ant-tenant-key"
    assert headers["anthropic-version"] == ANTHROPIC_API_VERSION


def test_usage_recoge_tokens_de_cache_de_anthropic():
    body = dict(OK_BODY)
    body["usage"] = {
        "input_tokens": 10,
        "output_tokens": 4,
        "cache_creation_input_tokens": 7,
        "cache_read_input_tokens": 3,
    }
    client = _FakeClient(body)
    response = _complete(_provider(client), _request([Message("user", "Hola")]))
    assert response.usage.cache_write_tokens == 7
    assert response.usage.cache_read_tokens == 3


def test_log_de_error_http_incluye_el_modelo_y_nunca_la_clave(caplog):
    import logging

    class _ErrResponse:
        status_code = 400
        text = '{"error": {"message": "bad request"}}'

        def json(self):
            return {"error": {"message": "bad request"}}

    class _ErrClient:
        async def post(self, url, *, headers=None, json=None, timeout=None, **kw):  # noqa: A002
            return _ErrResponse()

    provider = _provider(_ErrClient())
    with caplog.at_level(logging.WARNING, logger="app.llm.base"):
        with pytest.raises(Exception):
            _complete(provider, _request([Message("user", "Hola")]))
    messages = [record.getMessage() for record in caplog.records]
    assert any("claude-haiku-5-5" in m and "HTTP 400" in m for m in messages)
    assert all("sk-ant-tenant-key" not in m for m in messages)


def test_factory_construye_adaptador_anthropic_con_cache_de_respuestas():
    from app.core.config import Settings
    from app.llm.factory import create_llm_provider
    from app.llm.tenant_config import TenantLLMConfig, tenant_llm_config_scope

    settings = Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret="local-fallback-secret-with-at-least-32-bytes",
    )
    config = TenantLLMConfig(
        provider="anthropic",
        base_url="https://api.anthropic.com/v1",
        model="claude-haiku-5-5",
        api_key="sk-ant-tenant-key",
        api_key_last4="key",
    )
    with tenant_llm_config_scope(config):
        provider = create_llm_provider(settings)
    assert isinstance(provider, AnthropicMessagesProvider)
    assert provider._response_cache is not None


def test_cache_compartida_aisla_tenants_por_comportamiento():
    from app.llm.response_cache import LLMResponseCache
    from tests.test_response_cache import FakeRedis

    redis = FakeRedis()
    cache = LLMResponseCache(namespace="test-aislamiento", redis_factory=lambda: redis)
    client_a = _FakeClient(OK_BODY)
    provider_a = _provider(client_a, api_key="sk-ant-tenant-A", response_cache=cache)
    _complete(provider_a, _request([Message("user", "Hola")], metadata={"tenant_id": "tenant-A"}))
    assert len(client_a.calls) == 1
    # Mismo tenant y mismo sobre: se sirve de la cache, sin segunda llamada.
    _complete(provider_a, _request([Message("user", "Hola")], metadata={"tenant_id": "tenant-A"}))
    assert len(client_a.calls) == 1
    # Otro tenant con la MISMA cache y el MISMO sobre: nunca recibe la
    # respuesta pagada por el primero; hace su propia llamada.
    client_b = _FakeClient(OK_BODY)
    provider_b = _provider(client_b, api_key="sk-ant-tenant-B", response_cache=cache)
    _complete(provider_b, _request([Message("user", "Hola")], metadata={"tenant_id": "tenant-B"}))
    assert len(client_b.calls) == 1

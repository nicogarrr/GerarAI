"""Sonda BYOK: clasifica sin filtrar la clave ni tocar caché."""

from types import SimpleNamespace
from unittest.mock import patch

from app.services.provider_probe import probe_provider_key


class FakeResponse:
    def __init__(self, status_code, body=None):
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, headers=None, params=None, auth=None):
        self.calls.append((url, headers, params))
        return self.response


def _probe(status, body=None, provider="massive"):
    client = FakeClient(FakeResponse(status, body))
    with patch(
        "app.services.provider_probe.settings_service.stored_api_key",
        return_value="clave-secreta-1234",
    ):
        result = probe_provider_key(SimpleNamespace(), 7, provider, client=client)
    assert "clave-secreta" not in str(result)
    return result, client


def test_probe_ok_uses_bearer_header_not_url():
    result, client = _probe(200)
    assert result == {"provider_id": "massive", "status": "ok"}
    url, headers, params = client.calls[0]
    assert "clave-secreta" not in url
    assert headers["Authorization"] == "Bearer clave-secreta-1234"
    assert not params


def test_probe_classifies_invalid_quota_plan():
    assert _probe(401)[0]["status"] == "invalid"
    assert _probe(429)[0]["status"] == "quota"
    assert _probe(402)[0]["status"] == "plan"
    assert _probe(403)[0]["status"] == "plan"


def test_probe_not_configured_never_calls_provider():
    client = FakeClient(FakeResponse(200))
    with patch(
        "app.services.provider_probe.settings_service.stored_api_key",
        return_value=None,
    ):
        result = probe_provider_key(SimpleNamespace(), 7, "fmp", client=client)
    assert result["status"] == "not_configured"
    assert client.calls == []


def test_probe_eodhd_uses_api_token_query_not_bearer():
    # EODHD autentica con ?api_token=<clave>; con Bearer la sonda daba
    # 401/plan aunque la clave guardada fuera valida.
    result, client = _probe(200, provider="eodhd")
    assert result == {"provider_id": "eodhd", "status": "ok"}
    url, headers, params = client.calls[0]
    assert "Authorization" not in headers
    assert params["api_token"] == "clave-secreta-1234"
    assert params["fmt"] == "json"
    assert url.endswith("/api/user")

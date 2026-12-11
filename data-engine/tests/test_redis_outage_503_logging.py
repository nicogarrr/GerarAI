"""Los 503 fail-closed por Redis caído dejan log estructurado (PR #3089),
y las lecturas seguras degradan en vez de caer (A11, fail-open acotado).

La ráfaga de lecturas de una ficha (una llamada por sección a
``/api/companies/<ticker>/...``) con el Redis de producción caído devolvía
503s que solo se veían en el access log, sin ticker ni causa: no se podía
acotar la avería a una empresa. El parche registra un warning estructurado
por 503 (rate_limit_backend_unavailable, auth_nonce_backend_unavailable,
llm_test y public_feed) con método, ruta, ticker y causa redactada.

Tras el fail-open acotado (A11): una lectura GET estándar con Redis caído
ya no es 503 — degrada al contador local por proceso y deja un warning
``rate_limit_degraded_local`` (nonce: ``nonce_backend_degraded_fail_open``).
El fail-closed se mantiene donde Redis protege la corrección: escrituras,
lecturas "expensive" (LLM / fan-out externo), el test de LLM y el feed
público siguen devolviendo 503.

Cobertura de este fichero:
1. ráfaga de 6 lecturas de la ficha de AMZN con Redis caído en producción:
   seis 200 degradados y seis eventos ``rate_limit_degraded_local``;
2. la misma ráfaga por POST sigue siendo seis 503 fail-closed;
3. una lectura GET "expensive" con Redis caído sigue siendo 503;
4. el nonce de auth en GET degrada (200 + ``nonce_backend_degraded_fail_open``)
   y en POST sigue siendo 503 + auth_nonce_backend_unavailable;
5. sin avería: 200 y ningún warning;
6. un DSN con credenciales en la causa llega al log con REDACTED;
7. tests directos de exc_summary y ticker_from_path;
8. el fail-closed no cambia: mismo status y mismo detail que antes del log.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import app.core.rate_limit as rate_limit_module
from app.core import auth
from app.core.auth import ResearchPrincipal, get_research_principal
from app.core.config import Settings
from app.core.errors import exc_summary, ticker_from_path
from app.core.rate_limit import (
    RateLimitBackendUnavailable,
    enforce_llm_test_rate_limit,
    enforce_public_ip_rate_limit,
    enforce_rate_limit,
)
from tests.auth_helpers import bound_headers

SECRET = "0123456789abcdef0123456789abcdef"
DEAD_REDIS = "redis://127.0.0.1:6399/15"

# Postgres "fuerte" ficticio para Settings en producción, armado por trozos
# para no parecer una URI con credenciales reales en el diff (mismo criterio
# que tests/test_rate_limit.py).
PROD_TEST_DATABASE_URL = "postgresql:" + "//app_user" + ":" + "not-a-real-secret-fixture" + "@db:5432/app"

# Seis lecturas de la ficha: la página dispara una llamada por sección.
AMZN_SECTIONS = ("overview", "financials", "kpis", "news", "filings", "tesis")

PRODUCTION_OVERRIDES = dict(
    app_env="production",
    # El suite apaga la auth por defecto; un test que afirma "esto es
    # producción" tiene que decirlo explícitamente.
    research_auth_required=True,
    research_auth_secret=SECRET,
    minio_secret_key="production-minio-secret-not-a-default",
    minio_access_key="production-minio-access-not-a-default",
    database_url=PROD_TEST_DATABASE_URL,
)


def _settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        app_env="test",
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=10,
        rate_limit_expensive_requests_per_minute=2,
        # Sin el suelo, estos tests ejercitarían el límite configurado.
        rate_limit_local_request_floor=0,
        redis_url=DEAD_REDIS,
    )
    base.update(overrides)
    return Settings(**base)


def _principal() -> ResearchPrincipal:
    return ResearchPrincipal(user_id="user-a", tenant_external_id="tenant-a")


def _companies_app() -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_research_principal] = _principal

    @app.get("/api/research/chat", dependencies=[Depends(enforce_rate_limit)])
    def research_chat():
        return {"ok": True}

    @app.get("/api/companies/{ticker}/{section}", dependencies=[Depends(enforce_rate_limit)])
    def company_section():
        return {"ok": True}

    @app.post("/api/companies/{ticker}/{section}", dependencies=[Depends(enforce_rate_limit)])
    def company_section_write():
        return {"ok": True}

    @app.get("/api/settings/llm/test", dependencies=[Depends(enforce_llm_test_rate_limit)])
    def llm_test():
        return {"ok": True}

    @app.get("/api/public/feed.ics", dependencies=[Depends(enforce_public_ip_rate_limit)])
    def public_feed():
        return {"ok": True}

    return app


def _auth_app() -> FastAPI:
    app = FastAPI()

    @app.get("/api/companies/{ticker}/{section}")
    def company_section(principal=Depends(auth.get_research_principal)):
        return {"tenant": principal.tenant_external_id}

    @app.post("/api/companies/{ticker}/{section}")
    def company_section_write(principal=Depends(auth.get_research_principal)):
        return {"tenant": principal.tenant_external_id}

    return app


def _production_auth_settings() -> SimpleNamespace:
    """Settings de auth en producción con el Redis de nonces inalcanzable."""
    return SimpleNamespace(
        research_auth_required=True,
        research_auth_secret=SECRET,
        research_auth_max_age_seconds=300,
        research_auth_strict_binding=True,
        is_production=True,
        is_local_environment=False,
        redis_url=DEAD_REDIS,
    )


@pytest.fixture(autouse=True)
def _clear_local_hits():
    rate_limit_module._local_hits.clear()
    yield
    rate_limit_module._local_hits.clear()


def _client(monkeypatch, **overrides) -> TestClient:
    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: _settings(**overrides))
    return TestClient(_companies_app())


def _rate_limit_records(caplog) -> list:
    return [r for r in caplog.records if r.name == "app.core.rate_limit"]


def test_rafaga_amzn_con_redis_caido_seis_200_degradados(monkeypatch, caplog):
    """Seis lecturas de la ficha de AMZN: seis 200 degradados al contador local.

    El fail-open acotado (A11): una lectura GET estandar con Redis caido ya
    no tumba la UI con 503; degrada al contador por proceso y deja un warning
    por peticion para que la averia siga siendo visible.
    """
    client = _client(monkeypatch, **PRODUCTION_OVERRIDES)
    paths = [f"/api/companies/AMZN/{section}" for section in AMZN_SECTIONS]
    with caplog.at_level(logging.WARNING, logger="app.core.rate_limit"):
        responses = [client.get(path) for path in paths]

    assert [r.status_code for r in responses] == [200] * len(paths)
    for response in responses:
        assert response.json() == {"ok": True}
        assert response.headers["X-RateLimit-Limit"] == "10"

    records = _rate_limit_records(caplog)
    assert len(records) == len(paths)
    for record in records:
        message = record.getMessage()
        assert message.startswith("rate_limit_degraded_local ")
        assert "cause=Connection" in message


def test_rafaga_amzn_por_post_con_redis_caido_seis_503(monkeypatch, caplog):
    """La misma rafaga por POST sigue siendo fail-closed: seis 503."""
    client = _client(monkeypatch, **PRODUCTION_OVERRIDES)
    paths = [f"/api/companies/AMZN/{section}" for section in AMZN_SECTIONS]
    with caplog.at_level(logging.WARNING, logger="app.core.rate_limit"):
        responses = [client.post(path) for path in paths]

    assert [r.status_code for r in responses] == [503] * len(paths)
    for response in responses:
        assert response.json() == {"detail": "Rate limit backend unavailable"}

    records = _rate_limit_records(caplog)
    assert len(records) == len(paths)
    for record in records:
        message = record.getMessage()
        assert message.startswith("rate_limit_backend_unavailable ")
        assert "method=POST" in message
        assert "ticker=AMZN" in message
        assert "tier=standard" in message
        assert "cause=Connection" in message


def test_lectura_expensive_con_redis_caido_sigue_503(monkeypatch, caplog):
    """Una lectura GET 'expensive' (LLM / fan-out) sigue fallando cerrado."""
    client = _client(monkeypatch, **PRODUCTION_OVERRIDES)
    with caplog.at_level(logging.WARNING, logger="app.core.rate_limit"):
        response = client.get("/api/research/chat")

    assert response.status_code == 503
    assert response.json() == {"detail": "Rate limit backend unavailable"}
    records = _rate_limit_records(caplog)
    assert len(records) == 1
    message = records[0].getMessage()
    assert message.startswith("rate_limit_backend_unavailable ")
    assert "method=GET" in message
    assert "tier=expensive" in message


def test_nonce_get_con_redis_caido_degrada_y_queda_logueado(monkeypatch, caplog):
    """El nonce en GET con Redis caido: 200 + nonce_backend_degraded_fail_open.

    La firma (tenant/usuario/timestamp/metodo/ruta/body) ya se verifico, asi
    que el replay solo puede volver a leer lo mismo dentro de la ventana.
    """
    monkeypatch.setattr(auth, "get_settings", _production_auth_settings)
    client = TestClient(_auth_app())
    headers = bound_headers(SECRET, "tenant-a", "user-a", method="GET", path="/api/companies/AMZN/overview")
    with caplog.at_level(logging.WARNING, logger="app.core.replay"):
        response = client.get("/api/companies/AMZN/overview", headers=headers)

    assert response.status_code == 200
    assert response.json() == {"tenant": "tenant-a"}
    records = [r for r in caplog.records if r.name == "app.core.replay"]
    assert len(records) == 1
    message = records[0].getMessage()
    assert message.startswith("nonce_backend_degraded_fail_open ")
    assert "cause=Connection" in message


def test_nonce_post_con_redis_caido_sigue_503(monkeypatch, caplog):
    """El nonce en POST con Redis caido: 503 + auth_nonce_backend_unavailable."""
    monkeypatch.setattr(auth, "get_settings", _production_auth_settings)
    client = TestClient(_auth_app())
    headers = bound_headers(SECRET, "tenant-a", "user-a", method="POST", path="/api/companies/AMZN/overview")
    with caplog.at_level(logging.WARNING, logger="app.core.auth"):
        response = client.post("/api/companies/AMZN/overview", headers=headers)

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication backend unavailable"}
    records = [r for r in caplog.records if r.name == "app.core.auth"]
    assert len(records) == 1
    message = records[0].getMessage()
    assert message.startswith("auth_nonce_backend_unavailable ")
    assert "method=POST" in message
    assert "path=/api/companies/AMZN/overview" in message
    assert "ticker=AMZN" in message
    assert "cause=Connection" in message


def test_sin_averia_200_y_sin_ruido_en_logs(monkeypatch, caplog):
    """Sin avería (contador en proceso en local/test): 200 y ningún warning.

    Fuera de producción el rate limiter ni siquiera abre conexión a Redis
    (``use_redis = is_production``), así que la salud de Redis es irrelevante
    aquí y el log debe quedar en silencio.
    """
    client = _client(monkeypatch)
    with caplog.at_level(logging.WARNING):
        responses = [client.get(f"/api/companies/AMZN/{section}") for section in AMZN_SECTIONS]

    assert [r.status_code for r in responses] == [200] * len(AMZN_SECTIONS)
    for response in responses:
        assert response.headers["X-RateLimit-Limit"] == "10"
    assert "backend_unavailable" not in caplog.text
    assert not [r for r in caplog.records if r.name in {"app.core.rate_limit", "app.core.auth"}]


def test_dsn_con_credenciales_en_la_causa_llega_redactado_al_log(monkeypatch, caplog):
    """La excepción de redis/httpx puede llevar el DSN con password: REDACTED."""

    async def _down(*_args, **_kwargs):
        raise RateLimitBackendUnavailable("rate-limit store unreachable") from ConnectionError(
            "Error 111 connecting to redis://default:Sup3rSecretPw@redis.prod.internal:6379/0"
        )

    monkeypatch.setattr(rate_limit_module, "_record_hit", _down)
    client = _client(monkeypatch, **PRODUCTION_OVERRIDES)
    with caplog.at_level(logging.WARNING, logger="app.core.rate_limit"):
        response = client.get("/api/companies/AMZN/overview")

    assert response.status_code == 503
    assert "Sup3rSecretPw" not in response.text
    records = _rate_limit_records(caplog)
    assert len(records) == 1
    message = records[0].getMessage()
    # La forma exacta depende de la capa que enmascara: redact_secrets conserva
    # el usuario (redis://default:REDACTED@) y el filtro de logs enmascara todo
    # el userinfo (redis://[REDACTED]@). Lo fijo es que la password no aparece
    # y el host sigue visible para acotar la avería.
    assert "Sup3rSecretPw" not in message
    assert "REDACTED" in message
    assert "redis.prod.internal:6379" in message
    assert "Sup3rSecretPw" not in caplog.text


def test_llm_test_y_public_feed_tambien_loguean_su_503(monkeypatch, caplog):
    """Cobertura de las otras dos ramas nuevas: llm_test y public_feed."""
    client = _client(monkeypatch, **PRODUCTION_OVERRIDES)
    with caplog.at_level(logging.WARNING, logger="app.core.rate_limit"):
        llm = client.get("/api/settings/llm/test")
        feed = client.get("/api/public/feed.ics")

    assert llm.status_code == 503
    assert llm.json() == {"detail": "Rate limit backend unavailable"}
    assert feed.status_code == 503
    assert feed.json() == {"detail": "Rate limit backend unavailable"}

    messages = [r.getMessage() for r in _rate_limit_records(caplog)]
    llm_messages = [m for m in messages if m.startswith("llm_test_rate_limit_backend_unavailable ")]
    feed_messages = [m for m in messages if m.startswith("public_feed_rate_limit_backend_unavailable ")]
    assert len(llm_messages) == 1
    assert "method=GET" in llm_messages[0]
    assert "path=/api/settings/llm/test" in llm_messages[0]
    assert "cause=Connection" in llm_messages[0]
    assert len(feed_messages) == 1
    assert "method=GET" in feed_messages[0]
    assert "path=/api/public/feed.ics" in feed_messages[0]
    assert "client=" in feed_messages[0]
    assert "cause=Connection" in feed_messages[0]


def test_el_fail_closed_no_cambia_mismo_status_y_detail(monkeypatch):
    """El fail-closed (escrituras) no cambia: status y detail del 503 son los de antes."""
    client = _client(monkeypatch, **PRODUCTION_OVERRIDES)
    response = client.post("/api/companies/AMZN/overview")
    assert response.status_code == 503
    assert response.json() == {"detail": "Rate limit backend unavailable"}
    assert "X-RateLimit-Limit" not in response.headers

    monkeypatch.setattr(auth, "get_settings", _production_auth_settings)
    headers = bound_headers(SECRET, "tenant-a", "user-a", method="POST", path="/api/companies/AMZN/overview")
    auth_response = TestClient(_auth_app()).post("/api/companies/AMZN/overview", headers=headers)
    assert auth_response.status_code == 503
    assert auth_response.json() == {"detail": "Authentication backend unavailable"}


def test_exc_summary_sin_causa_usa_la_propia_excepcion():
    assert exc_summary(ValueError("entrada inválida")) == "ValueError: entrada inválida"


def test_exc_summary_con_causa_resume_la_causa_y_la_redacta():
    try:
        try:
            raise ConnectionError("Error 111 connecting to redis://default:pw-secreta@redis:6379/0")
        except ConnectionError as cause:
            raise RateLimitBackendUnavailable("rate-limit store unreachable") from cause
    except RateLimitBackendUnavailable as exc:
        summary = exc_summary(exc)
    assert summary.startswith("ConnectionError: ")
    assert "pw-secreta" not in summary
    assert "redis://default:REDACTED@redis:6379/0" in summary


def test_exc_summary_redacta_query_params_y_passwords():
    summary = exc_summary(
        RuntimeError("GET https://api.vendor.com/q?apikey=K3YSECRET&format=json falló: password=hunter2")
    )
    assert "K3YSECRET" not in summary
    assert "hunter2" not in summary
    assert "apikey=REDACTED" in summary
    assert "password=REDACTED" in summary


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/api/companies/AMZN", "AMZN"),
        ("/api/companies/AMZN/financials", "AMZN"),
        ("/api/companies/AMZN/kpis/ttm", "AMZN"),
        ("/api/companies/amzn/overview", "amzn"),  # no normaliza: se loguea tal cual
        ("/api/companies/", None),
        ("/api/companies", None),
        ("/api/companies//overview", None),  # ticker vacío no vale
        ("/api/market/quote/AMZN", None),
        ("/health", None),
        ("", None),
    ],
)
def test_ticker_from_path(path, expected):
    assert ticker_from_path(path) == expected

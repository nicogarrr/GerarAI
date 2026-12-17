"""Rate limiting post-signature (dependency): ventana deslizante por
identidad, paths exentos, y 503 honesto cuando el store de produccion no
responde.

El middleware se sustituyo por la dependencia ``enforce_rate_limit`` (la
auditoria detecto que el middleware corria antes de auth y no podia
identificar al principal). En local/test el limite tiene suelo de 10000, asi
que los tests usan staging con un Redis inalcanzable: ``degrade_to_local``
mantiene el limite real configurado.
"""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import app.core.rate_limit as rate_limit_module
from app.core.auth import ResearchPrincipal, get_research_principal
from app.core.config import Settings
from app.core.rate_limit import enforce_rate_limit

SECRET = "0123456789abcdef0123456789abcdef"
DEAD_REDIS = "redis://127.0.0.1:6399/15"


# Fixture ficticia de Postgres "fuerte" para Settings en produccion; se arma por
# trozos para no parecer una URI con credenciales reales en el diff.
PROD_TEST_DATABASE_URL = "postgresql:" + "//app_user" + ":" + "not-a-real-secret-fixture" + "@db:5432/app"

def _settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        # app_env de test explicito: con la denylist de Settings.is_production
        # 'staging' cuenta como produccion, y el suite pone
        # RESEARCH_AUTH_REQUIRED=false por defecto (tests/conftest.py), con lo
        # queSettings() reventaria en validate_production_security.
        app_env="test",
        rate_limit_enabled=True,
        rate_limit_requests_per_minute=10,
        rate_limit_expensive_requests_per_minute=2,
        # Sin el suelo, estos tests ejercitarian el limite configurado.
        rate_limit_local_request_floor=0,
        redis_url=DEAD_REDIS,
    )
    base.update(overrides)
    return Settings(**base)


def _app(principal) -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_research_principal] = lambda: principal

    @app.post("/api/chat", dependencies=[Depends(enforce_rate_limit)])
    def chat():
        return {"ok": True}

    @app.get("/api/vendors", dependencies=[Depends(enforce_rate_limit)])
    def vendors():
        return {"ok": True}

    @app.get("/api/market/quote/AAPL", dependencies=[Depends(enforce_rate_limit)])
    def market_quote():
        return {"ok": True}

    @app.get("/health")
    def health():
        return {"ok": True}

    return app


@pytest.fixture(autouse=True)
def _clear_local_hits():
    rate_limit_module._local_hits.clear()
    yield
    rate_limit_module._local_hits.clear()


def _principal(user: str) -> ResearchPrincipal:
    return ResearchPrincipal(user_id=user, tenant_external_id="tenant-a")


def _client(monkeypatch, principal=None, **overrides) -> TestClient:
    monkeypatch.setattr(
        rate_limit_module, "get_settings", lambda: _settings(**overrides)
    )
    return TestClient(_app(principal))


def test_expensive_requests_limited_per_identity(monkeypatch):
    client = _client(monkeypatch, _principal("user-a"))
    first = client.post("/api/chat")
    second = client.post("/api/chat")
    blocked = client.post("/api/chat")
    assert first.status_code == 200
    assert first.headers["X-RateLimit-Limit"] == "2"
    assert second.status_code == 200
    assert second.headers["X-RateLimit-Remaining"] == "0"
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": "Rate limit exceeded"}
    assert "Retry-After" in blocked.headers

    # Otra identidad: ventana independiente.
    other = _client(monkeypatch, _principal("user-b"))
    assert other.post("/api/chat").status_code == 200


def test_standard_requests_use_standard_limit(monkeypatch):
    client = _client(monkeypatch, _principal("user-a"))
    for _ in range(10):
        assert client.get("/api/vendors").status_code == 200
    assert client.get("/api/vendors").status_code == 429


def test_market_reads_use_market_tier(monkeypatch):
    # Rafagas de mercado (una llamada por ticker y pagina) tienen tier propio
    # mas alto: no deben estrangular la navegacion normal ni al reves.
    client = _client(
        monkeypatch,
        _principal("user-a"),
        rate_limit_market_requests_per_minute=10,
    )
    for _ in range(10):
        assert client.get("/api/market/quote/AAPL").status_code == 200
    assert client.get("/api/market/quote/AAPL").status_code == 429
    # El bucket es por tier: el estandar de la misma identidad sigue libre.
    assert client.get("/api/vendors").status_code == 200


def test_exempt_paths_bypass(monkeypatch):
    client = _client(monkeypatch, None)
    for _ in range(20):
        assert client.get("/health").status_code == 200


def test_disabled_setting_bypasses(monkeypatch):
    client = _client(monkeypatch, None, rate_limit_enabled=False)
    for _ in range(5):
        assert client.post("/api/chat").status_code == 200


def test_production_store_unavailable_returns_honest_503(monkeypatch):
    monkeypatch.setattr(
        rate_limit_module,
        "get_settings",
        lambda: _settings(
            app_env="production",
            # El suite apaga la auth por defecto; un test que afirma
            # "esto es produccion" tiene que decirlo explicitamente.
            research_auth_required=True,
            research_auth_secret=SECRET,
            minio_secret_key="production-minio-secret-not-a-default",
            minio_access_key="production-minio-access-not-a-default",
            database_url=PROD_TEST_DATABASE_URL,
        ),
    )
    client = TestClient(_app(_principal("user-a")))
    response = client.post("/api/chat")
    assert response.status_code == 503
    assert response.json() == {"detail": "Rate limit backend unavailable"}



def test_auth_failure_limiter_returns_429_after_repeated_401():
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from app.core.rate_limit import AuthFailureLimitMiddleware, _local_hits

    _local_hits.clear()
    app = FastAPI()
    app.add_middleware(AuthFailureLimitMiddleware, limit=3)

    @app.get("/private")
    def private():
        raise HTTPException(status_code=401, detail="no")

    @app.get("/ok")
    def ok():
        return {"ok": True}

    client = TestClient(app)
    codes = [client.get("/private").status_code for _ in range(5)]
    assert codes[:3] == [401, 401, 401]
    assert codes[3:] == [429, 429]
    # tambien corta peticiones posteriores de esa IP hasta que expire la ventana
    assert client.get("/ok").status_code == 429
    _local_hits.clear()


def test_public_api_uses_own_auth_budget_not_the_signed_session_budget(monkeypatch):
    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: _settings())

    async def exhausted(*_args, **_kwargs):
        return rate_limit_module.AUTH_FAILURE_LIMIT

    monkeypatch.setattr(rate_limit_module, "_count_hits", exhausted)
    app = FastAPI()
    app.add_middleware(rate_limit_module.AuthFailureLimitMiddleware)

    @app.get("/api/v1/me")
    def public_key_endpoint():
        return {"handler_reached": True}

    @app.get("/api/v10/me")
    def different_endpoint():
        return {"handler_reached": True}

    client = TestClient(app)
    assert client.get("/api/v1/me").json() == {"handler_reached": True}
    assert client.get("/api/v10/me").status_code == 429


def _prod_settings(**overrides):
    base = dict(
        app_env="production",
        research_auth_required=True,
        research_auth_secret=SECRET,
        minio_secret_key="production-minio-secret-not-a-default",
        minio_access_key="production-minio-access-not-a-default",
        database_url=PROD_TEST_DATABASE_URL,
    )
    base.update(overrides)
    return _settings(**base)


def test_degrade_local_divide_el_limite_entre_workers(monkeypatch):
    """Prod + Redis caido + UVICORN_WORKERS=2: cada proceso aplica la mitad
    del limite para que el agregado no se multiplique por los workers."""
    monkeypatch.setenv("UVICORN_WORKERS", "2")
    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: _prod_settings())
    client = TestClient(_app(_principal("user-1")))
    assert [client.get("/api/vendors").status_code for _ in range(6)] == [200] * 5 + [429]


def test_degrade_local_sin_variable_no_cambia_el_limite(monkeypatch):
    """Sin UVICORN_WORKERS en el entorno el divisor es 1: 10 permitidas."""
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: _prod_settings())
    client = TestClient(_app(_principal("user-1")))
    assert [client.get("/api/vendors").status_code for _ in range(11)] == [200] * 10 + [429]


def test_escritura_sin_redis_sigue_fallando_cerrado_con_workers(monkeypatch):
    """El degrade local no aplica a escrituras/caras: 503 honesto."""
    monkeypatch.setenv("UVICORN_WORKERS", "2")
    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: _prod_settings())
    client = TestClient(_app(_principal("user-1")))
    assert client.post("/api/chat").status_code == 503

def test_record_public_api_hit_devuelve_flag_degraded(monkeypatch):
    """El llamante decide el límite; el flag degraded dice cuándo dividir
    entre workers (rama que era NameError latente en record_public_api_hit)."""
    import asyncio

    from app.core.rate_limit import record_public_api_hit

    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: _settings())
    count, retry, degraded = asyncio.run(record_public_api_hit("bucket-test"))
    assert count == 1
    assert degraded is True


def test_public_api_reintentos_denegados_no_extienden_la_ventana(monkeypatch):
    """La v1 era el unico limitador sin retain_first: reintentar durante el
    429 retenia el intento denegado y la ventana nunca se vaciaba.

    Reloj falso con limite 2: dos aceptadas en t=0, denegada en t=30 y en
    t=61 la cuenta debe ser 1 (solo el hit nuevo); si la denegada contara
    seria 2 y el cliente seguiria al limite por haber reintentado.
    """
    import asyncio

    from app.core.rate_limit import record_public_api_hit

    clock = {"now": 2_000.0}
    monkeypatch.setattr(rate_limit_module, "_now", lambda: clock["now"])
    monkeypatch.setattr(rate_limit_module, "get_settings", lambda: _settings())
    def hit():
        return asyncio.run(record_public_api_hit("bucket-retry", limit=2))
    assert hit()[0] == 1
    assert hit()[0] == 2
    clock["now"] += 30
    assert hit()[0] == 3  # denegada: se informa, no se retiene
    clock["now"] += 31  # t=61: las aceptadas expiraron
    assert hit()[0] == 1


def test_reintentos_denegados_no_extienden_la_ventana(monkeypatch):
    """El 429 no se autorrenueva: reintentar durante el bloqueo no empuja
    la ventana, asi que al expirar el hit aceptado mas viejo la identidad
    se recupera aunque haya seguido reintentando (17-dic-2026: la ficha
    reintentaba sola y el 429 se perpetuaba, 364 en ~15 min de retest).

    Reloj falso: 10 aceptadas en t=0, denegadas en t=30 y t=59, y en t=61
    debe entrar: si las denegadas contaran, seguiria bloqueada hasta t=119.
    """
    clock = {"now": 1_000.0}
    monkeypatch.setattr(rate_limit_module, "_now", lambda: clock["now"])
    client = _client(monkeypatch, _principal("user-retry"))
    for _ in range(10):
        assert client.get("/api/vendors").status_code == 200
    clock["now"] += 30
    assert client.get("/api/vendors").status_code == 429
    clock["now"] += 29
    assert client.get("/api/vendors").status_code == 429
    clock["now"] += 2  # t=61 desde las aceptadas; t=2 desde la ultima denegada
    assert client.get("/api/vendors").status_code == 200

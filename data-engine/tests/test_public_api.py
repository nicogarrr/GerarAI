"""API pública v1: claves hasheadas, scopes, revocación, aislamiento y OpenAPI."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.api_key import ApiKey
from app.models.entities import (
    AuditLog,
    Company,
    Position,
    ProPickCandidate,
    ProPickRun,
    SavedScreen,
    SavedScreenMatch,
    Tenant,
    ThesisVersion,
    ValuationModel,
    ValuationOutput,
    WatchItem,
)
from app.services import public_api as service
from app.services.public_api import PublicApiError

TABLES = [
    Tenant.__table__, Company.__table__, ApiKey.__table__, AuditLog.__table__, WatchItem.__table__,
    SavedScreen.__table__, SavedScreenMatch.__table__, ThesisVersion.__table__,
    ValuationModel.__table__, ValuationOutput.__table__, Position.__table__,
    ProPickRun.__table__, ProPickCandidate.__table__,
]


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=TABLES)
    session = sessionmaker(bind=engine)()
    session.add_all([
        Tenant(id=1, external_id="tenant-uno", name="Uno"),
        Tenant(id=2, external_id="tenant-dos", name="Dos"),
        Company(id=1, ticker="ACME", name="Acme Corp", exchange="NASDAQ",
                currency="USD", sector="Tech", industry="Software",
                company_type="operating", valuation_model="dcf"),
    ])
    session.commit()
    yield session
    session.close()


def _key(db, tenant=1, scopes=None, **kwargs):
    return service.create_key(
        db, tenant_id=tenant, user_id=f"user-{tenant}", name="Test",
        scopes=scopes, **kwargs,
    )


def test_clave_solo_se_guarda_hasheada_y_autentica(db):
    key, plain = _key(db)
    assert plain.startswith("gerar_live_")
    assert key.key_hash == service.hash_key(plain)
    assert plain not in (key.key_hash, key.prefix)
    assert "secret" not in service.key_out(key)
    assert service.authenticate(db, plain).id == key.id
    assert db.info["tenant_id"] == 1


def test_clave_invalida_revocada_o_caducada_es_401(db):
    key, plain = _key(db)
    with pytest.raises(PublicApiError) as exc:
        service.authenticate(db, plain + "x")
    assert (exc.value.status, exc.value.code) == (401, "unauthorized")
    key.revoked_at = datetime.now(UTC)
    db.commit()
    with pytest.raises(PublicApiError):
        service.authenticate(db, plain)
    key2, plain2 = _key(db, expires_in_days=1)
    key2.expires_at = datetime.now(UTC) - timedelta(days=1)
    db.commit()
    with pytest.raises(PublicApiError):
        service.authenticate(db, plain2)


def test_scopes_por_defecto_sin_cartera_y_validacion(db):
    key, _ = _key(db)
    assert "portfolio:read" not in key.scopes
    assert "community:read" not in key.scopes
    assert "research:read" in key.scopes
    with pytest.raises(PublicApiError) as exc:
        service.require_scope(key, "portfolio:read")
    assert (exc.value.status, exc.value.code) == (403, "forbidden_scope")
    with pytest.raises(PublicApiError):
        service.validate_scopes(["admin:write"])
    with pytest.raises(PublicApiError):
        _key(db, rate_limit_per_minute=service.MAX_RATE_LIMIT + 1)


def test_limite_de_claves_activas(db):
    for _ in range(service.MAX_ACTIVE_KEYS):
        _key(db)
    with pytest.raises(PublicApiError) as exc:
        _key(db)
    assert exc.value.status == 409


def test_watchlist_y_screener_solo_del_dueno(db):
    db.add_all([
        WatchItem(tenant_id=1, symbol="ACME", company="Acme Corp"),
        WatchItem(tenant_id=2, symbol="OTRA", company="Otra SA"),
        SavedScreen(id=1, tenant_id=1, name="Baratas", criteria=[], active=True),
        SavedScreen(id=2, tenant_id=2, name="Ajenas", criteria=[]),
        Company(id=2, ticker="BETA", name="Beta SA", exchange="BME",
                currency="EUR", sector="Tech", industry="Software",
                company_type="operating", valuation_model="dcf"),
        Company(id=3, ticker="GAMMA", name="Gamma SA", exchange="BME",
                currency="EUR", sector="Tech", industry="Software",
                company_type="operating", valuation_model="dcf"),
        SavedScreenMatch(tenant_id=1, saved_screen_id=1, company_id=1,
                         active=True, result={"score": 9},
                         first_matched_at=datetime.now(UTC),
                         last_matched_at=datetime.now(UTC)),
        SavedScreenMatch(tenant_id=1, saved_screen_id=1, company_id=2,
                         active=True, result={"score": 8},
                         first_matched_at=datetime.now(UTC),
                         last_matched_at=datetime.now(UTC)),
        SavedScreenMatch(tenant_id=1, saved_screen_id=1, company_id=3,
                         active=False, result={"score": 1},
                         first_matched_at=datetime.now(UTC),
                         last_matched_at=datetime.now(UTC)),
    ])
    db.commit()
    assert [i["symbol"] for i in service.watchlist_payload(db, 1)["items"]] == ["ACME"]
    screens = service.screener_screens_payload(db, 1)["screens"]
    assert [s["name"] for s in screens] == ["Baratas"]
    assert screens[0]["matches_count"] == 2
    # total real aunque limit recorte; inactivos fuera; screen identificado.
    matches = service.screener_matches_payload(db, 1, 1, 1)
    assert matches["total"] == 2
    assert matches["returned"] == 1
    assert matches["screen"]["active"] is True
    assert matches["matches"][0]["ticker"] == "ACME"
    assert matches["matches"][0]["api_path"] == "/api/v1/companies/ACME"
    with pytest.raises(PublicApiError) as exc:
        service.screener_matches_payload(db, 1, 2, 10)
    assert exc.value.status == 404


def test_valoracion_y_tesis_solo_publicadas_del_dueno(db):
    db.add_all([
        ThesisVersion(tenant_id=1, company_id=1, version=2, status="published",
                      thesis_markdown="# Tesis", executive_summary="Resumen",
                      rating="buy", base_value=120, margin_of_safety=0.2),
        ThesisVersion(tenant_id=2, company_id=1, version=1, status="published",
                      thesis_markdown="# Ajena", executive_summary="Ajena",
                      rating="sell", base_value=10),
        ThesisVersion(tenant_id=1, company_id=1, version=3, status="draft",
                      thesis_markdown="# Borrador", executive_summary="Borrador",
                      rating="watch", base_value=999),
    ])
    db.commit()
    company = service.find_company(db, "acme")
    assert service.valuation_payload(db, 1, company)["thesis"]["base_value"] == 120.0
    thesis = service.thesis_payload(db, 1, company, include_markdown=False)
    assert thesis["executive_summary"] == "Resumen"
    assert "markdown" not in thesis
    assert service.thesis_payload(db, 1, company, True)["markdown"] == "# Tesis"
    with pytest.raises(PublicApiError):
        service.find_company(db, "NOPE")


def test_propicks_propio_compartido_y_vacio(db):
    # Sin run utilizable en ningún sitio: vacío honesto, no 404.
    empty = service.propicks_payload(db, 1)
    assert empty["run"] is None and empty["picks"] == [] and empty["total"] == 0
    assert (empty["offset"], empty["has_more"], empty["next_offset"]) == (0, False, None)

    now = datetime.now(UTC)
    db.add(Company(id=2, ticker="BETA", name="Beta SA", exchange="BME",
                   currency="EUR", sector="Tech", industry="Software",
                   company_type="operating", valuation_model="dcf"))
    # Tenant 2 tiene la selección pública; tenant 1 solo un run vacío más
    # reciente (no utilizable): debe ver la compartida, marcada shared.
    db.add_all([
        ProPickRun(id=1, tenant_id=2, as_of=now, status="completed",
                   funnel_version="v1", universe_size=100, passed_count=2, top_n=20),
        ProPickRun(id=2, tenant_id=1, as_of=now + timedelta(days=1),
                   status="completed", funnel_version="v1", universe_size=100,
                   passed_count=0, top_n=20),
        ProPickCandidate(tenant_id=2, run_id=1, company_id=1, passed=True,
                         rank=2, score=8.5, metrics={"roic": 0.2}, coverage={}),
        ProPickCandidate(tenant_id=2, run_id=1, company_id=2, passed=True,
                         rank=1, score=9.5, metrics={}, coverage={}),
    ])
    db.commit()
    shared = service.propicks_payload(db, 1, limit=1)
    assert shared["shared"] is True and shared["run"]["shared"] is True
    assert shared["total"] == 2 and shared["returned"] == 1
    assert (shared["offset"], shared["has_more"], shared["next_offset"]) == (0, True, 1)
    assert [p["ticker"] for p in shared["picks"]] == ["BETA"]  # rank manda
    # Segunda página con el mismo orden: sin repetir ni perder aptas.
    page2 = service.propicks_payload(db, 1, limit=1, offset=shared["next_offset"])
    assert [p["ticker"] for p in page2["picks"]] == ["ACME"]
    assert (page2["total"], page2["returned"], page2["has_more"],
            page2["next_offset"]) == (2, 1, False, None)
    beyond = service.propicks_payload(db, 1, limit=1, offset=2**63)
    assert beyond["picks"] == [] and beyond["has_more"] is False
    assert beyond["next_offset"] is None and beyond["total"] == 2
    assert shared["picks"][0]["thesis_api_path"] == "/api/v1/companies/BETA/thesis"

    # En cuanto tenant 1 tiene run propio utilizable, manda el suyo aunque
    # el compartido sea más reciente.
    db.add_all([
        ProPickRun(id=3, tenant_id=1, as_of=now - timedelta(days=1),
                   status="completed", funnel_version="v1", universe_size=90,
                   passed_count=1, top_n=20),
        ProPickCandidate(tenant_id=1, run_id=3, company_id=1, passed=True,
                         rank=1, score=7.0, metrics={}, coverage={}),
    ])
    db.commit()
    own = service.propicks_payload(db, 1)
    assert own["shared"] is False and own["run"]["id"] == 3
    assert [p["ticker"] for p in own["picks"]] == ["ACME"]


def test_openapi_documenta_todas_las_rutas_v1():
    from app.api.routes.public_api import public_router

    doc = service.openapi_document()
    assert doc["openapi"] == "3.1.0"
    assert doc["servers"][0]["url"] == "https://gerarai.es"
    routed = {route.path for route in public_router.routes}
    assert routed == set(doc["paths"])
    for path, operations in doc["paths"].items():
        assert {"422", "500", "502", "503"} <= set(operations["get"]["responses"])
        if path.endswith("openapi.json"):
            continue
        assert operations["get"].get("x-required-scope") in service.SCOPES or path == "/api/v1/me"
    assert doc["x-scopes"] == list(service.SCOPES)
    # Toda lista v1 pagina igual: limit + offset en el contrato importable.
    for path in ("/api/v1/companies", "/api/v1/propicks", "/api/v1/watchlist",
                 "/api/v1/screener/screens/{screen_id}/matches",
                 "/api/v1/community/theses"):
        params = {p["name"] for p in doc["paths"][path]["get"]["parameters"]}
        assert {"limit", "offset"} <= params, path


def test_companies_pagina_con_has_more_y_next_offset(db):
    # Misma señal que watchlist/screener matches: sin adivinar desde total.
    db.add_all([
        Company(id=2, ticker="BETA", name="Beta SA", exchange="BME",
                currency="EUR", sector="Tech", industry="Software",
                company_type="operating", valuation_model="dcf"),
        Company(id=3, ticker="GAMMA", name="Gamma SA", exchange="BME",
                currency="EUR", sector="Tech", industry="Software",
                company_type="operating", valuation_model="dcf"),
    ])
    db.commit()
    page = service.companies_payload(db, "", "", 2, 0)
    assert [c["ticker"] for c in page["companies"]] == ["ACME", "BETA"]
    assert (page["total"], page["returned"]) == (3, 2)
    assert page["has_more"] is True
    assert page["next_offset"] == 2
    last = service.companies_payload(db, "", "", 2, page["next_offset"])
    assert [c["ticker"] for c in last["companies"]] == ["GAMMA"]
    assert last["has_more"] is False
    assert last["next_offset"] is None


def test_error_estandar_y_envoltorio():
    import json

    exc = PublicApiError(429, "rate_limited", "Límite superado.",
                         headers={"Retry-After": "12"})
    response = service.error_response(exc, "req123")
    body = json.loads(response.body)
    assert response.status_code == 429
    assert body == {"error": {"code": "rate_limited",
                              "message": "Límite superado.",
                              "request_id": "req123"}}
    assert response.headers["retry-after"] == "12"
    ok = service.ok_response({"a": 1}, "req123")
    assert json.loads(ok.body) == {"data": {"a": 1}, "meta": {"request_id": "req123"}}


@pytest.mark.parametrize("query, raw", [("", False), ("?format=other", False), ("?format=raw", True)])
def test_openapi_http_formats_keep_compatibility_and_limits(monkeypatch, query, raw):
    from fastapi.testclient import TestClient
    from jsonschema import Draft202012Validator

    import main
    from app.core import rate_limit

    buckets = []

    async def record(bucket, **_kwargs):
        buckets.append(bucket)
        return 1, 12, False

    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    response = TestClient(main.app).get(f"/api/v1/openapi.json{query}")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["x-ratelimit-limit"] == str(service.OPENAPI_IP_RATE_LIMIT)
    assert response.headers["x-ratelimit-remaining"] == str(service.OPENAPI_IP_RATE_LIMIT - 1)
    assert len(buckets) == 1 and buckets[0].startswith("ip:")
    body = response.json()
    document = body if raw else body["data"]
    operation = document["paths"]["/api/v1/openapi.json"]["get"]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    validator = Draft202012Validator({"components": document["components"], **schema})
    validator.validate(body)
    assert not validator.is_valid({"openapi": "3.1.0"})
    if raw:
        assert body["openapi"] == "3.1.0"
        assert body["paths"] and "data" not in body and "meta" not in body
        assert body == service.openapi_document()
    else:
        assert body == {"data": service.openapi_document(),
                        "meta": {"request_id": response.headers["x-request-id"]}}
    assert response.headers["x-request-id"]


def test_enforce_limits_degraded_aplica_divisor_de_workers(monkeypatch):
    """Degrade local con 2 workers: el límite efectivo del cubo IP se divide."""
    import asyncio
    from types import SimpleNamespace

    from app.core import rate_limit
    from app.services.public_api import PublicApiError, enforce_limits

    monkeypatch.setenv("UVICORN_WORKERS", "2")

    async def record(_bucket, **_kwargs):
        # Con Redis caído (degraded) y 2 workers, el límite efectivo es 30.
        return 31, 12, True

    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    monkeypatch.setattr(rate_limit, "get_settings", lambda: service.get_settings())
    request = SimpleNamespace(client=SimpleNamespace(host="203.0.113.9"), headers=[], scope=None)
    import pytest

    with pytest.raises(PublicApiError) as exc:
        asyncio.run(enforce_limits(request, None))
    assert exc.value.status == 429


def test_raw_openapi_http_is_rate_limited_with_standard_error(monkeypatch):
    from fastapi.testclient import TestClient

    import main
    from app.core import rate_limit

    async def record(_bucket, **_kwargs):
        return service.OPENAPI_IP_RATE_LIMIT + 1, 12, False

    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    response = TestClient(main.app).get("/api/v1/openapi.json?format=raw")
    assert response.status_code == 429
    assert response.headers["retry-after"] == "12"
    error = response.json()["error"]
    assert error["code"] == "rate_limited"
    assert error["request_id"] == response.headers["x-request-id"]


@pytest.mark.parametrize(("fault", "status", "code", "retry"), [
    ("data", 422, "validation_error", None),
    ("unexpected", 500, "internal_error", None),
    ("network", 502, "engine_unavailable", None),
    ("pool", 503, "engine_unavailable", "2"),
    ("queue", 503, "engine_unavailable", "30"),
])
def test_v1_fallo_en_lectura_conserva_contrato_y_cupo(monkeypatch, fault, status, code, retry):
    from contextlib import nullcontext
    from types import SimpleNamespace

    import httpx
    import redis.exceptions
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import DataError
    from sqlalchemy.exc import TimeoutError as PoolTimeout

    import main
    from app.api.routes import public_api as routes
    from app.core import error_reporting, rate_limit

    counts = []
    reported = []

    async def record(bucket, **_kwargs):
        counts.append(bucket)
        return 2, 15, False

    def fail(*_args):
        raise {
            "data": DataError(None, None, ValueError("detalle interno")),
            "unexpected": RuntimeError("detalle interno"),
            "network": httpx.ConnectError("detalle interno"),
            "pool": PoolTimeout("detalle interno"),
            "queue": redis.exceptions.ConnectionError("detalle interno"),
        }[fault]

    key = SimpleNamespace(id=12, scopes=["research:read"], rate_limit_per_minute=37)
    monkeypatch.setattr(routes, "SessionLocal", nullcontext)
    monkeypatch.setattr(service, "authenticate", lambda *_args: key)
    monkeypatch.setattr(service, "companies_payload", fail)
    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    monkeypatch.setattr(
        error_reporting, "report_exception", lambda _exc, **kwargs: reported.append(kwargs["ref"])
    )
    client = TestClient(main.app, raise_server_exceptions=False)
    response = client.get("/api/v1/companies", headers={"X-API-Key": "clave-de-prueba"})
    assert response.status_code == status
    assert "detalle interno" not in response.text
    assert set(response.json()) == {"error"}
    error = response.json()["error"]
    assert error["code"] == code and error["message"]
    assert error["request_id"] == response.headers["x-request-id"]
    assert response.headers.get("retry-after") == retry
    assert response.headers["x-ratelimit-limit"] == "37"
    assert response.headers["x-ratelimit-remaining"] == "35"
    assert int(response.headers["x-ratelimit-reset"]) > 0
    assert len(counts) == 2 and counts[0].startswith("ip:") and counts[1] == "key:12"
    if fault == "unexpected":
        assert reported == [error["request_id"]]


def test_v1_sin_contador_no_inventa_cuota(monkeypatch):
    from fastapi.testclient import TestClient

    import main
    from app.core import rate_limit

    attempts = []

    async def unavailable(bucket, *, limit):
        attempts.append((bucket, limit))
        raise ConnectionError("contador no disponible")

    monkeypatch.setattr(rate_limit, "record_public_api_hit", unavailable)
    response = TestClient(main.app).get("/api/v1/openapi.json?format=raw")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "rate_limit_unavailable"
    assert error["request_id"] == response.headers["x-request-id"]
    relevant = {name for name in response.headers if name.startswith("x-ratelimit-") or name in {"retry-after", "x-request-id"}}
    assert relevant == {"x-request-id"}
    assert len(attempts) == 1 and attempts[0][1] == service.OPENAPI_IP_RATE_LIMIT
    advertised = service.openapi_document()["paths"]["/api/v1/openapi.json"]["get"]["responses"]["503"]
    assert {name.lower() for name in advertised["headers"]} == relevant
    assert advertised["content"]["application/json"]["example"]["error"]["code"] == error["code"]


def test_v1_validation_y_404_usan_envoltorio_estandar(monkeypatch):
    """422 de query y 404 de ruta desconocida: {error:{code,...}}, no detail."""
    from fastapi.testclient import TestClient

    import main
    from app.core import rate_limit

    async def record(_bucket, **_kwargs):
        return 1, 12, False

    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    client = TestClient(main.app)
    response = client.get("/api/v1/companies?limit=abc")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["request_id"] == response.headers["x-request-id"]
    assert "abc" not in error["message"]
    assert response.headers["x-ratelimit-limit"] == str(service.IP_RATE_LIMIT)

    response = client.get("/api/v1/no-existe")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["request_id"] == response.headers["x-request-id"]
    assert response.headers["x-ratelimit-remaining"] == str(service.IP_RATE_LIMIT - 1)


def test_v1_401_cuenta_ip_y_lleva_cabeceras_rate_limit(monkeypatch):
    """Sin clave: 401 con X-RateLimit-* y el cubo IP contado antes de auth."""
    from fastapi.testclient import TestClient

    import main
    from app.core import rate_limit

    buckets = []

    async def record(bucket, **_kwargs):
        buckets.append(bucket)
        return 1, 12, False

    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    response = TestClient(main.app).get("/api/v1/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["x-ratelimit-limit"] == str(service.IP_RATE_LIMIT)
    assert len(buckets) == 1 and buckets[0].startswith("ip:")


def test_expired_keys_do_not_consume_active_quota(db, monkeypatch):
    monkeypatch.setattr(service, "MAX_ACTIVE_KEYS", 1)
    old, _ = _key(db)
    old.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.commit()
    fresh, _ = _key(db)
    assert service.key_out(fresh)["active"] is True
    assert service.key_out(old)["active"] is False


def test_key_create_and_revoke_are_audited_once_without_key_material(db):
    from app.api.routes.public_api import revoke_api_key

    db.info.update(tenant_id=1, user_id="user-1")
    key, plain = _key(db)
    assert revoke_api_key(key.id, db=db).status_code == 200
    assert revoke_api_key(key.id, db=db).status_code == 200
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert [row.action for row in rows] == ["api_key.create", "api_key.revoke"]
    for row in rows:
        assert (row.tenant_id, row.user_id, row.resource_type, row.resource_id) == (1, "user-1", "api_key", str(key.id))
        assert all(secret not in str((row.before_state, row.after_state)) for secret in (plain, key.key_hash, key.prefix))


def test_public_valuation_uses_stored_quote_and_value_provenance(db, monkeypatch):
    import asyncio
    from contextlib import nullcontext

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.api.routes import public_api as routes
    from app.core import rate_limit
    from app.schemas.public_v1 import PublicValuationResponse

    company = db.get(Company, 1)
    company.ticker = "ACME.L"
    _, key = _key(db, scopes=["valuation:read"])
    stored = ThesisVersion(
        tenant_id=1, company_id=company.id, status="published", thesis_markdown="Tesis",
        executive_summary="Resumen", current_price=31.50, base_value=38.50,
        created_at=datetime(2026, 11, 11, tzinfo=UTC), updated_at=datetime(2026, 11, 15, tzinfo=UTC),
        valuation_basis={"value_currency": "GBP", "price_currency": "GBP", "price_as_of": "2026-11-10"},
    )
    model = ValuationModel(tenant_id=1, company_id=company.id, model_type="standard_dcf")
    db.add_all([stored, model])
    db.flush()
    db.add(ValuationOutput(tenant_id=1, valuation_model_id=model.id, scenario="base",
                           value_per_share=44, output_payload={"value_currency": "EUR"}))
    db.commit()

    async def record(*_args, **_kwargs):
        return 1, 12, False

    monkeypatch.setattr(routes, "SessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    app = FastAPI()
    app.include_router(routes.public_router)

    async def request():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get("/api/v1/companies/ACME.L/valuation", headers={"Authorization": f"Bearer {key}"})

    response = asyncio.run(request())
    assert response.status_code == 200
    body = response.json()
    PublicValuationResponse.model_validate(body)
    data = body["data"]
    assert data["currency"] == "GBP" and data["company_currency"] == "USD"
    thesis = data["thesis"]
    assert (thesis["current_price"], thesis["base_value"], thesis["value_currency"]) == (31.50, 38.50, "GBP")
    assert (thesis["price_currency"], thesis["price_as_of"]) == ("GBP", "2026-11-10")
    assert thesis["updated_at"].startswith("2026-11-15")
    assert data["model_outputs"][0]["value_currency"] == "EUR"

    stored.valuation_basis = {"value_currency": "GBP", "price_currency": "USD", "price_as_of": "2026-11-10"}
    db.commit()
    cross = asyncio.run(request()).json()["data"]["thesis"]
    assert (cross["price_currency"], cross["value_currency"]) == ("USD", "GBP")

    stored.valuation_basis = {"value_currency": "desconocido", "price_as_of": "2027-01-01"}
    db.commit()
    legacy = asyncio.run(request()).json()["data"]
    assert legacy["currency"] is None
    assert all(legacy["thesis"][field] is None for field in ("price_currency", "price_as_of", "value_currency"))

    db.delete(stored)
    db.commit()
    model_only = asyncio.run(request()).json()["data"]
    assert "thesis" not in model_only and model_only["currency"] == "EUR"


def test_public_agent_contract_examples_and_empty_semantics_over_http(db, monkeypatch):
    import asyncio
    from contextlib import nullcontext

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.api.routes import public_api as routes
    from app.core import rate_limit
    from app.schemas.public_v1 import PublicScreenMatchesResponse, PublicThesisResponse

    _, key = _key(db, scopes=["screener:read", "thesis:read", "valuation:read"])
    db.add_all([
        SavedScreen(id=1, tenant_id=1, name="No matches", criteria=[], active=True),
        SavedScreen(id=2, tenant_id=2, name="Private", criteria=[], active=True),
        ThesisVersion(tenant_id=1, company_id=1, status="published", version=1, thesis_markdown="# Publicada", executive_summary="Publicada"),
        ThesisVersion(tenant_id=1, company_id=1, status="draft", version=2, thesis_markdown="# Borrador", executive_summary="Borrador"),
    ])
    db.flush()
    model = ValuationModel(tenant_id=1, company_id=1, model_type="standard_dcf")
    db.add(model)
    db.flush()
    db.add(ValuationOutput(tenant_id=1, valuation_model_id=model.id, scenario="base", value_per_share=42))
    db.commit()

    async def record(*_args, **_kwargs):
        return 1, 12, False

    monkeypatch.setattr(routes, "SessionLocal", lambda: nullcontext(db))
    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    app = FastAPI()
    app.include_router(routes.public_router)

    async def requests():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            client.headers["Authorization"] = f"Bearer {key}"
            return [await client.get(path) for path in (
                "/api/v1/openapi.json?format=raw",
                "/api/v1/screener/screens/1/matches",
                "/api/v1/screener/screens/2/matches",
                "/api/v1/companies/ACME/thesis",
                "/api/v1/companies/ACME/thesis?include_markdown=true",
                "/api/v1/companies/ACME/valuation",
            )]

    spec, empty, hidden, thesis, markdown, valuation = asyncio.run(requests())
    assert [r.status_code for r in (spec, empty, hidden, thesis, markdown, valuation)] == [200, 200, 404, 200, 200, 200]
    schemas = spec.json()["components"]["schemas"]
    example = schemas["PublicScreenMatchesResponse"]["example"]["data"]
    assert example["returned"] == min(example["limit"], example["total"] - example["offset"])
    assert example["next_offset"] == example["offset"] + example["returned"]
    scenarios = schemas["PublicValuationResponse"]["example"]["data"]["thesis"]
    expected = sum(scenarios[f"{s}_value"] * p for s, p in scenarios["scenario_probabilities"].items())
    assert scenarios["expected_value"] == pytest.approx(expected)

    page = PublicScreenMatchesResponse.model_validate(empty.json()).data
    assert (page.matches, page.total, page.returned, page.has_more, page.next_offset) == ([], 0, 0, False, None)
    assert hidden.json()["error"]["code"] == "not_found"
    assert PublicThesisResponse.model_validate(thesis.json()).data.version == 1
    assert "markdown" not in thesis.json()["data"]
    assert markdown.json()["data"]["markdown"] == "# Publicada"
    value = valuation.json()["data"]
    assert value["currency"] is None
    assert value["model_outputs"][0]["value_currency"] is None
    assert value["thesis"]["current_price"] is None

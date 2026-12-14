"""Contrato HTTP de tres rutas que no tenian ningun test de ruta.

- GET /behavior/patterns: el servicio si estaba probado
  (test_behavior_analytics.py), la ruta no aparecia en ningun test.
- GET /moat/ranking: idem (test_moat_ranking_service.py prueba el
  servicio; ni el JSON ni el CSV ni la validacion de query pasaban por HTTP).
- GET/PUT /alerts/telegram-preferences: ni ruta ni servicio aparecian en
  tests; es escritura por tenant+usuario y debe aislar y validar.

BD real en memoria y sesion inyectada por db.info, como fija get_db tras
verificar la firma. No se prueba la firma en si (test_auth_* ya lo hace).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import behavior as behavior_routes
from app.api.routes import moat_ranking as moat_routes
from app.api.routes import telegram_link as telegram_routes
from app.core.database import Base, get_db
from app.models import (
    Company,
    DecisionJournalEntry,
    MoatAssessment,
    Tenant,
    Transaction,
)
from app.valuation.moat_framework import SCORE_VERSION


@pytest.fixture
def sessions():
    engine = sa.create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as db:
        db.add_all(
            [
                Tenant(id=1, external_id="tenant-1", name="Tenant 1"),
                Tenant(id=2, external_id="tenant-2", name="Tenant 2"),
            ]
        )
        db.commit()
    yield factory
    engine.dispose()


@pytest.fixture
def make_client(sessions):
    def _make(*, tenant_id: int | None = 1, user_id: str | None = "user-1"):
        app = FastAPI()
        app.include_router(behavior_routes.router, prefix="/api/behavior")
        app.include_router(moat_routes.router, prefix="/api/moat")
        app.include_router(telegram_routes.router, prefix="/api/alerts")

        def override_db():
            with sessions() as db:
                if tenant_id is not None:
                    db.info["tenant_id"] = tenant_id
                if user_id is not None:
                    db.info["user_id"] = user_id
                yield db

        app.dependency_overrides[get_db] = override_db
        return TestClient(app)

    return _make


def _company(db, ticker: str, sector: str = "Tech") -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NASDAQ",
        currency="USD",
        sector=sector,
        industry=sector,
        company_type="operating",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


# ---------------------------------------------------------------------------
# GET /behavior/patterns
# ---------------------------------------------------------------------------


def test_behavior_patterns_sin_datos_no_fabrica_patrones(make_client):
    response = make_client().get("/api/behavior/patterns")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "patrones_comportamiento"
    assert body["carga_diario"]["cargadas"] == 0
    assert body["patterns"]
    assert all(
        pattern["status"] in ("sin_datos_suficientes", "no_calculable")
        for pattern in body["patterns"]
    )


def test_behavior_patterns_solo_lee_el_tenant_activo(make_client, sessions):
    with sessions() as db:
        company = _company(db, "ASTS")
        for tenant_id in (1, 2):
            db.info["tenant_id"] = tenant_id
            db.add(
                DecisionJournalEntry(
                    tenant_id=tenant_id,
                    company_id=company.id,
                    decision="ampliar",
                    rationale=f"del tenant {tenant_id}",
                    decision_date=date(2026, 1, 5),
                )
            )
            db.add(
                Transaction(
                    tenant_id=tenant_id,
                    company_id=company.id,
                    action="buy",
                    quantity=Decimal("10"),
                    price=Decimal("100"),
                    currency="USD",
                    trade_date=date(2026, 1, 6),
                )
            )
            db.commit()

    body = make_client(tenant_id=1).get("/api/behavior/patterns").json()
    # Una sola decision cargada: la del tenant 2 no se cuela en el panel.
    assert body["carga_diario"]["cargadas"] == 1
    assert "del tenant 2" not in str(body)


# ---------------------------------------------------------------------------
# GET /moat/ranking
# ---------------------------------------------------------------------------


def _assessment(db, company_id: int, *, strength: int = 80, tenant_id: int = 1):
    db.info["tenant_id"] = tenant_id
    row = MoatAssessment(
        tenant_id=tenant_id,
        company_id=company_id,
        moat_type="brand",
        strength=strength,
        trend="stable",
        persistence="high",
        confidence=1.0,
        status="evidence_backed",
        supporting_claim_ids=[],
        contradicting_claim_ids=[],
        assessment_trace={"method": SCORE_VERSION},
    )
    db.add(row)
    db.commit()
    return row


def test_moat_ranking_vacio_es_lista_vacia_no_cero(make_client):
    response = make_client().get("/api/moat/ranking")
    assert response.status_code == 200
    body = response.json()
    assert body["evaluated"] == []
    assert body["not_evaluable"] == []
    assert body["filters"] == {"sector": None, "min_confidence": None}


def test_moat_ranking_json_y_csv_del_tenant_activo(make_client, sessions):
    with sessions() as db:
        company = _company(db, "ACME")
        _assessment(db, company.id, strength=80, tenant_id=1)
        _assessment(db, company.id, strength=10, tenant_id=2)

    client = make_client(tenant_id=1)
    body = client.get("/api/moat/ranking").json()
    assert len(body["evaluated"]) == 1
    entry = body["evaluated"][0]
    assert entry["ticker"] == "ACME"
    assert entry["aggregate"] == 80

    csv_response = client.get("/api/moat/ranking", params={"format": "csv"})
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    assert "moat-ranking.csv" in csv_response.headers["content-disposition"]
    assert "ACME" in csv_response.text
    assert "80" in csv_response.text


@pytest.mark.parametrize(
    "params",
    [
        {"format": "xml"},
        {"min_confidence": "1.5"},
        {"min_confidence": "-0.1"},
        {"min_confidence": "no-es-numero"},
    ],
)
def test_moat_ranking_query_invalida_es_422(make_client, params):
    assert make_client().get("/api/moat/ranking", params=params).status_code == 422


def test_moat_ranking_filtro_sector_y_confianza(make_client, sessions):
    with sessions() as db:
        tech = _company(db, "ACME", sector="Tech")
        _assessment(db, tech.id, strength=80)
        energia = _company(db, "ENER", sector="Energia")
        _assessment(db, energia.id, strength=60)

    client = make_client()
    body = client.get("/api/moat/ranking", params={"sector": "Energia"}).json()
    assert [entry["ticker"] for entry in body["evaluated"]] == ["ENER"]
    assert body["filters"]["sector"] == "Energia"


# ---------------------------------------------------------------------------
# GET/PUT /alerts/telegram-preferences
# ---------------------------------------------------------------------------

PREFS = "/api/alerts/telegram-preferences"


def test_telegram_preferences_sin_fila_devuelve_defectos(make_client):
    response = make_client().get(PREFS)
    assert response.status_code == 200
    assert response.json() == {
        "quiet_start": None,
        "quiet_end": None,
        "timezone": "Europe/Madrid",
        "max_per_hour": 20,
    }


def test_telegram_preferences_sin_identidad_es_401(make_client):
    assert make_client(user_id=None).get(PREFS).status_code == 401
    assert make_client(tenant_id=None).get(PREFS).status_code == 401
    assert (
        make_client(user_id=None)
        .put(PREFS, json={"max_per_hour": 5})
        .status_code
        == 401
    )


def test_telegram_preferences_put_get_roundtrip_y_actualiza(make_client):
    client = make_client()
    payload = {
        "quiet_start": "23:00",
        "quiet_end": "08:00",
        "timezone": "Europe/Madrid",
        "max_per_hour": 5,
    }
    response = client.put(PREFS, json=payload)
    assert response.status_code == 200
    assert response.json() == payload
    assert client.get(PREFS).json() == payload

    updated = client.put(PREFS, json={"max_per_hour": 200})
    assert updated.status_code == 200
    assert updated.json() == {
        "quiet_start": None,
        "quiet_end": None,
        "timezone": "Europe/Madrid",
        "max_per_hour": 200,
    }


def test_telegram_preferences_aisla_por_tenant_y_usuario(make_client):
    make_client(tenant_id=1, user_id="user-1").put(
        PREFS, json={"quiet_start": "22:00", "quiet_end": "07:00", "max_per_hour": 3}
    )
    otro_usuario = make_client(tenant_id=1, user_id="user-2").get(PREFS).json()
    assert otro_usuario["max_per_hour"] == 20
    assert otro_usuario["quiet_start"] is None
    otro_tenant = make_client(tenant_id=2, user_id="user-1").get(PREFS).json()
    assert otro_tenant["max_per_hour"] == 20


@pytest.mark.parametrize(
    "payload",
    [
        {"quiet_start": "23:00"},  # silencio sin hora de fin
        {"quiet_end": "08:00"},  # silencio sin hora de inicio
        {"quiet_start": "23:00", "quiet_end": "23:00"},  # inicio == fin
        {"timezone": "Marte/Olympus"},  # zona inexistente
        {"quiet_start": "24:00", "quiet_end": "08:00"},  # formato HH:MM
        {"quiet_start": "9:00", "quiet_end": "08:00"},
        {"max_per_hour": 0},
        {"max_per_hour": 201},
    ],
)
def test_telegram_preferences_put_invalido_es_422_y_no_persiste(
    make_client, payload
):
    client = make_client()
    assert client.put(PREFS, json=payload).status_code == 422
    assert client.get(PREFS).json()["max_per_hour"] == 20
    assert client.get(PREFS).json()["quiet_start"] is None

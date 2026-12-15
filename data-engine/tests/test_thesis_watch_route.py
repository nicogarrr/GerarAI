"""Contrato HTTP de tesis viva: /companies/{ticker}/thesis-watch.

La ruta no tenia ningun test (ni HTTP ni llamada directa): el servicio si
(test_tesis_viva_hitos.py). Aqui se prueba solo la capa de ruta con BD real
en memoria: 404 de compania desconocida, linea temporal con el flag
``enabled`` anadido por la ruta, mapeo de errores de decision
(desconocida/cambiada = 400, evento inexistente o de otra compania = 404)
y la decision feliz idempotente. La decision de un evento a traves del
ticker de OTRA compania no debe decidirlo: la URL manda.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.thesis_watch import router
from app.core.database import Base, get_db
from app.models import (
    Company,
    DecisionJournalEntry,
    Tenant,
    ThesisVersion,
    ThesisWatchEvent,
    ThesisWatchItem,
)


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
        db.info["tenant_id"] = 1
        db.info["user_id"] = "user-1"
        db.add(Tenant(id=1, external_id="tenant-1", name="Tenant 1"))
        db.commit()
    yield factory
    engine.dispose()


@pytest.fixture
def client(sessions):
    app = FastAPI()
    app.include_router(router, prefix="/api/companies")

    def override_db():
        with sessions() as db:
            db.info["tenant_id"] = 1
            db.info["user_id"] = "user-1"
            yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client


def _company(db, ticker: str) -> Company:
    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="USD",
        sector="Industrials",
        industry="Space",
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


def _seed_event(db, company: Company) -> ThesisWatchEvent:
    thesis = ThesisVersion(
        tenant_id=1,
        company_id=company.id,
        version=3,
        status="published",
        thesis_markdown="# Tesis",
        executive_summary="Resumen",
        rating="watch",
        catalysts=[{"label": "Lanzamiento BlueBird", "due_date": "Q4 2026"}],
    )
    db.add(thesis)
    db.flush()
    item = ThesisWatchItem(
        tenant_id=1,
        company_id=company.id,
        thesis_version_id=thesis.id,
        watch_key="lanzamiento:lanzamiento-bluebird",
        kind="lanzamiento",
        label="Lanzamiento BlueBird",
        expected_window="Q4 2026",
        state="retrasado",
        source_quote="Lanzamiento BlueBird",
        materiality_score=8,
    )
    db.add(item)
    db.flush()
    event = ThesisWatchEvent(
        tenant_id=1,
        company_id=company.id,
        watch_item_id=item.id,
        evidence_identity="evidencia-1",
        relation="retrasa",
        quote="awaiting SpaceX launch date confirmation",
        source_url="https://example.com/8k",
        state_before="en_curso",
        state_after="retrasado",
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def test_get_compania_desconocida_es_404(client):
    response = client.get("/api/companies/NOPE/thesis-watch")
    assert response.status_code == 404
    assert response.json()["detail"] == "Company not found"


def test_get_sin_tesis_publicada_no_inventa_hitos(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        _company(db, "ACME")
    response = client.get("/api/companies/ACME/thesis-watch")
    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "ACME"
    assert body["thesis_version"] is None
    assert body["items"] == []
    assert body["events"] == []
    assert body["pending_change"] is False
    assert body["note"] == "sin tesis publicada"
    # El flag lo anade la ruta, no el servicio.
    assert isinstance(body["enabled"], bool)


def test_get_devuelve_linea_temporal_con_evento_pendiente(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        company = _company(db, "ASTS")
        event = _seed_event(db, company)
    response = client.get("/api/companies/asts/thesis-watch")
    assert response.status_code == 200
    body = response.json()
    assert body["thesis_version"] == 3
    assert body["pending_change"] is True
    assert [item["watch_key"] for item in body["items"]] == ["lanzamiento:lanzamiento-bluebird"]
    assert len(body["events"]) == 1
    assert body["events"][0]["id"] == event.id
    assert body["events"][0]["assumption"] == "Lanzamiento BlueBird"
    assert body["events"][0]["decision"] is None


def test_post_decision_feliz_e_idempotente(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        company = _company(db, "ASTS")
        event = _seed_event(db, company)
    url = f"/api/companies/ASTS/thesis-watch/events/{event.id}/decision"
    response = client.post(url, json={"decision": "mantener", "actor": "nico"})
    assert response.status_code == 200
    body = response.json()
    assert body["event_id"] == event.id
    assert body["decision"] == "mantener"
    assert body["already_decided"] is False
    assert body["journal_id"] is not None

    repeat = client.post(url, json={"decision": "mantener", "actor": "nico"})
    assert repeat.status_code == 200
    assert repeat.json()["already_decided"] is True
    assert repeat.json()["journal_id"] == body["journal_id"]

    with sessions() as db:
        db.info["tenant_id"] = 1
        journals = db.query(DecisionJournalEntry).all()
        assert len(journals) == 1
        assert "awaiting SpaceX launch date confirmation" in journals[0].rationale


def test_post_decision_cambiada_sobre_la_misma_evidencia_es_400(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        company = _company(db, "ASTS")
        event = _seed_event(db, company)
    url = f"/api/companies/ASTS/thesis-watch/events/{event.id}/decision"
    assert client.post(url, json={"decision": "mantener"}).status_code == 200
    response = client.post(url, json={"decision": "descartar"})
    assert response.status_code == 400
    assert "ya decidido" in response.json()["detail"]


def test_post_decision_desconocida_es_400_sin_decidir(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        company = _company(db, "ASTS")
        event = _seed_event(db, company)
    url = f"/api/companies/ASTS/thesis-watch/events/{event.id}/decision"
    response = client.post(url, json={"decision": "comprar-mas"})
    assert response.status_code == 400
    with sessions() as db:
        db.info["tenant_id"] = 1
        assert db.get(ThesisWatchEvent, event.id).decision is None


def test_post_compania_desconocida_es_404(client):
    response = client.post(
        "/api/companies/NOPE/thesis-watch/events/1/decision",
        json={"decision": "mantener"},
    )
    assert response.status_code == 404


def test_post_evento_inexistente_es_404(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        _company(db, "ASTS")
    response = client.post(
        "/api/companies/ASTS/thesis-watch/events/999999/decision",
        json={"decision": "mantener"},
    )
    assert response.status_code == 404


def test_post_evento_de_otra_compania_es_404_y_no_decide(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        asts = _company(db, "ASTS")
        _company(db, "MSFT")
        event = _seed_event(db, asts)
    response = client.post(
        f"/api/companies/MSFT/thesis-watch/events/{event.id}/decision",
        json={"decision": "descartar", "actor": "nico"},
    )
    assert response.status_code == 404
    with sessions() as db:
        db.info["tenant_id"] = 1
        stored = db.get(ThesisWatchEvent, event.id)
        assert stored.decision is None
        assert db.query(DecisionJournalEntry).count() == 0

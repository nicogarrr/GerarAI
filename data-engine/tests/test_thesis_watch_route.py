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

from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.alerts import router as alerts_router
from app.api.routes.thesis_watch import router
from app.core.database import Base, get_db
from app.models import (
    Company,
    DecisionJournalEntry,
    ResearchAlert,
    Tenant,
    ThesisVersion,
    ThesisWatchEvent,
    ThesisWatchItem,
)
from app.services.thesis_watch import watch_appendix_markdown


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


_LABEL = "SEC 8-K 2026-02-11: producción del módulo Lince en la fábrica Boreal."
_FILING = "Form 8‑K dated 2026-02-11: production was delayed until May."
_MARKET = "Market recap: investors are waiting as global production is delayed."


def _historical_alert(db, quote, before="confirmado", *, future=False):
    """Una fila anterior al filtro de ingesta. No crear ni entregar avisos reales."""
    company = _company(db, "FABX")
    event = _seed_event(db, company)
    item = db.get(ThesisWatchItem, event.watch_item_id)
    item.label = item.source_quote = _LABEL
    item.kind = "produccion"
    event.quote, event.state_before = quote, before
    event.created_at = datetime(2026, 2, 14, tzinfo=UTC)
    event.observed_date = date(2026, 2, 15 if future else 12)
    alert = ResearchAlert(
        tenant_id=1, company_id=company.id, alert_type="thesis_watch", severity="high",
        title=f"FABX: hito retrasa — {_LABEL}", fingerprint="old-filing",
        message=(
            f"Supuesto publicado (v3): «{_LABEL}»\nEvidencia nueva: «{quote}»\n"
            f"Estado del hito: {before} → retrasado.\nPosicion: sin posicion."
        ),
        metadata_={
            "watch_item_id": item.id, "thesis_version": 3,
            "state_before": before, "state_after": "retrasado",
            "quote": quote, "source_url": event.source_url,
            "evidence_identity": event.evidence_identity, "position": {"label": "sin posicion"},
        },
    )
    db.add(alert)
    db.flush()
    event.alert_id = alert.id
    db.commit()
    return company, item, event, alert


@pytest.mark.parametrize(("quote", "before", "future", "reading"), [
    (_MARKET, "confirmado", False, "unverified"),
    ("Five resilient stocks flash a warning as prices start to slip.", "confirmado", False, "unverified"),
    ("La producción de otra planta europea se retrasa por los aranceles.", "confirmado", False, "unverified"),
    ("Form 8-K 2026-03-14: Lince production at Boreal was delayed.", "confirmado", False, "unverified"),
    ("Form 10-Q 2026-02-11: production was delayed.", "confirmado", False, "unverified"),
    ("Form 8-K 2026-02-11: production was not delayed.", "confirmado", False, "unverified"),
    ("", "confirmado", False, "unverified"),
    (_FILING, "confirmado", True, "unverified"),
    (_FILING, "retrasado", False, "unchanged"),
    (_FILING, "confirmado", False, None),
    ("La producción de Lince en Boreal se retrasa un trimestre.", "confirmado", False, None),
])
def test_historical_watch_reads(client, sessions, quote, before, future, reading):
    client.app.include_router(alerts_router, prefix="/api/alerts")
    with sessions() as db:
        db.info["tenant_id"] = 1
        company, item, event, alert = _historical_alert(db, quote, before, future=future)
    inbox = client.get("/api/alerts/inbox?priority_only=false").json()
    priority = client.get("/api/alerts/inbox").json()
    recent = client.get("/api/alerts").json()
    timeline = client.get("/api/companies/FABX/thesis-watch").json()
    with sessions() as db:
        db.info["tenant_id"] = 1
        markdown = watch_appendix_markdown(db, company, db.get(ThesisVersion, item.thesis_version_id))
        stored = db.get(ResearchAlert, alert.id)
        assert (stored.title, stored.message, stored.metadata_) == (alert.title, alert.message, alert.metadata_)
        assert db.get(ThesisWatchItem, item.id).state == "retrasado"
        assert db.get(ThesisWatchEvent, event.id).decision is None

    assert inbox["open_count"] == priority["open_count"]
    assert len(inbox["items"]) == len(priority["items"]) == len(recent) == 1
    for row in (recent[0], inbox["items"][0], priority["items"][0]):
        assert row["id"] == alert.id and row["severity"] == "high" and row["status"] == "open"
        assert row["source_url"] == event.source_url and quote in row["message"]
        if reading:
            assert "hito retrasa" not in row["title"]
            assert "→" not in row["message"]
            assert event.observed_date.isoformat() in row["message"]
            assert "v3" in row["message"] and "sin posicion" in row["message"]
            assert row["metadata"]["watch_reading"] == reading
        else:
            assert (row["title"], row["message"]) == (alert.title, alert.message)
    assert timeline["pending_change"] is True
    assert timeline["items"][0].get("needs_review", False) == (reading == "unverified")
    history = timeline["events"][0]
    assert history.get("reading") == reading
    assert history["quote"] == quote and history["source_url"] == event.source_url
    assert history["observed_date"] == event.observed_date.isoformat()
    assert event.source_url in markdown and quote in markdown and event.observed_date.isoformat() in markdown
    if reading:
        assert " -> " not in markdown
        assert ("Por revisar" if reading == "unverified" else "Sin cambio de estado") in markdown
    else:
        assert "confirmado -> retrasado" in markdown


def test_newer_linked_evidence_restores_state_not_old_certainty(client, sessions):
    with sessions() as db:
        db.info["tenant_id"] = 1
        company, item, _, _ = _historical_alert(db, _MARKET)
        item.state = "confirmado"
        db.add(ThesisWatchEvent(
            tenant_id=1, company_id=company.id, watch_item_id=item.id, evidence_identity="new",
            relation="confirma", quote="Form 8-K 2026-02-11: production of Lince at Boreal is confirmed.",
            state_before="retrasado", state_after="confirmado", created_at=datetime(2026, 2, 15, tzinfo=UTC),
        ))
        db.commit()
    timeline = client.get("/api/companies/FABX/thesis-watch").json()
    assert timeline["items"][0]["state"] == "confirmado"
    assert not timeline["items"][0].get("needs_review")
    assert [row.get("reading") for row in timeline["events"]] == ["unverified", None]


def test_missing_event_and_null_metadata_never_justify_a_transition(client, sessions):
    client.app.include_router(alerts_router, prefix="/api/alerts")
    with sessions() as db:
        db.info["tenant_id"] = 1
        _, _, event, alert = _historical_alert(db, _FILING)
        event.alert_id = None
        alert.metadata_ = {"source_url": event.source_url, "watch_item_id": None, "quote": None}
        db.commit()
    row, = client.get("/api/alerts").json()
    assert row["metadata"]["watch_reading"] == "unverified"
    assert row["source_url"] == event.source_url
    assert "→" not in row["message"] and "None" not in row["message"]


def test_mixed_page_reads_watch_evidence_once_and_only_for_its_company(client, sessions):
    client.app.include_router(alerts_router, prefix="/api/alerts")
    with sessions() as db:
        db.info["tenant_id"] = 1
        company, _, _, alert = _historical_alert(db, _MARKET)
        other = _company(db, "OTHR")
        foreign = _seed_event(db, other)
        stale = ResearchAlert(
            tenant_id=1, company_id=company.id, alert_type="thesis_watch", severity="high",
            title="FABX: hito retrasa — antiguo", fingerprint="foreign-link", message="antiguo",
            metadata_={"source_url": "https://example.com/retained"},
        )
        price = ResearchAlert(
            tenant_id=1, company_id=company.id, alert_type="price_above", severity="high",
            title="Precio", fingerprint="price-control", message="Precio sin modificar",
        )
        db.add_all([stale, price])
        db.flush()
        foreign.alert_id = stale.id
        foreign.quote = "Private text for another company"
        db.commit()
        engine = db.get_bind()

    statements = []

    @sa.event.listens_for(engine, "before_cursor_execute")
    def capture(_conn, _cursor, statement, *_):
        statements.append(statement.lower())

    body = client.get("/api/alerts/inbox?priority_only=false").json()
    assert body["total"] == body["open_count"]["open"] == 3
    assert sum("from thesis_watch_events" in statement for statement in statements) == 1
    assert not any(sql.lstrip().startswith(("insert ", "update ", "delete ")) for sql in statements)
    by_id = {row["id"]: row for row in body["items"]}
    assert by_id[alert.id]["metadata"]["watch_reading"] == "unverified"
    assert by_id[stale.id]["metadata"]["watch_reading"] == "unverified"
    assert by_id[stale.id]["source_url"] == "https://example.com/retained"
    assert "Private text" not in str(body) and "BlueBird" not in str(body)
    assert by_id[price.id]["message"] == price.message
    assert "watch_reading" not in by_id[price.id]["metadata"]

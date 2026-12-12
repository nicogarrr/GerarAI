"""Tesis viva al dia: hitos operativos para todas las empresas.

Fixture dorado ASTS con noticia grabada (texto/URL/fecha fijos, sin red):
la tesis publicada declara produccion -> lanzamiento; llega evidencia de
retraso, se crea UN evento con cita exacta, la misma evidencia sindicada no
duplica ni reabre el aviso cerrado, y solo evidencia nueva crea el segundo.
Segundo caso no-ASTS (permiso) y caso flag apagado = cero items/eventos.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Claim,
    Company,
    DecisionJournalEntry,
    Position,
    ResearchAlert,
    ResearchReview,
    ThesisVersion,
    ThesisWatchEvent,
    ThesisWatchItem,
)
from app.services.thesis_watch import (
    decide_watch_event,
    derive_watch_items,
    evaluate_watch_evidence,
    watch_timeline,
)

# Noticia grabada (hechos verificados 2026-12-12, hechos-asts.md): BB14-16 en
# Cabo desde septiembre esperando fecha de SpaceX (8-K 2026-11-09).
ASTS_NEWS = (
    "AST SpaceMobile said BlueBirds 14, 15, and 16 shipped to Cape Canaveral "
    "in September 2026 awaiting SpaceX launch date confirmation. "
    "The company added that it is now expected to be launch-constrained."
)
ASTS_URL = "https://www.boardroomalpha.com/sec/asts-8-k-2026-11-09-0001193125-26-453758/asts-ex99_1.htm"
# Segunda evidencia distinta (10-dic): BB17 llego a Cabo, BB18 salio de Texas.
ASTS_NEWS_2 = (
    "BlueBird 17 just pulled into Cape Canaveral and BlueBird 18 just rolled "
    "out of Texas, the company confirmed in its production update."
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker="ASTS"):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="Industrials", industry="Space", company_type="operating",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _published_thesis(db, company, claims, version=3):
    thesis = ThesisVersion(
        company_id=company.id, version=version, status="published",
        thesis_markdown="# Tesis", executive_summary="Resumen", rating="watch",
    )
    db.add(thesis)
    db.flush()
    for statement in claims:
        db.add(Claim(
            company_id=company.id, thesis_version_id=thesis.id,
            statement=statement, materiality_score=8,
        ))
    db.commit()
    return thesis


def _asts(db):
    company = _company(db)
    thesis = _published_thesis(db, company, [
        "La produccion de la fabrica alcanzara seis satelites por mes en diciembre de 2026.",
        "El lanzamiento de los BlueBird 14, 15 y 16 esta previsto en Q4 2026.",
    ])
    return company, thesis


def test_asts_golden_un_evento_sin_reapertura_y_segundo_solo_evidencia_nueva(db):
    company, thesis = _asts(db)
    items = derive_watch_items(db, thesis, force=True)
    kinds = {item.kind for item in items}
    assert {"produccion", "lanzamiento"} <= kinds
    launch = next(item for item in items if item.kind == "lanzamiento")
    assert launch.depends_on_watch_key == "produccion"
    assert launch.expected_window  # ventana declarada, no inventada

    events = evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL,
        observed_date=date(2026, 11, 9), force=True,
    )
    assert len(events) == 1
    event = events[0]
    assert event.relation == "retrasa"
    assert "awaiting SpaceX launch date confirmation" in event.quote
    assert event.state_after == "retrasado"
    alerts = list(db.scalars(select(ResearchAlert)).all())
    assert len(alerts) == 1
    assert alerts[0].metadata_["evidence_identity"] == event.evidence_identity

    # Misma evidencia sindicada en otra URL: ni evento ni aviso nuevos.
    assert evaluate_watch_evidence(
        db, company, text=ASTS_NEWS,
        source_url="https://example.com/sindicada/asts", force=True,
    ) == []
    assert len(list(db.scalars(select(ThesisWatchEvent)).all())) == 1

    # Decision mantener: journal + aviso/revision cerrados, con peso.
    db.add(Position(
        company_id=company.id, quantity=Decimal("10"),
        market_value=Decimal("1000"), currency="USD", base_currency="EUR",
    ))
    db.commit()
    result = decide_watch_event(db, event.id, decision="mantener", actor="nico")
    assert result["position"]["held"] is True
    journal = db.get(DecisionJournalEntry, result["journal_id"])
    assert "awaiting SpaceX launch date confirmation" in journal.rationale
    assert db.get(ResearchAlert, event.alert_id).status == "resolved"
    assert db.get(ResearchReview, event.review_id).status == "resolved"

    # Reevaluar la misma evidencia tras cerrar: no reabre.
    assert evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL, force=True,
    ) == []
    assert db.get(ResearchAlert, event.alert_id).status == "resolved"

    # Evidencia nueva distinta: segundo evento.
    events2 = evaluate_watch_evidence(
        db, company, text=ASTS_NEWS_2,
        source_url="https://www.linkedin.com/posts/ast-spacemobile",
        observed_date=date(2026, 12, 10), force=True,
    )
    assert len(events2) == 1
    assert events2[0].relation == "confirma"

    timeline = watch_timeline(db, company, force=True)
    assert timeline["thesis_version"] == 3
    assert len(timeline["events"]) == 2
    assert timeline["events"][0]["assumption"]  # supuesto publicado literal


def test_actualizar_deja_borrador_vn_mas_1_sin_publicar(db):
    company, _thesis = _asts(db)
    event = evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL, force=True,
    )[0]
    result = decide_watch_event(db, event.id, decision="actualizar", actor="nico")
    assert result["draft_version"] == 4
    draft = db.get(ThesisVersion, result["draft_version_id"])
    assert draft.status == "draft"
    assert "Cambio pendiente de incorporar" in draft.thesis_markdown
    assert "awaiting SpaceX" in draft.thesis_markdown


def test_caso_no_asts_permiso_farmaceutico(db):
    company = _company(db, ticker="PHAR")
    thesis = _published_thesis(db, company, [
        "La aprobacion regulatoria de la FDA se espera en Q2 2027 y sostiene los ingresos.",
    ], version=1)
    items = derive_watch_items(db, thesis, force=True)
    assert [item.kind for item in items] == ["permiso"]
    events = evaluate_watch_evidence(
        db, company,
        text="The FDA approval was delayed and the regulatory review will slip to late 2027.",
        source_url="https://example.com/fda-delay", force=True,
    )
    assert len(events) == 1
    assert events[0].relation == "retrasa"
    # Sin posicion: se dice, no se inventa un 0.
    result = decide_watch_event(db, events[0].id, decision="descartar")
    assert result["position"]["label"] == "sin posicion"


def test_flag_apagado_cero_items_y_cero_eventos(db):
    company, thesis = _asts(db)
    # Sin force y con el flag por defecto (apagado): comportamiento actual.
    assert derive_watch_items(db, thesis) == []
    assert evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL,
    ) == []
    assert list(db.scalars(select(ThesisWatchItem)).all()) == []
    assert list(db.scalars(select(ThesisWatchEvent)).all()) == []


def test_sin_hitos_declarados_no_se_inventa_nada(db):
    company = _company(db, ticker="ZZZZ")
    thesis = _published_thesis(db, company, [
        "El margen bruto es estable y el balance es conservador.",
    ], version=1)
    assert derive_watch_items(db, thesis, force=True) == []
    timeline = watch_timeline(db, company, force=True)
    assert timeline["items"] == []
    assert "sin hitos declarados" in timeline["note"]

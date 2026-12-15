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
    position_snapshot,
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


def test_flag_apagado_cero_items_y_cero_eventos(db, monkeypatch):
    company, thesis = _asts(db)
    # El valor por defecto puede cambiar; aquí probamos explícitamente apagado.
    monkeypatch.setattr("app.services.thesis_watch.watch_enabled", lambda: False)
    assert derive_watch_items(db, thesis) == []
    assert evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL,
    ) == []
    assert list(db.scalars(select(ThesisWatchItem)).all()) == []
    assert list(db.scalars(select(ThesisWatchEvent)).all()) == []


@pytest.mark.parametrize("headline", [
    "Market recap: investors are waiting as global production is delayed.",
    "La producción de otra planta europea se retrasa por los aranceles.",
    "The 10-Q reports production is delayed at a different plant.",
    "An unrelated 8-K states that factory production was delayed.",
    "The 8-K dated 2026-03-14 states that factory production was delayed.",
])
def test_resumen_ajeno_no_revoca_un_hito_de_filing_confirmado(db, headline):
    company = _company(db, ticker="FABX")
    thesis = _published_thesis(db, company, [
        "SEC 8-K 2026-02-11: producción del módulo Lince en la fábrica Boreal.",
    ])
    initial = evaluate_watch_evidence(
        db, company,
        text="Form 8-K 2026-02-11: production of Lince at Boreal is confirmed.",
        source_url="https://example.com/issuer/8-k", force=True,
    )
    assert len(initial) == 1
    item = derive_watch_items(db, thesis, force=True)[0]
    assert item.state == "confirmado"
    result = evaluate_watch_evidence(
        db, company, text=headline,
        source_url="https://example.com/market/roundup", force=True,
    )
    assert result == []
    assert item.state == "confirmado"
    assert db.query(ThesisWatchEvent).count() == 1
    assert db.query(ResearchReview).count() == 1
    assert db.query(ResearchAlert).filter_by(severity="high").count() == 0


def test_titular_generico_no_cambia_un_hito_aunque_comparta_categoria(db):
    company, _ = _asts(db)
    assert evaluate_watch_evidence(
        db, company, text="Market recap: investors are waiting as global production is delayed.",
        source_url="https://example.com/market/overview", force=True,
    ) == []
    assert db.query(ResearchAlert).count() == 0


@pytest.mark.parametrize("headline", [
    "La producción de Lince en Boreal se retrasa un trimestre.",
    "Form 8‑K dated 2026-02-11: production was delayed until May.",
])
def test_seguimiento_del_mismo_proyecto_o_del_mismo_formulario(db, headline):
    company = _company(db, ticker="FABY")
    _published_thesis(db, company, [
        "SEC 8-K 2026-02-11: producción del módulo Lince en la fábrica Boreal.",
    ])
    result = evaluate_watch_evidence(
        db, company, text=headline,
        source_url="https://example.com/issuer/update", force=True,
    )
    assert len(result) == 1
    assert result[0].relation == "retrasa"


def test_sin_hitos_declarados_no_se_inventa_nada(db):
    company = _company(db, ticker="ZZZZ")
    thesis = _published_thesis(db, company, [
        "El margen bruto es estable y el balance es conservador.",
    ], version=1)
    assert derive_watch_items(db, thesis, force=True) == []
    timeline = watch_timeline(db, company, force=True)
    assert timeline["items"] == []
    assert "sin hitos declarados" in timeline["note"]


def test_misma_cita_por_otra_via_con_accession_no_duplica_ni_reabre(db):
    company, _thesis = _asts(db)
    events = evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL, force=True,
    )
    assert len(events) == 1
    # La misma cita reingerida como filing (accession) o documento
    # (checksum) es la misma evidencia: ni segundo evento ni reapertura.
    assert evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, accession="0001193125-26-453758",
        force=True,
    ) == []
    assert evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, checksum="abc123", force=True,
    ) == []
    assert len(list(db.scalars(select(ThesisWatchEvent)).all())) == 1
    assert len(list(db.scalars(select(ResearchAlert)).all())) == 1


def test_aviso_lleva_importe_y_peso_de_cartera(db):
    company, _thesis = _asts(db)
    other = _company(db, ticker="OTRA")
    db.add(Position(
        company_id=company.id, quantity=Decimal("10"),
        market_value=Decimal("1000"), currency="USD", base_currency="USD",
    ))
    db.add(Position(
        company_id=other.id, quantity=Decimal("10"),
        market_value=Decimal("3000"), currency="USD", base_currency="USD",
    ))
    db.commit()
    events = evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL, force=True,
    )
    assert len(events) == 1
    alert = db.get(ResearchAlert, events[0].alert_id)
    assert alert.metadata_["position"]["weight"] == 0.25
    assert alert.metadata_["position"]["complete"] is True
    assert "25.00% de la cartera" in alert.message


def test_peso_sin_valorar_nunca_cero_y_denominador_parcial_declarado(db):
    company, _thesis = _asts(db)
    other = _company(db, ticker="OTRA")
    # Propia en suspension: market_value=0 es centinela, no un 0,00 %.
    db.add(Position(
        company_id=company.id, quantity=Decimal("10"),
        market_value=Decimal("0"), currency="USD", base_currency="USD",
        valuation_hold_reason="split sin precio verificado",
    ))
    db.add(Position(
        company_id=other.id, quantity=Decimal("10"),
        market_value=Decimal("3000"), currency="USD", base_currency="USD",
    ))
    db.commit()
    snap = position_snapshot(db, company.id)
    assert snap["held"] is True
    assert snap["value"] is None and snap["weight"] is None
    assert "sin valorar" in snap["label"]
    # La otra posicion pesa sobre la cartera valorada, declarado parcial.
    snap_other = position_snapshot(db, other.id)
    assert snap_other["weight"] == 1.0
    assert snap_other["complete"] is False
    assert snap_other["excluded_positions"] == 1
    assert "cartera valorada" in snap_other["label"]


def test_decision_idempotente_y_no_cambiable_con_la_misma_evidencia(db):
    company, _thesis = _asts(db)
    event = evaluate_watch_evidence(
        db, company, text=ASTS_NEWS, source_url=ASTS_URL, force=True,
    )[0]
    first = decide_watch_event(db, event.id, decision="mantener", actor="nico")
    again = decide_watch_event(db, event.id, decision="mantener", actor="nico")
    assert again["already_decided"] is True
    assert again["journal_id"] == first["journal_id"]
    assert len(list(db.scalars(select(DecisionJournalEntry)).all())) == 1
    with pytest.raises(ValueError, match="ya decidido"):
        decide_watch_event(db, event.id, decision="descartar", actor="nico")
    assert len(list(db.scalars(select(DecisionJournalEntry)).all())) == 1


def test_hito_metrica_de_invalidacion_casa_solo_con_evidencia_suya(db):
    # Regresion r31: KIND_TERMS no tiene "metrica", asi que el hito de
    # invalidacion (materialidad 7) no podia casar nunca con evidencia.
    company = _company(db, ticker="DEUD")
    thesis = _published_thesis(db, company, [], version=1)
    thesis.invalidation_criteria = [
        "Deuda neta sobre EBITDA por encima de tres veces invalida la tesis."
    ]
    db.commit()
    items = derive_watch_items(db, thesis, force=True)
    assert [item.kind for item in items] == ["metrica"]

    # Evidencia ajena con relacion pero sin solape: ningun evento.
    assert evaluate_watch_evidence(
        db, company,
        text="El lanzamiento del cohete fue cancelado por la agencia espacial ayer.",
        source_url="https://example.com/ajena", force=True,
    ) == []

    # Evidencia de la propia metrica: evento con cita exacta.
    events = evaluate_watch_evidence(
        db, company,
        text="La deuda neta y el EBITDA quedaron confirmado en el informe trimestral.",
        source_url="https://example.com/deuda", force=True,
    )
    assert len(events) == 1
    assert events[0].relation == "confirma"
    assert "deuda neta" in events[0].quote.lower()


def test_hito_otro_no_casa_con_evidencia_ajena(db):
    # Regresion r31: un catalizador "otro" casaba con cualquier frase con
    # relacion, incluso con cero solape con lo declarado.
    company = _company(db, ticker="RESU")
    thesis = _published_thesis(db, company, [], version=1)
    thesis.catalysts = [{"title": "Resultados del segundo trimestre fiscal"}]
    db.commit()
    items = derive_watch_items(db, thesis, force=True)
    assert [item.kind for item in items] == ["otro"]

    assert evaluate_watch_evidence(
        db, company,
        text="El lanzamiento del cohete fue cancelado por la agencia espacial ayer.",
        source_url="https://example.com/ajena", force=True,
    ) == []
    assert list(db.scalars(select(ThesisWatchEvent)).all()) == []

    events = evaluate_watch_evidence(
        db, company,
        text="La publicacion de resultados del segundo trimestre se retrasa hasta agosto.",
        source_url="https://example.com/resultados", force=True,
    )
    assert len(events) == 1
    assert events[0].relation == "retrasa"

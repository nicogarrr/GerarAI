"""Puerta de completitud del informe de tesis (encendida por defecto).

Con el flag apagado el memo es idéntico al actual. Encendido, una versión
sin bloques núcleo se rotula «borrador incompleto» con los faltantes y
dónde se buscaron (y los metadatos de portada lo llevan para el PDF);
una completa lo declara sin rótulo de borrador. En borrador sin publicar
y en conocimiento/audio (sin posición ni metadatos) la puerta no actúa.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    Claim,
    ClaimEvidence,
    Company,
    Document,
    Portfolio,
    Position,
    SourceAudit,
    ThesisSection,
    ThesisVersion,
)
from app.models.entities import FundamentalModelVersion
from app.services import thesis_completeness, thesis_memo, thesis_pdf_service
from app.services.thesis_completeness import evaluate_thesis_completeness
from app.services.thesis_memo import build_memo_markdown

TABLES = [
    Company.__table__, ThesisVersion.__table__, ThesisSection.__table__,
    Claim.__table__, ClaimEvidence.__table__, SourceAudit.__table__,
    FundamentalModelVersion.__table__, Portfolio.__table__,
    Position.__table__, Document.__table__,
]

COMPLETE_MARKDOWN = """# Tesis

## 4. Últimos resultados
Ventas y beneficio del último ejercicio, con fuente oficial.

## 5. Histórico financiero
Serie de cinco ejercicios de ventas y márgenes.

## 6. Flujo de caja libre
FCF e inversión por ejercicio.

## 7. Balance
Caja neta y deuda por ejercicio.

## 11. Riesgos
Riesgos de divisa, consumo y ejecución.

## 18. Qué vigilar
Hitos: resultados, apertura de tiendas y cuello de capacidad.
"""


def _db(*, markdown="# Tesis\n\n## 1. Resumen\nTexto.", sourced_claims=1,
        total_claims=1, catalysts=None, with_position=True):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=TABLES)
    db = Session(engine)
    db.info["tenant_id"] = 1
    company = Company(
        ticker="ITX.MC", name="Inditex", exchange="BME", currency="EUR",
        sector="Consumo", industry="Textil", company_type="standard",
        valuation_model="multiples", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=3, status="published", rating="hold",
        thesis_markdown=markdown,
        executive_summary="Resumen.", hypothesis="Hipotesis.",
        catalysts=catalysts if catalysts is not None else [
            {"label": "Resultados FY2026", "date": "2027-03-10", "confirmed": True}
        ],
        invalidation_criteria=["Margen bruto bajo el 55 %."],
        scenario_probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25},
        bear_value=Decimal("40"), base_value=Decimal("50"),
        bull_value=Decimal("60"), expected_value=Decimal("50"),
        current_price=Decimal("55"), margin_of_safety=Decimal("-0.1"),
        data_confidence_score=90, source_coverage_score=85,
        red_team_score=70, valuation_risk_score=65,
        input_fingerprint="huella-1",
    )
    thesis.created_at = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
    thesis.updated_at = thesis.created_at
    db.add(thesis)
    db.flush()
    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="t",
        algorithm_version="t", framework_key="multiples", horizon_years=5,
        status="ok", publishable=True, input_fingerprint="huella-1",
        forecast_fingerprint="f", market_snapshot_fingerprint="m",
        valuation_snapshot_fingerprint="v",
    ))
    for i in range(total_claims):
        claim = Claim(company_id=company.id, thesis_version_id=thesis.id,
                      statement=f"Afirmación {i}.", claim_type="thesis")
        db.add(claim)
        db.flush()
        if i < sourced_claims:
            db.add(ClaimEvidence(
                claim_id=claim.id, source_url="https://example.com/resultados",
                source_tier="primary", summary="Nota oficial",
                quote="Cita exacta registrada.",
            ))
    if with_position:
        portfolio = Portfolio(name="Principal", base_currency="EUR")
        db.add(portfolio)
        db.flush()
        db.add(Position(
            portfolio_id=portfolio.id, company_id=company.id,
            quantity=Decimal("100"), average_cost=Decimal("40"),
            market_price=Decimal("55"), market_value=Decimal("5500"),
            currency="EUR", base_currency="EUR",
            market_value_native=Decimal("5500"),
            market_value_base=Decimal("5500"),
            unrealized_pnl_base=Decimal("1500"),
            as_of=date(2026, 12, 11),
        ))
    db.commit()
    return db, company, thesis


def _enable(monkeypatch):
    monkeypatch.setattr(thesis_memo, "completeness_gate_enabled", lambda: True)
    monkeypatch.setattr(thesis_pdf_service, "completeness_gate_enabled", lambda: True)
    # Aislamiento: estandar profesional y barrido nacen encendidos desde
    # 2026-12-15 y anadirian sus propios faltantes a este memo.
    for module in (thesis_memo, thesis_pdf_service):
        monkeypatch.setattr(module, "professional_standard_enabled", lambda: False)
        monkeypatch.setattr(module, "discovery_sweep_enabled", lambda: False)


def test_flag_apagado_y_memo_sin_puerta(monkeypatch):
    monkeypatch.setattr(
        thesis_completeness, "get_settings",
        lambda: SimpleNamespace(thesis_completeness_gate_enabled=False),
    )
    assert thesis_completeness.completeness_gate_enabled() is False
    for module in (thesis_memo, thesis_pdf_service):
        monkeypatch.setattr(module, "completeness_gate_enabled", lambda: False)
        monkeypatch.setattr(module, "professional_standard_enabled", lambda: False)
        monkeypatch.setattr(module, "discovery_sweep_enabled", lambda: False)
    db, company, thesis = _db()
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    assert "Completitud del informe" not in memo
    assert "BORRADOR INCOMPLETO" not in memo
    assert '"completeness"' not in memo


def test_incompleta_se_rotula_con_faltantes_y_donde_se_busco(monkeypatch):
    _enable(monkeypatch)
    # Sin finanzas/riesgos en el análisis, 1/2 afirmaciones con fuente y
    # catalizador sin fecha: faltan finanzas, fuentes, hitos y riesgos.
    db, company, thesis = _db(
        sourced_claims=1, total_claims=2,
        catalysts=[{"label": "Algún día"}],
    )
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    assert "## Completitud del informe" in memo
    assert "BORRADOR INCOMPLETO" in memo
    assert "no se presenta como informe profesional completo" in memo
    for label in (
        "Finanzas (resultados, histórico, caja y balance)",
        "Fuentes por afirmación y bibliografía",
        "Hitos y cuellos de botella",
        "Riesgos e invalidación",
    ):
        assert f"| {label} | FALTA:" in memo
    assert "1/2 afirmaciones con fuente enlazable" in memo
    assert "Dónde se buscó" in memo
    # Veredicto y posición sí están: se dice presente, no se inventa faltante.
    assert "| Veredicto y valoración por escenarios | presente:" in memo
    assert "| Posición declarada | presente:" in memo
    # La portada del PDF recibe el mismo veredicto en metadatos.
    raw = memo.split("<!-- gerarai-pdf:", 1)[1].split(" -->", 1)[0]
    meta = json.loads(raw)
    assert meta["completeness"]["complete"] is False
    assert meta["completeness"]["missing"] == [
        "finances", "sources", "milestones_bottlenecks", "risks_invalidation",
    ]
    # Las cifras publicadas no se ocultan: son las de la ficha.
    assert "## Valoración y escenarios" in memo


def test_completa_lo_declara_sin_rotulo_de_borrador(monkeypatch):
    _enable(monkeypatch)
    db, company, thesis = _db(markdown=COMPLETE_MARKDOWN)
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True
    )
    assert report.complete, [(b.key, b.detail_es) for b in report.missing]
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    assert "## Completitud del informe" in memo
    assert "Bloques núcleo presentes" in memo
    assert "BORRADOR INCOMPLETO" not in memo
    raw = memo.split("<!-- gerarai-pdf:", 1)[1].split(" -->", 1)[0]
    assert json.loads(raw)["completeness"]["complete"] is True


def test_sin_posicion_declarada_cierra_el_bloque(monkeypatch):
    _enable(monkeypatch)
    db, company, thesis = _db(markdown=COMPLETE_MARKDOWN, with_position=False)
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True
    )
    assert report.complete
    position = next(b for b in report.blocks if b.key == "position")
    assert "seguimiento" in position.detail_es


def test_borrador_y_conocimiento_no_llevan_puerta(monkeypatch):
    _enable(monkeypatch)
    db, company, thesis = _db()
    draft = build_memo_markdown(db, company, thesis, draft=True, pdf_metadata=True)
    assert "Completitud del informe" not in draft
    assert '"completeness"' not in draft
    # Conocimiento/audio: sin posición ni metadatos, la puerta no actúa.
    knowledge = build_memo_markdown(db, company, thesis)
    assert "Completitud del informe" not in knowledge


def test_pdf_backend_incompleto_se_rotula(monkeypatch):
    _enable(monkeypatch)
    db, company, thesis = _db()
    captured = {}

    def fake_build(data, **kwargs):
        captured["data"] = data
        captured["kwargs"] = kwargs
        return b"%PDF-fake"

    monkeypatch.setattr(thesis_pdf_service, "build_thesis_pdf", fake_build)
    monkeypatch.setattr(
        thesis_pdf_service, "_build_decision_summary", lambda *a: ["Resumen."]
    )
    content, _filename = thesis_pdf_service.export_thesis_pdf_for_ticker(db, "ITX.MC")
    assert content == b"%PDF-fake"
    summary = captured["data"].decision_summary
    # Legibilidad (encendida por defecto) puede anteponer su propio rotulo.
    joined = " ".join(summary)
    assert "BORRADOR INCOMPLETO" in joined
    assert "Finanzas" in joined
    assert "buscado en" in joined

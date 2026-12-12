"""Memo de tesis completo para PDF: posicion/peso, sensibilidad, fuentes y metadatos.

La descarga del propio usuario lleva su posicion y peso en cartera (solo con
contexto de tenant), la sensibilidad es aritmetica etiquetada sobre cifras
persistidas, las fuentes llevan cita exacta y enlace, y los metadatos de
portada solo viajan cuando la ruta pide la variante PDF. Sin esas opciones
(conocimiento/audio) nada de eso aparece: la cartera es privada.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    Claim,
    ClaimEvidence,
    Company,
    Portfolio,
    Position,
    SourceAudit,
    ThesisSection,
    ThesisVersion,
)
from app.models.entities import FundamentalModelVersion
from app.services.thesis_memo import build_memo_markdown
from app.valuation.margin_convention import MARGIN_OF_SAFETY_CONVENTION

TABLES = [
    Company.__table__,
    ThesisVersion.__table__,
    ThesisSection.__table__,
    Claim.__table__,
    ClaimEvidence.__table__,
    SourceAudit.__table__,
    FundamentalModelVersion.__table__,
    Portfolio.__table__,
    Position.__table__,
]


def _db(with_position: bool = True):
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
    other = Company(
        ticker="SAN.MC", name="Santander", exchange="BME", currency="EUR",
        sector="Banca", industry="Banca", company_type="standard",
        valuation_model="multiples", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add_all([company, other])
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=3, status="published", rating="hold",
        thesis_markdown="# Tesis\n\n## 1. Resumen\nTexto.",
        executive_summary="Resumen.", hypothesis="Hipotesis.",
        catalysts=[], invalidation_criteria=["Margen bajo."],
        scenario_probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25},
        bear_value=Decimal("40"), base_value=Decimal("50"),
        bull_value=Decimal("60"), expected_value=Decimal("50"),
        current_price=Decimal("55"), margin_of_safety=Decimal("-0.1"),
        data_confidence_score=90, source_coverage_score=85,
        red_team_score=70, valuation_risk_score=65,
        input_fingerprint="huella-1",
        valuation_basis={
            "price_as_of": "2026-12-11",
            "margin_of_safety_convention": MARGIN_OF_SAFETY_CONVENTION,
        },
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
    claim = Claim(company_id=company.id, thesis_version_id=thesis.id,
                  statement="Ventas de 39.864 millones.", claim_type="thesis")
    db.add(claim)
    db.flush()
    evidence = ClaimEvidence(
        claim_id=claim.id, source_url="https://example.com/resultados",
        source_tier="primary", summary="Nota oficial",
        quote="Las ventas crecieron un 3,2%",
    )
    evidence.created_at = datetime(2026, 12, 12, 9, 5, tzinfo=UTC)
    evidence.updated_at = evidence.created_at
    db.add(evidence)
    if with_position:
        portfolio = Portfolio(name="Principal", base_currency="EUR")
        db.add(portfolio)
        db.flush()
        db.add_all([
            Position(
                portfolio_id=portfolio.id, company_id=company.id,
                quantity=Decimal("100"), average_cost=Decimal("40"),
                market_price=Decimal("55"), market_value=Decimal("5500"),
                currency="EUR", base_currency="EUR",
                market_value_native=Decimal("5500"),
                market_value_base=Decimal("5500"),
                unrealized_pnl_base=Decimal("1500"),
                as_of=date(2026, 12, 11),
                statement_as_of=date(2026, 12, 1),
            ),
            Position(
                portfolio_id=portfolio.id, company_id=other.id,
                quantity=Decimal("10"), average_cost=Decimal("4"),
                market_price=Decimal("4.5"), market_value=Decimal("45"),
                currency="EUR", base_currency="EUR",
                market_value_native=Decimal("4500"),
                market_value_base=Decimal("4500"),
                as_of=date(2026, 12, 11),
            ),
        ])
    db.commit()
    return db, company, thesis


def test_memo_completo_posicion_peso_sensibilidad_fuentes_y_metadatos():
    db, company, thesis = _db()
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    # Posicion y peso: 5.500 / (5.500 + 4.500) = 55,00 %.
    assert "## Posición y peso en cartera" in memo
    assert "| Cantidad | 100 |" in memo
    assert "| Peso en cartera | 55,00 % |" in memo
    assert "Fecha del extracto" in memo
    # Sensibilidad derivada: 40/55-1 = -27,3 %; contribuciones 10+25+15 = 50.
    assert "### Sensibilidad de escenarios (derivada)" in memo
    assert "| Bajista | 40,00 EUR | 25 % | -27,3 % | 10,00 EUR |" in memo
    assert "Suma de contribuciones: 50,00 EUR" in memo
    # Fuentes con cita exacta, nivel en espanol y enlace Markdown.
    assert "[primaria] Ventas de 39.864 millones." in memo
    assert "«Las ventas crecieron un 3,2%»" in memo
    assert "[fuente](https://example.com/resultados)" in memo
    assert "(registrada el 12 dic 2026)" in memo
    # Metodologia + disclaimer bilingue.
    assert "## Metodología y límites" in memo
    assert "Not financial advice" in memo
    # Metadatos de portada para el PDF.
    assert "<!-- gerarai-pdf:{" in memo
    assert '"ticker":"ITX.MC"' in memo
    assert '"margin_of_safety":-0.1' in memo


def test_sin_opciones_no_hay_posicion_ni_metadatos():
    """Conocimiento/audio usan el memo por defecto: la cartera no viaja."""
    db, company, thesis = _db()
    memo = build_memo_markdown(db, company, thesis)
    assert "Posición y peso en cartera" not in memo
    assert "gerarai-pdf" not in memo
    # La sensibilidad si: es aritmetica de la propia tesis, sin datos privados.
    assert "Sensibilidad de escenarios (derivada)" in memo


def test_sin_posicion_se_declara_y_sin_tenant_no_se_lee_cartera():
    db, company, thesis = _db(with_position=False)
    memo = build_memo_markdown(db, company, thesis, include_position=True)
    assert "Sin posición registrada en ITX.MC" in memo

    db2, company2, thesis2 = _db()
    db2.info.pop("tenant_id", None)
    # Sin tenant: o se declara no disponible o la lectura falla cerrada
    # (tenant_filters); en ningun caso sale la posicion de nadie.
    try:
        memo2 = build_memo_markdown(db2, company2, thesis2, include_position=True)
    except RuntimeError:
        memo2 = ""
    assert "Peso en cartera |" not in memo2
    assert "55,00 %" not in memo2


def test_borrador_no_lleva_posicion_ni_cifras_en_metadatos():
    db, company, thesis = _db()
    memo = build_memo_markdown(
        db, company, thesis, draft=True, include_position=True, pdf_metadata=True
    )
    assert "Posición y peso en cartera" not in memo
    assert '"price":null' in memo
    assert '"rating":null' in memo
    assert "Sensibilidad de escenarios" not in memo

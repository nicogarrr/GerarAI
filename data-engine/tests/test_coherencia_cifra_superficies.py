"""Contrato de cifra entre superficies (equipo 3, formato Cerebro/PDF).

La misma etiqueta debe ser la misma cifra —misma definición, divisa, fecha
y base por acción— en Cerebro, tesis en pantalla y PDF, o llevar la
diferencia rotulada. Casos que antes divergían en silencio:

- deuda neta del histórico de tesis sumaba arrendamientos siempre,
  mientras el punto de partida solo los suma bajo IFRS 16 (umbral y
  numerador del kill switch eran dos definiciones);
- el marcador de deuda neta oficial convertía un hueco en «0 M»;
- el rango de contraste por múltiplos se publicaba sin divisa cuando la
  puerta de divisa bloqueaba;
- la capitalización del Informe suponía 1 ADR = 1 ordinaria sin ratio;
- el PDF de tesis dividía el valor justo canónico de hoy entre el precio
  guardado sin comprobar divisa ni fecha.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.analyst_report import build_market
from app.services.expert_team import thesis_v2 as T
from app.services.valuation_service import _fair_value_range, _multiple_screens


def _cites(leases_in: bool) -> dict:
    return {
        "annual": {
            "revenue": {"2024": {"value": 1_000_000_000}},
            "operating_income": {"2024": {"value": 200_000_000}},
            "depreciation_amortization": {"2024": {"value": 50_000_000}},
        },
        "ifrs16_leases_in_debt": leases_in,
    }


_POINTS = {
    "total_equity": {2024: 500.0},
    "total_debt": {2024: 400.0},
    "cash_and_equivalents": {2024: 100.0},
    "short_term_investments": {2024: 50.0},
    "operating_lease_liabilities": {2024: 150.0},
}


def test_deuda_neta_historico_misma_definicion_que_punto_de_partida():
    # EBITDA 250 M. US GAAP (sin arrendamientos): (400 − 150) / 250 = 1,0x.
    us = T.history_rows(_cites(False), "ev_ebitda", _POINTS)[-1]
    assert us["net_debt_to_ebitda"] == pytest.approx(1.0)
    # IFRS 16 (con arrendamientos): (400 + 150 − 150) / 250 = 1,6x.
    ifrs = T.history_rows(_cites(True), "ev_ebitda", _POINTS)[-1]
    assert ifrs["net_debt_to_ebitda"] == pytest.approx(1.6)


def test_deuda_neta_us_gaap_no_exige_dato_de_arrendamientos():
    points = {k: v for k, v in _POINTS.items() if k != "operating_lease_liabilities"}
    row = T.history_rows(_cites(False), "ev_ebitda", points)[-1]
    assert row["net_debt_to_ebitda"] == pytest.approx(1.0)
    # Bajo IFRS 16 sin el dato no hay cifra: N/D, nunca arrendamiento 0.
    row_ifrs = T.history_rows(_cites(True), "ev_ebitda", points)[-1]
    assert row_ifrs["net_debt_to_ebitda"] is None


def test_marcador_deuda_neta_sin_cifra_no_es_cero():
    ctx = SimpleNamespace(
        debt_leases={"status": "OFICIAL", "unit": "USD", "net_debt_ex_operating_leases": None},
        margin_trend={}, non_recurring={}, own_consensus={}, company_events={},
        institutional={}, sotp={},
    )
    markers: dict[str, str] = {}
    T._extra_markers(markers, ctx, "USD")
    assert "deuda.neta_sin_alquileres" not in markers


def test_rango_contraste_sin_divisa_no_se_publica():
    screens = _multiple_screens(
        {
            "pe": {"status": "ok", "implied_value_per_share": {"p25": 90.0, "median": 101.95, "p75": 150.0},
                   "peer_stats": {"median": 25.0, "peer_set_size": 8}},
            "ev_to_sales": {"status": "ok", "implied_value_per_share": {"p25": 200.0, "median": 250.0, "p75": 300.0},
                            "peer_stats": {"median": 10.0, "peer_set_size": 6}},
        },
        1.0,
    )
    result = {"expected_value": None, "trace": {}}
    # Puerta de divisa bloqueada: componentes en divisa de cuentas, sin
    # escalar y sin divisa declarada. No hay rango publicable.
    assert _fair_value_range(result, {"screens": screens, "value_currency": None,
                                      "scale_factor_to_listing": 1.0}) is None
    # Con divisa verificada el mismo contraste sí se publica, rotulado.
    fair_range = _fair_value_range(result, {"screens": screens, "value_currency": "USD",
                                            "scale_factor_to_listing": 1.0})
    assert fair_range is not None and fair_range["currency"] == "USD"


def test_cap_informe_adr_sin_ratio_es_nd_con_motivo():
    class _P:
        def __init__(self, value, end, unit="shares"):
            self.value, self.unit, self.period_end, self.provenance = Decimal(value), unit, end, "OFICIAL"

    points = {
        "shares_outstanding": _P(800_000_000, date(2026, 9, 30)),
        "cash_and_equivalents": _P(1_000_000_000, date(2026, 9, 30), "USD"),
        "total_debt": _P(500_000_000, date(2026, 9, 30), "USD"),
    }
    market = build_market(price=Decimal("100"), price_date=date(2026, 11, 6), price_currency="USD",
                          volumes=[], points=points, adr_ratio=None, adr_ratio_unknown=True)
    assert market["market_cap"] is None
    assert market["market_cap_reason"] == "adr_ratio_unknown"
    assert market["enterprise_value"] is None
    assert market["enterprise_value_reason"] == "adr_ratio_unknown"
    # Con ratio conocido (1 ADR = 8 ordinarias) la cap es precio × acciones / 8.
    market_ok = build_market(price=Decimal("100"), price_date=date(2026, 11, 6), price_currency="USD",
                             volumes=[], points=points, adr_ratio=8.0)
    assert market_ok["market_cap"] == pytest.approx(100 * 800_000_000 / 8)


def test_pdf_potencial_solo_con_misma_divisa_y_precio_fechado(monkeypatch):
    from app.services import thesis_pdf_service as pdf

    company = SimpleNamespace(id=1, ticker="TEST", currency="EUR")
    thesis = SimpleNamespace(
        margin_of_safety=None, current_price=50.0, catalysts=[], invalidation_criteria=[],
        valuation_basis={"price_currency": "USD", "price_as_of": "2026-11-01"},
    )
    monkeypatch.setattr(
        pdf, "resolve_fair_values",
        lambda db, companies: {1: {"value": 75.0, "currency": "EUR", "label": "Motor",
                                   "method_label": None, "as_of": "2026-12-01"}},
    )
    # Valor justo en EUR frente a precio guardado en USD: sin potencial.
    summary = pdf._build_decision_summary(None, company, thesis)
    assert not any("Potencial" in line for line in summary)

    thesis.valuation_basis = {"price_currency": "EUR", "price_as_of": "2026-11-01"}
    summary = pdf._build_decision_summary(None, company, thesis)
    potencial = [line for line in summary if "Potencial" in line]
    assert len(potencial) == 1 and "2026-11-01" in potencial[0] and "EUR" in potencial[0]

    # Sin fecha del precio tampoco se cruza, aunque la divisa coincida.
    thesis.valuation_basis = {"price_currency": "EUR"}
    summary = pdf._build_decision_summary(None, company, thesis)
    assert not any("Potencial" in line for line in summary)


def test_memo_pdf_escenarios_por_adr_como_la_pantalla():
    """El memo (fuente del PDF) pinta los valores por unidad cotizada y la
    divisa declarada, igual que la pantalla de tesis: un ADR ×8 no puede
    dar en el PDF el valor por ordinaria (÷8) con la divisa de la ficha."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base, Company, ThesisVersion
    from app.services.thesis_memo import build_memo_markdown

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        company = Company(
            ticker="BABA", name="Alibaba", exchange="NYSE", currency="CNY",
            sector="Tech", industry="Internet", company_type="growth",
            valuation_model="unassigned", special_sources=[], special_risks=[],
            factor_tags=["adr:8"],
        )
        db.add(company)
        db.flush()
        from app.models import FundamentalModelVersion

        db.add(FundamentalModelVersion(
            company_id=company.id, version=1, engine_version="test", algorithm_version="test",
            framework_key="dcf", horizon_years=10, status="ok", publishable=True,
            input_fingerprint="input", forecast_fingerprint="forecast",
            market_snapshot_fingerprint="market", valuation_snapshot_fingerprint="valuation",
        ))
        thesis = ThesisVersion(
            company_id=company.id, version=1, status="published", rating="watch",
            thesis_markdown="# t", executive_summary="Resumen.",
            current_price=Decimal("100"), bear_value=Decimal("10"),
            base_value=Decimal("15"), bull_value=Decimal("20"),
            expected_value=Decimal("15"), margin_of_safety=Decimal("0.2"),
            scenario_probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25},
            valuation_basis={
                "value_per_share_basis": "ordinary_share", "adr_ratio": 8.0,
                "listed_share_values": {"bear": 80.0, "base": 120.0, "bull": 160.0, "expected": 120.0},
                "value_currency": "USD", "price_currency": "USD", "price_as_of": "2026-11-01",
            },
        )
        db.add(thesis)
        db.flush()
        memo = build_memo_markdown(db, company, thesis)
    assert "Valor (por ADR, ×8)" in memo
    assert "$120.00" in memo  # valor esperado por ADR, como la ficha
    assert "15,00 CNY" not in memo and "$15.00" not in memo


def test_cap_informe_es_la_canonica_de_la_ficha_y_ev_sale_de_ella():
    """Re-test 18-dic-2026: el Informe calculaba su capitalización
    (cierre x su recuento) y el Resumen servía la canónica: dos cifras
    para la misma empresa en la misma ficha. Con canónica comparable
    manda ella, con su fecha/fuente, y el EV se deriva de esa misma cap."""
    class _P:
        def __init__(self, value, end, unit="shares"):
            self.value, self.unit, self.period_end, self.provenance = Decimal(value), unit, end, "OFICIAL"

    points = {
        "shares_outstanding": _P(800_000_000, date(2026, 9, 30)),
        "cash_and_equivalents": _P(1_000_000_000, date(2026, 9, 30), "USD"),
        "total_debt": _P(500_000_000, date(2026, 9, 30), "USD"),
    }
    canonical = {"value": 90_000_000_000.0, "currency": "USD", "as_of": "2026-12-17",
                 "source": "FMP_profile", "basis": "vendor_reported", "derived": False}
    market = build_market(price=Decimal("100"), price_date=date(2026, 11, 6), price_currency="USD",
                          volumes=[], points=points, canonical_cap=canonical)
    # No es 100 x 800 M = 80.000 M (cálculo propio): es la canónica.
    assert market["market_cap"] == pytest.approx(90_000_000_000.0)
    assert market["market_cap_as_of"] == "2026-12-17"
    assert market["market_cap_source"] == "FMP_profile"
    assert market["market_cap_currency"] == "USD"
    # EV = cap canónica + deuda - caja del mismo cierre.
    assert market["enterprise_value"] == pytest.approx(90_000_000_000.0 + 500_000_000 - 1_000_000_000)
    # Canónica en otra divisa: no se mezcla; respaldo al cálculo propio.
    otra = build_market(price=Decimal("100"), price_date=date(2026, 11, 6), price_currency="USD",
                        volumes=[], points=points,
                        canonical_cap={**canonical, "currency": "EUR"})
    assert otra["market_cap"] == pytest.approx(100 * 800_000_000)
    assert otra["market_cap_source"] is None
    # Base diluida derivada se rotula como tal, como en la ficha.
    diluida = build_market(price=Decimal("100"), price_date=date(2026, 11, 6), price_currency="USD",
                           volumes=[], points=points,
                           canonical_cap={**canonical, "basis": "derived_net_income_over_eps FY2025"})
    assert diluida["market_cap_basis"] == "shares_diluted"

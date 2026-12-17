"""Motor de valoración: escala, negativos y PER calculable (general).

Casos representativos de la auditoría ASTS/BRK.B sin parches por ticker:
- pre-ingresos/quema: un escenario con equity no positivo es N/D explicado,
  nunca un valor/acción negativo publicado;
- holding bloqueado: el respaldo por comparables no publica una cifra de
  otra escala (30x el precio) aunque el margen de seguridad sea N/D, y un
  respaldo negativo tampoco se publica;
- rango entre métodos: un componente P/FCF de otra escala no es un extremo;
- BPA positivo: sin eps_diluted consolidado (filer por clases) el PER es
  calculable desde beneficio neto / acciones; un BPA de signo contrario al
  beneficio es de otro periodo/base y no alimenta el PER.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, FinancialFact
from app.services import valuation_service as vs
from app.services.long_term_model_service import Assumption, LongTermModelService
from app.valuation.engines.relative_multiples import _coherent_eps


def _assumption(value):
    return Assumption(value=value, unit="decimal", source_type="model_policy",
                      basis="test", source_fact_ids=[], confidence=0.8)


def _fact(metric, year, value):
    return FinancialFact(company_id=1, metric=metric, value=Decimal(str(value)),
                         unit="USD", period=f"FY{year}", fiscal_year=year,
                         source_type="seed")


ASSUMPTIONS = {
    "revenue_growth": _assumption(0.05),
    "fcf_margin": _assumption(0.2),
    "wacc": _assumption(0.09),
    "terminal_growth": _assumption(0.02),
}
SPEC = {"probability": 0.5, "probability_basis": {}, "growth": 0.05,
        "fcf_margin": 0.2, "wacc": 0.09, "terminal_growth": 0.02, "drivers": []}


def _forecast(revenue, fcf, shares=100.0):
    return [{
        "year": 2026, "revenue": revenue, "fcf_margin": fcf / revenue,
        "free_cash_flow": fcf, "shares_diluted": shares,
        "evidence": {
            "revenue": {"calculation": "prior revenue * (1 + scenario revenue growth)",
                        "source_fact_ids": []},
            "free_cash_flow": {"source_fact_ids": []},
        },
    }]


def test_escenario_equity_negativo_es_nd_explicado_no_cifra_negativa():
    # Pre-ingresos con deuda neta que se come el EV aunque el FCF terminal
    # ya sea positivo: antes value_per_share salía negativo como escenario.
    cache = {
        "revenue": [_fact("revenue", 2025, 100)],
        "net_debt": [_fact("net_debt", 2025, 1_000_000)],
        "free_cash_flow": [_fact("free_cash_flow", 2025, -500)],
        "operating_cash_flow": [_fact("operating_cash_flow", 2025, -100)],
        "capital_expenditure": [_fact("capital_expenditure", 2025, -400)],
    }
    payload = LongTermModelService()._scenario_payload(
        name="bear", spec=SPEC, forecast=_forecast(100, 10),
        assumptions=ASSUMPTIONS, fact_cache=cache, latest_year=2025,
    )
    assert payload["valuation"] is None
    assert "equity_value_not_positive" in payload["valuation_blockers"]
    assert "equity value is not positive" in payload["valuation_note"]


def test_escenario_positivo_sigue_valorando():
    cache = {
        "revenue": [_fact("revenue", 2025, 1000)],
        "net_debt": [_fact("net_debt", 2025, 200)],
        "free_cash_flow": [_fact("free_cash_flow", 2025, 200)],
        "operating_cash_flow": [_fact("operating_cash_flow", 2025, 250)],
        "capital_expenditure": [_fact("capital_expenditure", 2025, -50)],
    }
    payload = LongTermModelService()._scenario_payload(
        name="base", spec=SPEC, forecast=_forecast(1050, 210),
        assumptions=ASSUMPTIONS, fact_cache=cache, latest_year=2025,
    )
    assert payload["valuation"]["value_per_share"] > 0


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with Session(eng) as session:
        session.info["tenant_id"] = 2
        yield session
    eng.dispose()


def _company(db, ticker="HOLD"):
    company = Company(ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
                      sector="S", industry="I", company_type="operating",
                      valuation_model="unassigned", special_sources=[],
                      special_risks=[], factor_tags=[])
    db.add(company)
    db.commit()
    return company


class _Ctx:
    def __init__(self, price):
        self.current_price = price


def _insufficient(engine="holding_company"):
    return {"status": "insufficient_data", "publishable": False,
            "missing_inputs": ["holding_company_discount"],
            "base_value": None, "expected_value": None,
            "trace": {"engine": engine, "reason": "SOTP requires ..."}}


def test_holding_bloqueado_no_publica_respaldo_de_otra_escala_sin_margen(monkeypatch, db):
    # Valor FCF de otra escala/base de acciones (14993 frente a precio 500)
    # con margen N/D: el único freno era el margen y publicaba igual.
    cross = {"status": "ok", "bear_value": 12000.0, "base_value": 14993.0,
             "bull_value": 18000.0, "expected_value": 14993.0,
             "margin_of_safety": None, "headline_multiple": "pe",
             "peer_median": 15.0}
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: cross)
    out = vs._sector_fallback(db, _company(db), _Ctx(500.0), _insufficient(),
                              to_listing=None, price_currency="USD",
                              reporting_currency="USD", listing_price=500.0)
    assert out["status"] == "insufficient_data"
    assert out["base_value"] is None
    withheld = out["trace"]["sector_engine_fallback_withheld"]
    assert withheld["value_to_price_ratio"] == pytest.approx(14993.0 / 500.0)


def test_respaldo_negativo_no_se_publica_como_valor_justo(monkeypatch, db):
    cross = {"status": "ok", "bear_value": -9.0, "base_value": -2.0,
             "bull_value": 3.0, "expected_value": -1.0,
             "margin_of_safety": None, "headline_multiple": "pe",
             "peer_median": 15.0}
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: cross)
    out = vs._sector_fallback(db, _company(db), _Ctx(50.0), _insufficient(),
                              to_listing=None, price_currency="USD",
                              reporting_currency="USD", listing_price=50.0)
    assert out["status"] == "insufficient_data"
    assert out["base_value"] is None and out["expected_value"] is None


def test_rango_entre_metodos_excluye_componente_fcf_de_otra_escala():
    result = {"expected_value": 500.0, "bear_value": 400.0,
              "base_value": 500.0, "bull_value": 600.0, "trace": {}}
    cross = {"value_currency": "USD", "scale_factor_to_listing": 1.0,
             "screens": {
                 "pe": {"median": 520.0, "p25": 450.0, "p75": 590.0,
                        "label": "PER", "peer_median_multiple": 15.0},
                 "p_to_fcf": {"median": 14993.0, "p25": 12000.0, "p75": 18000.0,
                              "label": "P/FCF", "peer_median_multiple": 20.0},
             }}
    out = vs._fair_value_range(result, cross)
    assert out is not None
    assert out["high"] == 520.0
    assert [item["method"] for item in out["excluded_components"]] == ["p_to_fcf"]


def test_bpa_positivo_calculable_sin_eps_consolidado():
    # Filer por clases: beneficio y acciones sí, eps_diluted consolidado no.
    out = _coherent_eps({"net_income": 89_000_000_000.0,
                         "shares_diluted": 2_160_000_000.0})
    assert out["eps"] == pytest.approx(89_000_000_000.0 / 2_160_000_000.0)
    assert out["eps"] > 0  # PER = precio / BPA ya es calculable


def test_bpa_de_signo_contrario_al_beneficio_no_alimenta_el_per():
    # Pre-ingresos: BPA positivo de otra ventana con pérdidas reportadas.
    out = _coherent_eps({"eps": 1.5, "net_income": -300_000_000.0,
                         "shares_diluted": 300_000_000.0})
    assert out["eps"] == pytest.approx(-1.0)


def test_bpa_coherente_se_conserva():
    out = _coherent_eps({"eps": 2.0, "net_income": 200.0, "shares_diluted": 100.0})
    assert out["eps"] == 2.0

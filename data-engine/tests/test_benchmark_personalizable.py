"""Benchmarks personalizables: MSCI, europeos, renta fija y combinaciones.

La comparativa de cartera era SPY a fuego. Estos tests fijan el catálogo
cerrado (solo símbolos conocidos llegan a la fuente), la validación de
pesos sin renormalización silenciosa, la mezcla rebalanceada a diario
sobre fechas comunes y que un componente sin serie deja la comparativa
sin datos nombrándolo, nunca sustituido por otro índice.
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, MarketPrice
from app.services import portfolio_intelligence_service as svc
from app.services.benchmark_catalog import (
    COMPONENTS,
    PRESETS,
    BenchmarkSpecError,
    blend_daily_returns,
    parse_benchmark_spec,
)
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db: Session, ticker: str, currency: str = "USD") -> Company:
    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="TEST",
        currency=currency,
        sector="ETF",
        industry="ETF",
        company_type="benchmark",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _flat_prices(db: Session, company: Company, days: int, daily: float) -> None:
    price = 100.0
    start = date(2026, 1, 1)
    for i in range(days):
        price *= 1 + daily
        db.add(
            MarketPrice(
                company_id=company.id,
                date=start + timedelta(days=i),
                close=Decimal(str(round(price, 6))),
                adj_close=Decimal(str(round(price, 6))),
                source="test",
            )
        )
    db.commit()


def _portfolio(days: int, daily: float = 0.002) -> dict[date, float]:
    start = date(2026, 1, 1)
    return {start + timedelta(days=i): daily for i in range(1, days)}


# --- Catálogo ---------------------------------------------------------------


def test_catalog_covers_msci_european_and_bonds():
    for preset in (
        "msci_world",
        "msci_acwi",
        "msci_emerging",
        "msci_europe",
        "msci_eurozone",
        "eurostoxx50",
        "ibex35",
        "renta_fija_euro",
        "renta_fija_global_eur",
        "renta_fija_eeuu",
    ):
        assert preset in PRESETS
    # Índices europeos de precios: sin dividendos y declarado.
    assert COMPONENTS["^STOXX50E"].total_return is False
    assert COMPONENTS["^IBEX"].currency == "EUR"
    assert COMPONENTS["IEAG.AS"].currency == "EUR"
    assert COMPONENTS["URTH"].label.startswith("MSCI World")


def test_every_preset_weights_sum_100_and_symbols_exist():
    for preset in PRESETS.values():
        assert sum(weight for _, weight in preset.weights) == pytest.approx(100.0)
        for symbol, _ in preset.weights:
            assert symbol in COMPONENTS


def test_default_is_sp500_for_back_compat():
    spec = parse_benchmark_spec(None)
    assert spec.id == "sp500"
    assert spec.display_symbol == "SPY"
    assert parse_benchmark_spec("").id == "sp500"


def test_custom_combination_parses():
    spec = parse_benchmark_spec("custom:URTH:70,IEAG.AS:30")
    assert spec.kind == "custom"
    assert spec.weights == (("URTH", 70.0), ("IEAG.AS", 30.0))
    assert spec.display_symbol == "URTH 70 % + IEAG.AS 30 %"
    payload = spec.components_payload()
    assert [c["weight"] for c in payload] == [0.7, 0.3]
    assert payload[1]["currency"] == "EUR"


@pytest.mark.parametrize(
    "raw",
    [
        "msci_mundial",  # preset desconocido
        "custom:URTH:70,IEAG.AS:20",  # no suma 100: no se renormaliza
        "custom:URTH:0,IEAG.AS:100",  # peso cero
        "custom:URTH:-10,IEAG.AS:110",  # peso negativo / >100
        "custom:AAPL:100",  # símbolo fuera del catálogo
        "custom:URTH:50,URTH:50",  # repetido
        "custom:URTH:abc",  # peso no numérico
        "custom:",  # vacío
        "custom:SPY:20,QQQ:20,URTH:20,ACWI:20,EEM:10,IEUR:10",  # >5 componentes
    ],
)
def test_invalid_specs_are_rejected_not_repaired(raw):
    with pytest.raises(BenchmarkSpecError):
        parse_benchmark_spec(raw)


def test_blend_uses_only_common_dates_and_daily_rebalance():
    spec = parse_benchmark_spec("global_60_40")
    day = date(2026, 1, 5)
    blended = blend_daily_returns(
        spec,
        {
            "URTH": {day: 0.01, day + timedelta(days=1): 0.02},
            "IEAG.AS": {day: -0.005},  # festivo europeo al día siguiente
        },
    )
    assert blended == {day: pytest.approx(0.6 * 0.01 + 0.4 * -0.005)}


def test_blend_missing_component_is_none_not_renormalized():
    spec = parse_benchmark_spec("global_60_40")
    assert blend_daily_returns(spec, {"URTH": {date(2026, 1, 5): 0.01}}) is None


# --- Comparativa con la referencia elegida -----------------------------------


def test_msci_world_comparison(db):
    _flat_prices(db, _company(db, "URTH"), 62, 0.001)
    spec = parse_benchmark_spec("msci_world")
    returns, missing = svc._benchmark_returns(db, date(2025, 1, 1), spec)
    result = PortfolioIntelligenceService()._benchmark_comparison(
        _portfolio(62), spec, returns, missing
    )
    assert result["status"] == "calculated"
    assert result["benchmark_id"] == "msci_world"
    assert result["symbol"] == "URTH"
    assert result["benchmark_annualized"] == pytest.approx(1.001**252 - 1, rel=1e-6)
    assert result["components"][0]["label"].startswith("MSCI World")


def test_blend_comparison_math(db):
    _flat_prices(db, _company(db, "URTH"), 62, 0.002)
    _flat_prices(db, _company(db, "IEAG.AS", "EUR"), 62, 0.0)
    spec = parse_benchmark_spec("global_60_40")
    returns, missing = svc._benchmark_returns(db, date(2025, 1, 1), spec)
    result = PortfolioIntelligenceService()._benchmark_comparison(
        _portfolio(62), spec, returns, missing
    )
    assert result["status"] == "calculated"
    assert result["kind"] == "blend"
    # 60 % a +0,2 %/día y 40 % plano, rebalanceado a diario: +0,12 %/día.
    assert result["benchmark_annualized"] == pytest.approx(1.0012**252 - 1, rel=1e-4)
    assert result["methodology"] == "daily_rebalanced_blend_common_dates"


def test_missing_component_names_it_and_shows_no_numbers(db, monkeypatch):
    _flat_prices(db, _company(db, "URTH"), 62, 0.001)
    monkeypatch.setattr(svc, "_live_benchmark_prices", lambda cutoff, symbol="SPY": None)
    spec = parse_benchmark_spec("global_60_40")
    returns, missing = svc._benchmark_returns(db, date(2025, 1, 1), spec)
    assert returns is None
    assert missing == ["IEAG.AS"]
    result = PortfolioIntelligenceService()._benchmark_comparison(
        _portfolio(62), spec, returns, missing
    )
    assert result["status"] == "missing_benchmark"
    assert result["missing_components"] == ["IEAG.AS"]
    assert result["alpha_annualized"] is None


def test_live_series_used_for_non_spy_component(db, monkeypatch):
    start = date(2026, 1, 1)
    live = [
        SimpleNamespace(date=start + timedelta(days=i), adj_close=Decimal(str(100 * 1.001**i)))
        for i in range(62)
    ]
    seen: list[str] = []

    def fake_live(cutoff, symbol="SPY"):
        seen.append(symbol)
        return live

    monkeypatch.setattr(svc, "_live_benchmark_prices", fake_live)
    spec = parse_benchmark_spec("eurostoxx50")
    returns, missing = svc._benchmark_returns(db, date(2025, 1, 1), spec)
    assert seen == ["^STOXX50E"]
    assert missing == []
    assert returns is not None and len(returns) == 61


def test_beta_follows_chosen_benchmark():
    spec = parse_benchmark_spec("msci_world")
    start = date(2026, 1, 1)
    market = {start + timedelta(days=i): 0.001 * (1 if i % 2 else -1) for i in range(30)}
    portfolio = {day: 2 * value for day, value in market.items()}
    beta, trace = PortfolioIntelligenceService._beta(portfolio, spec, market)
    assert beta == pytest.approx(2.0)
    assert trace["benchmark"] == "URTH"

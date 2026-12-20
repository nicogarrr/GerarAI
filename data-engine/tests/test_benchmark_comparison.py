"""Benchmark comparison tests: portfolio vs SPY."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FXRate, MarketPrice
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _spy(db: Session) -> Company:
    company = Company(
        ticker="SPY",
        name="SPDR S&P 500",
        exchange="NYSEARCA",
        currency="USD",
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
    # Geometric series at a constant daily return.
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


def _fx_usd_eur(db: Session, *, start: date, days: int, rate: str = "0.85") -> None:
    """Tipo EUR por USD (quote USD x rate = EUR), renovado cada 7 días."""
    for offset in range(0, days + 7, 7):
        db.add(
            FXRate(
                base_currency="EUR",
                quote_currency="USD",
                rate=Decimal(rate),
                rate_date=start + timedelta(days=offset),
                source="test",
            )
        )
    db.commit()


def test_missing_benchmark_is_honest(db):
    result = PortfolioIntelligenceService()._benchmark_comparison(
        db, {date(2026, 1, 1): 0.01}, date(2025, 1, 1)
    )
    assert result["status"] == "missing_benchmark"
    assert result["alpha_annualized"] is None


def test_insufficient_overlap_is_honest(db):
    _flat_prices(db, _spy(db), 25, 0.001)
    result = PortfolioIntelligenceService()._benchmark_comparison(
        db, {date(2026, 2, 1) + timedelta(days=i): 0.001 for i in range(5)}, date(2025, 1, 1)
    )
    assert result["status"] == "insufficient_overlap"
    assert result["observations"] == 0


def test_alpha_and_information_ratio_math(db):
    company = _spy(db)
    days = 61  # solape >= 60 sesiones (MIN_ANNUALIZATION_SESSIONS) para anualizar
    start = date(2026, 1, 1)
    _flat_prices(db, company, days + 1, 0.001)  # benchmark: +0.1%/day
    _fx_usd_eur(db, start=start, days=days + 1)  # base EUR: SPY USD convertido
    # Portfolio: same dates, +0.2%/day => positive alpha.
    portfolio_returns = {start + timedelta(days=i): 0.002 for i in range(days)}
    result = PortfolioIntelligenceService()._benchmark_comparison(
        db, portfolio_returns, date(2025, 1, 1)
    )
    assert result["status"] == "calculated"
    # N+1 prices give N returns keyed by the later date; overlap is days - 1.
    assert result["observations"] == days - 1
    assert result["benchmark_annualized"] == pytest.approx(1.001**252 - 1, rel=1e-6)
    assert result["portfolio_annualized"] == pytest.approx(1.002**252 - 1, rel=1e-6)
    assert result["currency_converted"] is True
    assert result["base_currency"] == "EUR"
    assert result["native_currencies"] == ["USD"]
    assert result["alpha_annualized"] > 0
    # Constant active return => zero tracking error => information ratio null, not crash.
    assert result["tracking_error"] == pytest.approx(0.0, abs=1e-6)
    assert result["information_ratio"] is None


def test_live_spy_series_is_used_without_master_row(db, monkeypatch):
    from types import SimpleNamespace

    from app.services import portfolio_intelligence_service as svc

    start = date(2026, 1, 1)
    live = [SimpleNamespace(date=start + timedelta(days=i), adj_close=Decimal(str(100 * 1.001 ** i)))
            for i in range(61)]
    monkeypatch.setattr(svc, "_live_benchmark_prices", lambda cutoff: live)
    _fx_usd_eur(db, start=start, days=61)
    portfolio = {start + timedelta(days=i): 0.002 for i in range(1, 61)}
    result = PortfolioIntelligenceService()._benchmark_comparison(db, portfolio, date(2025, 1, 1))
    assert result["status"] == "calculated"
    assert result["observations"] == 60
    assert result["alpha_annualized"] is not None
    assert db.scalar(__import__("sqlalchemy").select(Company).where(Company.ticker == "SPY")) is None


def test_alpha_is_null_without_fx_to_convert_benchmark(db):
    """Sin FX USD->EUR no hay alfa comparable: anualizados sí, alfa no."""
    company = _spy(db)
    days = 61
    start = date(2026, 1, 1)
    _flat_prices(db, company, days + 1, 0.001)
    portfolio_returns = {start + timedelta(days=i): 0.002 for i in range(days)}
    result = PortfolioIntelligenceService()._benchmark_comparison(
        db, portfolio_returns, date(2025, 1, 1)
    )
    assert result["status"] == "calculated"
    assert result["currency_converted"] is False
    assert result["missing_fx_currencies"] == ["USD"]
    assert result["benchmark_annualized"] is not None
    assert result["alpha_annualized"] is None
    assert result["tracking_error"] is None
    assert result["information_ratio"] is None


def test_benchmark_return_includes_fx_movement(db):
    """SPY plano en USD + dólar que se aprecia: en EUR la referencia sube."""
    company = _spy(db)
    days = 61
    start = date(2026, 1, 1)
    _flat_prices(db, company, days + 1, 0.0)
    # EUR por USD de 0,80 a 0,88 (+10 %) a mitad de la ventana.
    _fx_usd_eur(db, start=start, days=30, rate="0.80")
    db.add(
        FXRate(
            base_currency="EUR",
            quote_currency="USD",
            rate=Decimal("0.88"),
            rate_date=start + timedelta(days=31),
            source="test",
        )
    )
    for offset in range(38, days + 7, 7):
        db.add(
            FXRate(
                base_currency="EUR",
                quote_currency="USD",
                rate=Decimal("0.88"),
                rate_date=start + timedelta(days=offset),
                source="test",
            )
        )
    db.commit()
    portfolio_returns = {start + timedelta(days=i): 0.0 for i in range(days)}
    result = PortfolioIntelligenceService()._benchmark_comparison(
        db, portfolio_returns, date(2025, 1, 1)
    )
    assert result["currency_converted"] is True
    # El retorno total en EUR recoge el +10 % de divisa (anualizado > 0),
    # no el 0 % nativo en USD.
    assert result["benchmark_twr"] == pytest.approx(0.10, rel=1e-6)
    assert result["alpha_annualized"] < 0


@pytest.mark.parametrize(
    ("holding", "quote", "snapshot", "expected_currency"),
    [
        ("USD", "USD", None, "USD"),  # La valoración de hoy en EUR no convierte la serie.
        ("EUR", "USD", None, "USD"),  # Manda la unidad de los cierres.
        ("USD", "EUR", None, "EUR"),
        ("EUR", "EUR", None, "EUR"),
        ("EUR", None, None, "EUR"),  # Legado: listado y posición de acuerdo.
        ("USD", "switch", None, None),
        ("USD", "USD", "EUR", "EUR"),  # Fotos en base, no los cierres nativos.
        ("USD", "USD", "USD", "USD"),
        ("USD", "USD", "switch", None),  # Cambio de base en el primer par.
    ],
)
def test_alpha_needs_portfolio_returns_in_base(db, monkeypatch, holding, quote, snapshot, expected_currency):
    from app.models.entities import Portfolio, PortfolioDailySnapshot, Position
    from app.services import portfolio_intelligence_service as svc

    start = date(2026, 1, 5)
    days = [start + timedelta(days=i) for i in range(85) if i % 7 < 5]
    monkeypatch.setattr(svc, "local_today", lambda: days[-1])
    db.info["tenant_id"] = "test-alpha"
    pf = Portfolio(name="Main", base_currency="EUR", is_default=True)
    asset = Company(
        ticker="QA", name="QA", exchange="TEST", currency=holding, sector="ETF", industry="ETF",
        company_type="holding", valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add_all([pf, asset])
    spy = _spy(db)
    db.add(Position(
        company_id=asset.id, portfolio_id=pf.id, quantity=1, currency=holding,
        base_currency="EUR", market_value=100, market_value_base=88, as_of=days[-1],
    ))
    for i, day in enumerate(days):
        unit = ("EUR" if i else "USD") if quote == "switch" else quote
        for company, currency in ((spy, "USD"), (asset, unit)):
            db.add(MarketPrice(
                company_id=company.id, date=day, close=100, adj_close=100, quote_currency=currency, source="test",
            ))
        db.add(FXRate(
            base_currency="EUR", quote_currency="USD", rate_date=day,
            rate=Decimal("0.80" if i < 30 else "0.88"), source="test",
        ))
        if snapshot:
            db.add(PortfolioDailySnapshot(
                portfolio_id=pf.id, snapshot_date=day,
                base_currency=("EUR" if i else "USD") if snapshot == "switch" else snapshot,
                positions_value_base=100, cash_value_base=0, total_value_base=100,
                daily_return=0, pricing_coverage=1,
            ))
    db.commit()

    out = PortfolioIntelligenceService().build(db)
    comparison = out["benchmark"]
    assert comparison["observations"] == 60
    assert comparison["currency_converted"] is True
    assert comparison["benchmark_twr"] == pytest.approx(0.1)
    assert comparison["portfolio_annualized"] == 0
    assert out["performance"]["twr"] == 0
    if expected_currency == "EUR":
        assert comparison["alpha_annualized"] == pytest.approx(1 - 1.1 ** (252 / 60))
        assert comparison["tracking_error"] > 0
        assert comparison["information_ratio"] < 0
        assert out["risk"]["beta"] == 0
    else:
        assert comparison["alpha_annualized"] is None
        assert comparison["tracking_error"] is None
        assert comparison["information_ratio"] is None
        assert out["risk"]["beta"] is None
    assert comparison["portfolio_currency"] == expected_currency


def test_benchmark_fx_before_first_comparable_return_is_not_required(db):
    start = date(2026, 1, 1)
    _flat_prices(db, _spy(db), 100, 0.001)
    _fx_usd_eur(db, start=start + timedelta(days=30), days=70)
    portfolio = {start + timedelta(days=i): 0.002 for i in range(31, 99)}
    service = PortfolioIntelligenceService()
    result = service._benchmark_comparison(db, portfolio, start)
    assert result["currency_converted"] is True
    assert result["observations"] == len(portfolio)
    assert result["alpha_annualized"] > 0
    # If the first day's preceding close is uncovered, never drop that
    # observation silently or substitute the following day's FX.
    portfolio[start + timedelta(days=30)] = 0.002
    result = service._benchmark_comparison(db, portfolio, start)
    assert result["currency_converted"] is False
    assert result["observations"] == len(portfolio)
    assert result["alpha_annualized"] is None


@pytest.mark.parametrize(("listing_unit", "close_unit"), [("USD", "EUR"), ("EUR", None)])
def test_stored_benchmark_unverified_currency_cannot_generate_alpha(db, listing_unit, close_unit):
    company = _spy(db)
    company.currency = listing_unit
    _flat_prices(db, company, 62, 0.001)
    start = date(2026, 1, 1)
    _fx_usd_eur(db, start=start, days=62)
    row = db.query(MarketPrice).filter_by(company_id=company.id, date=start + timedelta(days=30)).one()
    row.quote_currency = close_unit
    db.commit()

    portfolio = {start + timedelta(days=i): 0.002 for i in range(1, 62)}
    result = PortfolioIntelligenceService()._benchmark_comparison(db, portfolio, start)

    assert result["status"] == "missing_benchmark"
    assert result["currency_converted"] is False
    assert result["alpha_annualized"] is None


@pytest.mark.parametrize("base", [None, "USD", "EUR"])
@pytest.mark.parametrize("restrict", [False, True])
def test_blended_returns_require_same_start_and_end_close(db, monkeypatch, base, restrict):
    from types import SimpleNamespace

    from app.services import portfolio_intelligence_service as svc

    monday = date(2026, 1, 5)
    days = [monday + timedelta(days=i) for i in range(4)]
    _fx_usd_eur(db, start=monday, days=4)
    closes = {
        "SPY": [(0, 100), (1, 101), (2, 102), (3, 104)],
        "VGK": [(0, 100), (2, 110), (3, 111)],
    }
    monkeypatch.setattr(svc, "_benchmark_prices", lambda _db, _cutoff, symbol: [
        SimpleNamespace(date=days[i], adj_close=Decimal(price))
        for i, price in closes[symbol]
    ])
    spec = svc.parse_benchmark_spec("custom:SPY:50,VGK:50")

    series, missing, conversion = svc._benchmark_returns_and_conversion(
        db, monday, spec, base_currency=base, comparison_dates=set(days) if restrict else None,
    )

    assert missing == []
    assert conversion["currency_converted"] is (base is not None)
    # Wednesday has different starting closes (Tuesday vs Monday). Thursday
    # is aligned, and removing Wednesday's return must not remove its close.
    assert list(series) == [days[3]]
    assert series[days[3]] == pytest.approx((104 / 102 - 1 + 111 / 110 - 1) / 2)

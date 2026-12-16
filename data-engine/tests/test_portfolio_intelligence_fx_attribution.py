"""FX attribution and XIRR honesty tests (auditor findings on #615).

- _period_fx_return anchors both legs to the real period: a stale
  Position.fx_rate (as_of before the cutoff) must NOT produce an inverted
  return; missing FX stays None.
- _attribution never folds None into 0: an unknown component leaves the
  portfolio aggregate None and declares incompleteness.
- _xirr survives cash rows with FX (Decimal x float used to raise TypeError).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import (
    Base,
    Company,
    FXRate,
    MarketPrice,
    Portfolio,
    Position,
    Transaction,
)
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _eur_portfolio(db):
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    db.commit()


def _company(db, ticker, currency="USD"):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency=currency,
        sector="S", industry="I", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _position(db, company, *, as_of, fx_rate=None, currency="USD"):
    position = Position(
        company_id=company.id, quantity=Decimal("10"),
        average_cost=Decimal("10"), cost_basis_native=Decimal("100"),
        market_value=Decimal("200"), market_price=Decimal("20"),
        currency=currency, base_currency="EUR",
        fx_rate=Decimal(str(fx_rate)) if fx_rate is not None else None,
        as_of=as_of,
    )
    db.add(position)
    db.commit()
    return position


def _prices(db, company, rows):
    series = []
    for day, adj in rows:
        price = MarketPrice(
            company_id=company.id, date=day, open=adj, high=adj, low=adj,
            close=adj, adj_close=Decimal(str(adj)), source="test",
        )
        db.add(price)
        series.append(price)
    db.commit()
    return series


def _fx(db, day, rate):
    db.add(FXRate(base_currency="EUR", quote_currency="USD",
                  rate_date=day, rate=Decimal(str(rate)), source="test"))
    db.commit()


CUTOFF = date(2026, 1, 1)


def test_fx_return_uses_table_legs_anchored_to_period(db):
    _eur_portfolio(db)
    c = _company(db, "FXA")
    position = _position(db, c, as_of=date(2026, 6, 1), fx_rate="0.95")
    prices = _prices(db, c, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)])
    _fx(db, date(2026, 1, 1), "0.90")
    _fx(db, date(2026, 6, 1), "0.99")

    svc = PortfolioIntelligenceService()
    fx_table = svc and __import__("app.services.portfolio_fx_service", fromlist=["PortfolioFXService"]).PortfolioFXService().fx_table(
        db, currencies={"USD", "EUR"}, base_currency="EUR", as_of_max=date(2026, 6, 1)
    )
    result = svc._period_fx_return(fx_table, position, "EUR", CUTOFF, prices[-1].date)
    assert result == pytest.approx(0.99 / 0.90 - 1)


def test_stale_position_spot_does_not_invert_fx_return(db):
    """as_of before the cutoff: the old code compared the stale spot against
    the cutoff rate and published an inverted return. Now: None."""
    _eur_portfolio(db)
    c = _company(db, "FXB")
    # Spot from last year, table has no rates at all -> fallback would be the
    # stale spot, which must be rejected.
    position = _position(db, c, as_of=date(2025, 6, 1), fx_rate="0.80")
    prices = _prices(db, c, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)])

    svc = PortfolioIntelligenceService()
    result = svc._period_fx_return({}, position, "EUR", CUTOFF, prices[-1].date)
    assert result is None


def test_attribution_missing_fx_declares_incomplete_totals(db):
    """Mixed portfolio: one position with FX coverage, one without. The fx
    aggregate must be None (declared incomplete), never a partial 0.0."""
    _eur_portfolio(db)
    c1 = _company(db, "WITH")
    c2 = _company(db, "WITHOUT", currency="GBP")
    p1 = _position(db, c1, as_of=date(2026, 6, 1), fx_rate="0.95")
    p2 = _position(db, c2, as_of=date(2026, 6, 1), fx_rate=None, currency="GBP")
    s1 = _prices(db, c1, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)])
    s2 = _prices(db, c2, [(date(2026, 1, 2), 50), (date(2026, 6, 1), 55)])
    _fx(db, date(2026, 1, 1), "0.90")
    _fx(db, date(2026, 6, 1), "0.99")

    svc = PortfolioIntelligenceService()
    out = svc._attribution(
        db,
        [(p1, c1), (p2, c2)],
        {c1.id: 0.5, c2.id: 0.5},
        {c1.id: s1, c2.id: s2},
        CUTOFF,
    )
    by_ticker = {p["ticker"]: p for p in out["positions"]}
    assert by_ticker["WITH"]["fx_known"] is True
    assert by_ticker["WITHOUT"]["fx_known"] is False
    assert by_ticker["WITH"]["components"]["fx"] == pytest.approx(0.99 / 0.90 - 1)
    assert by_ticker["WITHOUT"]["components"]["fx"] is None
    # Null never folds into 0: the aggregate is None and says why.
    assert out["portfolio_components"]["fx"] is None
    assert out["portfolio_components"]["multiple"] is None
    assert "fx" in out["incomplete_components"]
    assert "multiple" in out["incomplete_components"]


def test_xirr_with_cash_dividend_row_and_fx_does_not_raise(db):
    """Cash row (amount in price, quantity 0) + FX table: Decimal x float
    used to raise TypeError and take down GET /portfolio/intelligence."""
    _eur_portfolio(db)
    c = _company(db, "XIR")
    position = _position(db, c, as_of=date(2026, 6, 1), fx_rate="0.95")
    position.market_value_base = Decimal("209")
    db.commit()
    db.add(Transaction(
        company_id=c.id, trade_date=date(2026, 1, 15), action="buy",
        quantity=Decimal("10"), price=Decimal("100"), fees=Decimal("0"),
        currency="USD", raw_payload={},
    ))
    db.add(Transaction(
        company_id=c.id, trade_date=date(2026, 3, 15), action="dividend",
        quantity=Decimal("0"), price=Decimal("25.00"), fees=Decimal("0"),
        currency="USD", raw_payload={},
    ))
    # Use a fresh rate for the buy; otherwise the fixture stops at missing FX.
    _fx(db, date(2026, 1, 15), "0.90")
    _fx(db, date(2026, 3, 15), "0.90")

    value, meta = PortfolioIntelligenceService()._xirr(db, [(position, c)])
    assert value is not None
    assert meta.get("status") in (None, "calculated")


def test_single_initial_rate_never_serves_as_both_legs(db):
    """Tabla con SOLO la tasa del corte: sin tolerancia la misma fila era
    pata inicial y final y publicaba 0,0% medido. Ahora None."""
    _eur_portfolio(db)
    c = _company(db, "FXC")
    position = _position(db, c, as_of=date(2025, 6, 1), fx_rate=None)
    prices = _prices(db, c, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)])
    _fx(db, date(2026, 1, 1), "0.90")

    svc = PortfolioIntelligenceService()
    from app.services.portfolio_fx_service import PortfolioFXService
    fx_table = PortfolioFXService().fx_table(
        db, currencies={"USD", "EUR"}, base_currency="EUR", as_of_max=date(2026, 6, 1)
    )
    assert svc._period_fx_return(fx_table, position, "EUR", CUTOFF, prices[-1].date) is None
    out = svc._attribution(db, [(position, c)], {c.id: 1.0}, {c.id: prices}, CUTOFF)
    assert out["positions"][0]["fx_known"] is False
    assert out["portfolio_components"]["fx"] is None
    assert "fx" in out["incomplete_components"]


def test_old_initial_fx_rate_is_not_a_period_return(db):
    """FX inicial de 2020 con periodo 2026: sin frescura en la pata inicial
    publicaba la variacion de anos como retorno del periodo. Ahora None."""
    _eur_portfolio(db)
    c = _company(db, "FXD")
    position = _position(db, c, as_of=date(2026, 6, 1), fx_rate=None)
    prices = _prices(db, c, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)])
    _fx(db, date(2020, 6, 1), "0.80")
    _fx(db, date(2026, 6, 1), "1.10")

    from app.services.portfolio_fx_service import PortfolioFXService
    fx_table = PortfolioFXService().fx_table(
        db, currencies={"USD", "EUR"}, base_currency="EUR", as_of_max=date(2026, 6, 1)
    )
    svc = PortfolioIntelligenceService()
    assert svc._period_fx_return(fx_table, position, "EUR", prices[0].date, prices[-1].date) is None


def test_fx_start_anchors_to_first_price_bar_not_generic_cutoff(db):
    """Repro del auditor: FX 0.80 ene / 0.90 mar / 1.10 jun, serie de
    precios mar-jun. El FX atribuible al periodo es mar-jun (+22,22%),
    no ene-jun (+37,5%)."""
    _eur_portfolio(db)
    c = _company(db, "FXE")
    position = _position(db, c, as_of=date(2026, 6, 1), fx_rate=None)
    prices = _prices(db, c, [(date(2026, 3, 2), 100), (date(2026, 6, 1), 110)])
    _fx(db, date(2026, 1, 5), "0.80")
    _fx(db, date(2026, 3, 1), "0.90")
    _fx(db, date(2026, 6, 1), "1.10")

    svc = PortfolioIntelligenceService()
    out = svc._attribution(db, [(position, c)], {c.id: 1.0}, {c.id: prices}, date(2026, 1, 1))
    fx = out["positions"][0]["components"]["fx"]
    assert fx == pytest.approx(1.10 / 0.90 - 1)
    assert fx != pytest.approx(1.10 / 0.80 - 1)


def test_xirr_excludes_ambiguous_cash_rows_and_declares_coverage(db):
    """A historical non-canonical cash row (qty 100 x price 0.25) must not
    enter XIRR as a certain cashflow: it is excluded and the exclusion is
    declared in the meta."""
    _eur_portfolio(db)
    c = _company(db, "XAMB")
    position = _position(db, c, as_of=date(2026, 6, 1), fx_rate="0.95")
    position.market_value_base = Decimal("209")
    db.commit()
    db.add(Transaction(
        company_id=c.id, trade_date=date(2026, 1, 15), action="buy",
        quantity=Decimal("10"), price=Decimal("100"), fees=Decimal("0"),
        currency="USD", raw_payload={},
    ))
    db.add(Transaction(
        company_id=c.id, trade_date=date(2026, 3, 15), action="dividend",
        quantity=Decimal("100"), price=Decimal("0.25"), fees=Decimal("0"),
        currency="USD", raw_payload={},
    ))
    # Use a fresh rate for the buy; otherwise the fixture stops at missing FX.
    _fx(db, date(2026, 1, 15), "0.90")
    _fx(db, date(2026, 3, 15), "0.90")

    value, meta = PortfolioIntelligenceService()._xirr(db, [(position, c)])
    # XIRR sin un flujo de importe desconocido NO es la rentabilidad completa:
    # None + estado explicito, nunca un "calculated" parcial.
    assert value is None
    assert meta["status"] == "incomplete_ambiguous_cash"
    assert meta["ambiguous_cash_excluded"] == 1


def test_attribution_ambiguous_dividends_leave_component_unknown(db):
    """Non-canonical dividend row: the dividends component of that company
    is unknown (None), the aggregate declares incompleteness, and the
    residual multiple is not fabricated by subtracting an invented figure."""
    _eur_portfolio(db)
    c = _company(db, "ATTRAMB")
    p = _position(db, c, as_of=date(2026, 6, 1), fx_rate="0.95")
    prices = _prices(db, c, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)])
    _fx(db, date(2026, 1, 1), "0.90")
    _fx(db, date(2026, 6, 1), "0.99")
    db.add(Transaction(
        company_id=c.id, trade_date=date(2026, 3, 15), action="dividend",
        quantity=Decimal("100"), price=Decimal("0.25"), fees=Decimal("0"),
        currency="USD", raw_payload={},
    ))
    db.commit()

    svc = PortfolioIntelligenceService()
    out = svc._attribution(db, [(p, c)], {c.id: 1.0}, {c.id: prices}, CUTOFF)
    position = out["positions"][0]
    assert position["dividends_known"] is False
    assert position["components"]["dividends"] is None
    assert position["components"]["multiple"] is None
    assert out["portfolio_components"]["dividends"] is None
    assert "dividends" in out["incomplete_components"]


def test_attribution_no_ledger_or_share_facts_is_nd_not_zero(db):
    """Sin dividendos registrados ni cifras de acciones en el horizonte, los
    componentes son N/D (None), no un 0,0 % que parece medido; el horizonte
    real del retorno de precio viaja en la respuesta."""
    _eur_portfolio(db)
    c = _company(db, "ATTRND")
    p = _position(db, c, as_of=date(2026, 6, 1), fx_rate="0.95")
    prices = _prices(db, c, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 110)])
    _fx(db, date(2026, 1, 1), "0.90")
    _fx(db, date(2026, 6, 1), "0.99")

    out = PortfolioIntelligenceService()._attribution(
        db, [(p, c)], {c.id: 1.0}, {c.id: prices}, CUTOFF
    )
    components = out["positions"][0]["components"]
    assert components["dividends"] is None
    assert components["buybacks"] is None
    assert components["dilution"] is None
    assert out["positions"][0]["period_start"] == "2026-01-02"
    assert out["period_start"] == "2026-01-02"
    assert out["period_end"] == "2026-06-01"
    assert out["basis"] == "adjusted_price_return"


def test_attribution_partial_window_is_flagged_and_excluded_from_totals(db):
    """A position measured over a much shorter window than the panel's (3
    weeks under a 5-month header) is marked partial and excluded from the
    aggregated totals: summing returns over different horizons published a
    meaningless total."""
    _eur_portfolio(db)
    c1 = _company(db, "FULL")
    c2 = _company(db, "SHORT")
    p1 = _position(db, c1, as_of=date(2026, 6, 1), fx_rate="0.95")
    p2 = _position(db, c2, as_of=date(2026, 6, 1), fx_rate="0.95")
    s1 = _prices(db, c1, [(date(2026, 1, 2), 100), (date(2026, 6, 1), 120)])
    s2 = _prices(db, c2, [(date(2026, 5, 25), 50), (date(2026, 6, 1), 51)])

    svc = PortfolioIntelligenceService()
    out = svc._attribution(
        db,
        [(p1, c1), (p2, c2)],
        {c1.id: 0.5, c2.id: 0.5},
        {c1.id: s1, c2.id: s2},
        CUTOFF,
    )
    rows = {row["ticker"]: row for row in out["positions"]}
    assert rows["FULL"]["partial_history"] is False
    assert rows["SHORT"]["partial_history"] is True
    assert out["excluded_partial_histories"] == ["SHORT"]
    # El agregado de sizing solo incluye la posicion de ventana completa:
    # 0.20 * 0.5 = 0.10, sin el 0.02 * 0.5 de la parcial.
    assert out["portfolio_components"]["sizing"] == pytest.approx(0.10)
    assert out["period_start"] == "2026-01-02"
    assert out["period_end"] == "2026-06-01"


@pytest.mark.parametrize(
    ("currency", "stored_base", "lag", "spot", "expected"),
    [
        ("GBp", "EUR", 0, "0.0118", 1.18 / 1.16 - 1),
        ("GBP", "EUR", 0, "1.18", 1.18 / 1.16 - 1),
        ("GBp", "EUR", 7, "0.0118", 1.18 / 1.16 - 1),
        ("GBP", "EUR", 8, "1.18", None),
        ("GBP", "EUR", -1, "1.30", None),
        ("GBP", "USD", 0, "1.30", None),
        ("GBP", None, 0, "1.30", None),
        ("GBP", "EUR", 0, "-1.18", None),
    ],
)
def test_fx_spot_fallback_requires_the_same_units_base_and_period(currency, stored_base, lag, spot, expected):
    window_start, window_end = date(2026, 1, 2), date(2026, 6, 1)
    position = Position(
        currency=currency, base_currency=stored_base, as_of=window_end - timedelta(days=lag),
        fx_rate=Decimal(spot),
    )
    table = {("EUR", "GBP"): [(window_start, Decimal("1.16"))]}
    result = PortfolioIntelligenceService._period_fx_return(table, position, "EUR", window_start, window_end)
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected)


def test_one_fx_observation_is_not_a_measured_zero_even_on_a_short_window():
    window_start, window_end = date(2026, 1, 2), date(2026, 1, 6)
    table = {("EUR", "GBP"): [(window_start, Decimal("1.16"))]}
    position = Position(currency="GBP", base_currency="EUR")
    svc = PortfolioIntelligenceService()
    assert svc._period_fx_return(table, position, "EUR", window_start, window_end) is None
    # A same-currency identity is a known zero FX effect even with subunits.
    position.currency = "GBp"
    assert svc._period_fx_return({}, position, "GBP", window_start, window_end) == 0


def test_http_attribution_does_not_mix_pence_or_use_future_spot(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.portfolio import router
    from app.core.database import get_db
    from app.services import portfolio_intelligence_service

    _eur_portfolio(db)
    window_start, window_end = date(2025, 8, 1), date(2026, 6, 1)
    day_after = window_end + timedelta(days=1)
    monkeypatch.setattr(portfolio_intelligence_service, "local_today", lambda: day_after)
    db.add(FXRate(
        base_currency="EUR", quote_currency="GBP", rate_date=window_start,
        rate=Decimal("1.16"), source="synthetic",
    ))
    for ticker, spot_day in [("GBPXD", window_end), ("GBPXF", day_after)]:
        company = _company(db, ticker, currency="GBp")
        position = _position(db, company, as_of=spot_day, fx_rate="0.0118", currency="GBp")
        position.market_value_base = Decimal("2.36")
        _prices(db, company, [(window_start, 100), (window_end, 110)])
    app = FastAPI()
    app.include_router(router, prefix="/api/portfolio")
    app.dependency_overrides[get_db] = lambda: db

    with TestClient(app) as client:
        response = client.get("/api/portfolio/intelligence", params={"years": 1})
    assert response.status_code == 200, response.text
    attribution = response.json()["attribution"]
    positions = {row["ticker"]: row for row in attribution["positions"]}
    assert positions["GBPXD"]["period_end"] == positions["GBPXF"]["period_end"] == window_end.isoformat()
    assert positions["GBPXD"]["fx_known"] is True
    assert positions["GBPXD"]["components"]["fx"] == pytest.approx(1.18 / 1.16 - 1)
    assert positions["GBPXF"]["fx_known"] is False
    assert positions["GBPXF"]["components"]["fx"] is None
    assert attribution["portfolio_components"]["fx"] is None
    assert "fx" in attribution["incomplete_components"]

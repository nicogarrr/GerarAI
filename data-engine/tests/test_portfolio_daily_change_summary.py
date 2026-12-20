"""A20: variación diaria en el resumen solo si es comparable y completa."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.portfolio import _daily_change_payload
from app.core.local_date import local_today
from app.models.entities import Base, Portfolio, PortfolioDailySnapshot
from app.schemas.api import PortfolioDailyChangeOut

TODAY = local_today()
YESTERDAY = TODAY - timedelta(days=1)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _portfolio(db, name="Principal"):
    portfolio = Portfolio(name=name, base_currency="EUR")
    db.add(portfolio)
    db.flush()
    return portfolio


def _snap(db, portfolio, day, total, daily_return=None, coverage="1", flow="0"):
    snap = PortfolioDailySnapshot(
        portfolio_id=portfolio.id,
        snapshot_date=day,
        base_currency="EUR",
        positions_value_base=Decimal(total),
        cash_value_base=Decimal("0"),
        total_value_base=Decimal(total),
        net_external_flow_base=Decimal(flow),
        daily_return=Decimal(daily_return) if daily_return is not None else None,
        pricing_coverage=Decimal(coverage),
    )
    db.add(snap)
    db.flush()
    return snap


def test_daily_change_weighted_across_portfolios(db):
    a = _portfolio(db, "A")
    b = _portfolio(db, "B")
    _snap(db, a, YESTERDAY, "1000")
    _snap(db, a, TODAY, "1100", "0.10", coverage="0.5", flow="50")
    _snap(db, b, YESTERDAY, "3000")
    _snap(db, b, TODAY, "2970", "-0.01")
    payload = _daily_change_payload(db)
    assert payload is not None
    # (100 - 30) / 4000; la aportación de 50 no cuenta como ganancia.
    assert payload["daily_return"] == pytest.approx(0.0175)
    assert payload["amount_base"] == pytest.approx(70)
    assert payload["net_external_flow_base"] == pytest.approx(50)
    assert payload["pricing_coverage"] is None
    assert payload["coverage_status"] == "partial_unquantified"
    assert payload["is_today"] is True
    assert payload["previous_date"] == YESTERDAY


@pytest.mark.parametrize("today_values", [("0",), ("50", "-50")])
def test_daily_change_with_zero_net_keeps_complete_pricing_coverage(db, today_values):
    for index, value in enumerate(today_values):
        portfolio = _portfolio(db, name=str(index))
        _snap(db, portfolio, YESTERDAY, "100")
        daily_return = Decimal(value) / Decimal("100") - 1
        _snap(db, portfolio, TODAY, value, str(daily_return))
    payload = _daily_change_payload(db)
    assert payload is not None
    assert payload["pricing_coverage"] == 1.0
    assert payload["daily_return"] == pytest.approx(-1)
    assert payload["amount_base"] == pytest.approx(-100 * len(today_values))
    assert payload["net_external_flow_base"] == 0


@pytest.mark.parametrize(
    ("coverages", "expected_ratio", "expected_status"),
    [(('1', '1'), 1, 'complete'), (('0.5', '1'), None, 'partial_unquantified')],
)
def test_daily_coverage_contract(db, coverages, expected_ratio, expected_status):
    for index, coverage in enumerate(coverages):
        portfolio = _portfolio(db, name=str(index))
        _snap(db, portfolio, YESTERDAY, "100")
        _snap(db, portfolio, TODAY, "100", "0", coverage=coverage)
    payload = _daily_change_payload(db)
    assert payload is not None
    response = PortfolioDailyChangeOut.model_validate(payload).model_dump(mode="json")
    assert response["pricing_coverage"] == expected_ratio
    assert response["coverage_status"] == expected_status


def test_daily_coverage_openapi_requires_nullable_ratio_and_status():
    schema = PortfolioDailyChangeOut.model_json_schema()
    assert {"pricing_coverage", "coverage_status"} <= set(schema["required"])
    assert {entry["type"] for entry in schema["properties"]["pricing_coverage"]["anyOf"]} == {"null", "number"}
    assert set(schema["properties"]["coverage_status"]["enum"]) == {"complete", "partial_unquantified"}


def test_daily_change_none_when_a_portfolio_lacks_snapshot(db):
    a = _portfolio(db, "A")
    _portfolio(db, "Sin foto")
    _snap(db, a, YESTERDAY, "1000")
    _snap(db, a, TODAY, "1100", "0.10")
    assert _daily_change_payload(db) is None


def test_daily_change_none_without_comparable_previous(db):
    a = _portfolio(db)
    _snap(db, a, TODAY, "1100", None)
    assert _daily_change_payload(db) is None


def test_daily_change_old_snapshot_is_not_today(db):
    a = _portfolio(db)
    old = TODAY - timedelta(days=3)
    _snap(db, a, old - timedelta(days=1), "1000")
    _snap(db, a, old, "1050", "0.05")
    payload = _daily_change_payload(db)
    assert payload is not None
    assert payload["is_today"] is False
    assert payload["snapshot_date"] == old


def test_daily_change_none_for_future_snapshot(db):
    a = _portfolio(db)
    _snap(db, a, TODAY, "1000")
    _snap(db, a, TODAY + timedelta(days=1), "1100", "0.10")
    assert _daily_change_payload(db) is None

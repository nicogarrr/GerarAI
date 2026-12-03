"""Backfilled snapshots must relink returns and rebase external-flow windows.

Synthetic EUR single-position portfolio; no quotes, providers, workers or real data.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Position, Transaction
from app.services.portfolio_fx_service import PortfolioFXService
from app.services.portfolio_snapshot_service import PortfolioSnapshotService

D0, D1, D2, D3 = [date(2026, 1, day) for day in range(1, 5)]


@pytest.fixture
def state():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = "synthetic-backfill"
        portfolio = PortfolioFXService().ensure_portfolio(db)
        company = Company(
            ticker="AAPL", name="Apple", exchange="NASDAQ", currency="EUR",
            sector="Tech", industry="Tech", company_type="holding",
            valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
        )
        db.add(company)
        db.flush()
        position = Position(
            portfolio_id=portfolio.id, company_id=company.id,
            quantity=Decimal("10"), market_price=Decimal("100"),
            currency="EUR", as_of=D0,
        )
        db.add(position)
        db.flush()
        yield db, portfolio, position
    engine.dispose()


def capture(db, position, day, total_value):
    """La valoracion del dia se fija via precio de la posicion: una caja que
    cambia sola sin operaciones en la ventana es exactamente lo que la guarda
    unexplained_cash_delta bloquea por diseno."""
    position.as_of = day
    position.market_price = Decimal(total_value) / Decimal("10")
    db.flush()
    return PortfolioSnapshotService().capture(db, as_of=day)


def test_new_middle_snapshot_relinks_interval_return_and_descendants(state):
    db, _, position = state
    capture(db, position, D0, "1000")
    second = capture(db, position, D2, "1210")
    last = capture(db, position, D3, "1331")
    assert second.daily_return == pytest.approx(Decimal("0.21"))
    capture(db, position, D1, "1100")
    assert second.daily_return == pytest.approx(Decimal("0.10"))
    assert second.metadata_["interval_days"] == 1
    assert second.cumulative_twr == pytest.approx(Decimal("0.21"))
    assert last.cumulative_twr == pytest.approx(Decimal("0.331"))


def test_backfill_resolves_gap_flow_without_counting_deposit_twice(state):
    db, portfolio, position = state
    capture(db, position, D0, "1000")
    db.add(Transaction(portfolio_id=portfolio.id, trade_date=D1, action="deposit",
                       quantity=Decimal("1"), price=Decimal("500"), currency="EUR"))
    db.flush()
    second = capture(db, position, D2, "1760")
    last = capture(db, position, D3, "1936")
    assert second.daily_return is None
    assert second.net_external_flow_base == Decimal("500")
    middle = capture(db, position, D1, "1600")
    assert middle.daily_return == pytest.approx(Decimal("0.10"))
    assert second.net_external_flow_base == Decimal("0")
    assert second.metadata_["unvalued_intermediate_flows"] == 0
    assert second.metadata_["twr_blocked_by_gap_flows"] is False
    assert second.daily_return == pytest.approx(Decimal("0.10"))
    assert second.cumulative_twr == pytest.approx(Decimal("0.21"))
    assert last.cumulative_twr == pytest.approx(Decimal("0.331"))


def test_new_earliest_snapshot_gives_old_first_its_return(state):
    db, _, position = state
    second = capture(db, position, D1, "1100")
    last = capture(db, position, D2, "1210")
    assert second.daily_return is None
    capture(db, position, D0, "1000")
    assert second.daily_return == pytest.approx(Decimal("0.10"))
    assert last.cumulative_twr == pytest.approx(Decimal("0.21"))


def test_relink_does_not_upgrade_legacy_flow_evidence(state):
    db, _, position = state
    capture(db, position, D0, "1000")
    later = capture(db, position, D2, "1210")
    later.metadata_ = {}
    db.flush()
    capture(db, position, D1, "1100")
    assert later.daily_return is None
    assert later.cumulative_twr is None


def test_recapture_relinks_without_revaluing_later_snapshots(state):
    db, _, position = state
    capture(db, position, D0, "1000")
    capture(db, position, D1, "1100")
    last = capture(db, position, D2, "1210")
    capture(db, position, D1, "1000")
    assert last.total_value_base == Decimal("1210")
    assert last.daily_return == pytest.approx(Decimal("0.21"))
    assert last.cumulative_twr == pytest.approx(Decimal("0.21"))


@pytest.mark.parametrize("action,currency", [("cash_misc", "EUR"), ("deposit", "USD")])
def test_backfill_does_not_unblock_ambiguous_or_missing_fx_flows(state, action, currency):
    db, portfolio, position = state
    capture(db, position, D0, "1000")
    db.add(Transaction(portfolio_id=portfolio.id, trade_date=D2, action=action,
                       quantity=Decimal("1"), price=Decimal("500"), currency=currency))
    db.flush()
    last = capture(db, position, D2, "1760")
    capture(db, position, D1, "1600")
    assert last.daily_return is None
    assert last.cumulative_twr is None
    assert last.metadata_["ambiguous_external_flows"]


def test_backfill_with_remaining_unvalued_flow_gap_stays_blocked(state):
    db, portfolio, position = state
    capture(db, position, D0, "1000")
    db.add(Transaction(portfolio_id=portfolio.id, trade_date=D2, action="deposit",
                       quantity=Decimal("1"), price=Decimal("500"), currency="EUR"))
    db.flush()
    last = capture(db, position, D3, "1936")
    capture(db, position, D1, "1100")
    assert last.daily_return is None
    assert last.cumulative_twr is None
    assert last.metadata_["unvalued_intermediate_flows"] == 1
    assert last.metadata_["interval_days"] == 2

"""Guardas de caja de la TWR: delta de caja sin explicacion y obsolescencia
del cash_carried_forward.

Un delta de caja de cualquier fuente sin NINGUNA operacion en la ventana no
se puede distinguir de un flujo externo no capturado (el deposito real de
+624,08 EUR del tenant 2 se publico como +14,61% de P&L): se bloquea el
retorno, sin cap de magnitud. Y una caja arrastrada mas de 3 dias habiles
(lu-vi; festivos no modelados) cuenta como dato ausente (cobertura < 1).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Base, CashBalance, PortfolioDailySnapshot, Transaction
from app.services.portfolio_snapshot_service import (
    CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS,
    PortfolioSnapshotService,
)
from tests.test_portfolio_snapshot_service import _company, _portfolio_positions

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _cash(db, balance, as_of, source="ibkr_flex"):
    cash = CashBalance(currency="EUR", balance=Decimal(str(balance)), as_of=as_of, source=source)
    db.add(cash)
    db.commit()
    return cash


# --- unexplained_cash_delta -------------------------------------------------


def test_broker_cash_delta_without_flow_blocks_twr(db):
    """El caso +42%: un deposito real nunca capturado cambia la caja de origen
    ibkr_flex sin operacion en la ventana -> retorno bloqueado, no publicado."""
    cash = _cash(db, 1000, YESTERDAY)
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)

    cash.balance = Decimal("1624.08")
    cash.as_of = TODAY
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.daily_return is None
    assert snapshot.cumulative_twr is None
    assert snapshot.metadata_["unexplained_cash_delta"] is True
    assert snapshot.metadata_["unexplained_cash_delta_currencies"] == ["EUR"]
    # La bandera especifica de origen manual no se activa con origen broker.
    assert snapshot.metadata_["manual_cash_change"] is False
    # La caja si se valora; lo que no se publica es el retorno.
    assert snapshot.cash_value_base == Decimal("1624.08")


def test_cash_delta_with_window_transaction_does_not_block(db):
    """Con operaciones en la ventana no se atribuye a ciegas (misma regla que
    manual_cash_change): el retorno se calcula."""
    cash = _cash(db, 1000, YESTERDAY)
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)

    cash.balance = Decimal("900")
    cash.as_of = TODAY
    from app.services.portfolio_fx_service import PortfolioFXService

    portfolio = PortfolioFXService().ensure_portfolio(db)
    db.add(
        Transaction(
            portfolio_id=portfolio.id,
            trade_date=TODAY,
            action="buy",
            quantity=Decimal("1"),
            price=Decimal("100"),
            currency="EUR",
            external_id="buy-window",
        )
    )
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.metadata_["unexplained_cash_delta"] is False
    assert snapshot.daily_return is not None


def test_subcent_delta_rounded_by_storage_does_not_block(db):
    """CashBalance.balance es Numeric(20, 2): un cambio de 0,004 se redondea a
    0,00 al persistir, asi que nunca llega a la comparacion. La tolerancia de
    0,005 solo absorbe polvo por debajo de la precision almacenable: con
    cuantizacion de 0,01 en ambos lados, cualquier delta almacenable (>= 0,01)
    supera la tolerancia y bloquea. Este test fija esa lectura honesta."""
    cash = _cash(db, 1000, YESTERDAY)
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)

    cash.balance = Decimal("1000.004")
    cash.as_of = TODAY
    db.commit()
    db.expire_all()
    assert db.scalar(select(CashBalance)).balance == Decimal("1000.00")
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.metadata_["unexplained_cash_delta"] is False
    assert snapshot.daily_return is not None


def test_one_cent_delta_is_representable_and_blocks(db):
    """El delta minimo almacenable (0,01) ya supera la tolerancia: sin
    operaciones en la ventana, bloquea."""
    cash = _cash(db, 1000, YESTERDAY)
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)

    cash.balance = Decimal("1000.01")
    cash.as_of = TODAY
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.metadata_["unexplained_cash_delta"] is True
    assert snapshot.daily_return is None


def test_disappeared_cash_currency_blocks_twr(db):
    """Sonda del Auditor 5: EUR 1000 ayer, hoy sin fila de caja (total
    2000 -> 1000). Es el espejo del deposito fantasma: sin guarda publica
    la desaparicion como un -50 % de perdida."""
    company = _company(db)
    _, position = _portfolio_positions(db, company, as_of=YESTERDAY)
    cash = _cash(db, 1000, YESTERDAY)
    first = PortfolioSnapshotService().capture(db, as_of=YESTERDAY)
    assert first.total_value_base == Decimal("2000")

    position.as_of = TODAY
    db.delete(cash)
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.total_value_base == Decimal("1000")
    assert snapshot.pricing_coverage == Decimal("1")
    assert snapshot.metadata_["unexplained_cash_delta"] is True
    assert snapshot.metadata_["unexplained_cash_delta_currencies"] == ["EUR"]
    assert snapshot.daily_return is None
    assert snapshot.cumulative_twr is None


def test_disappeared_zero_balance_currency_does_not_block(db):
    company = _company(db)
    _, position = _portfolio_positions(db, company, as_of=YESTERDAY)
    cash = _cash(db, 0, YESTERDAY)
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)

    position.as_of = TODAY
    db.delete(cash)
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.metadata_["unexplained_cash_delta"] is False
    assert snapshot.daily_return is not None


def test_disappeared_cash_with_window_transaction_does_not_block(db):
    """Una retirada registrada en la ventana explica la desaparicion: el
    retorno se calcula (misma regla que para el delta)."""
    company = _company(db)
    portfolio, position = _portfolio_positions(db, company, as_of=YESTERDAY)
    cash = _cash(db, 1000, YESTERDAY)
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)

    position.as_of = TODAY
    db.delete(cash)
    db.add(
        Transaction(
            portfolio_id=portfolio.id,
            trade_date=TODAY,
            action="withdrawal",
            quantity=Decimal("1000"),
            price=Decimal("1"),
            currency="EUR",
            external_id="withdrawal-window",
        )
    )
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.metadata_["unexplained_cash_delta"] is False
    assert snapshot.daily_return is not None


def test_new_currency_cash_is_unexplained_delta(db):
    _cash(db, 1000, YESTERDAY)
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)

    db.add(CashBalance(currency="USD", balance=Decimal("50"), as_of=TODAY, source="ibkr_flex"))
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)

    assert snapshot.metadata_["unexplained_cash_delta"] is True
    assert snapshot.metadata_["unexplained_cash_delta_currencies"] == ["USD"]
    assert snapshot.daily_return is None


def test_carry_forward_limit_is_the_approved_3_business_days():
    assert CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS == 3


def test_first_snapshot_has_no_gate(db):
    _cash(db, 1000, TODAY)
    snapshot = PortfolioSnapshotService().capture(db, as_of=TODAY)
    assert snapshot.metadata_["unexplained_cash_delta"] is False
    assert snapshot.pricing_coverage == Decimal("1")


def test_relink_respects_stored_unexplained_delta(db):
    """Un backfill posterior dispara el relink de la serie: la foto con delta
    sin explicar conserva su bloqueo almacenado (no se recalcula el retorno)."""
    cash = _cash(db, 1000, YESTERDAY - timedelta(days=1))
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY - timedelta(days=1))
    cash.balance = Decimal("1100")
    cash.as_of = TODAY
    db.commit()
    last = PortfolioSnapshotService().capture(db, as_of=TODAY)
    assert last.metadata_["unexplained_cash_delta"] is True
    assert last.daily_return is None
    cash.balance = Decimal("1050")
    cash.as_of = YESTERDAY
    db.commit()
    PortfolioSnapshotService().capture(db, as_of=YESTERDAY)
    assert last.daily_return is None
    assert last.cumulative_twr is None


def test_relink_of_blocked_snapshot_with_clean_previous_stays_blocked(db):
    """El relink respeta el bloqueo almacenado aunque la foto previa (un
    backfill posterior) este limpia y tenga TWR: sin la guarda de
    unexplained_cash_delta almacenado, el relink recalcularia un retorno
    falso del +10 %."""
    cash = _cash(db, 1000, TODAY - timedelta(days=4))
    PortfolioSnapshotService().capture(db, as_of=TODAY - timedelta(days=4))
    cash.as_of = TODAY - timedelta(days=3)
    db.commit()
    clean = PortfolioSnapshotService().capture(db, as_of=TODAY - timedelta(days=3))
    assert clean.daily_return == Decimal("0")
    cash.balance = Decimal("1100")
    cash.as_of = TODAY
    db.commit()
    blocked = PortfolioSnapshotService().capture(db, as_of=TODAY)
    assert blocked.metadata_["unexplained_cash_delta"] is True
    assert blocked.daily_return is None

    # Backfill entre ambas, con la caja sin cambios: foto limpia con TWR.
    cash.balance = Decimal("1000")
    cash.as_of = TODAY - timedelta(days=2)
    db.commit()
    backfill = PortfolioSnapshotService().capture(db, as_of=TODAY - timedelta(days=2))
    assert backfill.cumulative_twr is not None

    db.expire_all()
    reloaded = db.scalar(select(PortfolioDailySnapshot).where(PortfolioDailySnapshot.snapshot_date == TODAY))
    assert reloaded.metadata_["unexplained_cash_delta"] is True
    assert reloaded.daily_return is None
    assert reloaded.cumulative_twr is None


# --- obsolescencia del cash_carried_forward ---------------------------------

# Referencias fijas: 2026-11-24 martes, 25 miercoles, 26 jueves, 30 lunes.
TUESDAY = date(2026, 11, 24)
WEDNESDAY = date(2026, 11, 25)
THURSDAY = date(2026, 11, 26)
MONDAY = date(2026, 11, 30)


def test_cash_carried_forward_within_3_business_days(db):
    company = _company(db)
    _portfolio_positions(db, company, as_of=MONDAY)
    _cash(db, 500, THURSDAY)  # vie+lu = 2 dias habiles
    snapshot = PortfolioSnapshotService().capture(db, as_of=MONDAY)

    assert snapshot.cash_value_base == Decimal("500")
    assert snapshot.pricing_coverage == Decimal("1")
    assert snapshot.metadata_["cash_carried_forward"] == [
        {"cash_currency": "EUR", "valuation_date": THURSDAY.isoformat()}
    ]
    assert snapshot.metadata_["cash_stale_forward"] == []


def test_cash_carried_forward_exactly_3_business_days_is_still_fresh(db):
    company = _company(db)
    _portfolio_positions(db, company, as_of=MONDAY)
    _cash(db, 500, WEDNESDAY)  # jue+vie+lu = 3 dias habiles
    snapshot = PortfolioSnapshotService().capture(db, as_of=MONDAY)

    assert snapshot.pricing_coverage == Decimal("1")
    assert snapshot.metadata_["cash_stale_forward"] == []


def test_cash_stale_after_3_business_days_counts_as_missing(db):
    company = _company(db)
    _portfolio_positions(db, company, as_of=MONDAY)
    _cash(db, 500, TUESDAY)  # mie+jue+vie+lu = 4 dias habiles > 3
    snapshot = PortfolioSnapshotService().capture(db, as_of=MONDAY)

    assert snapshot.cash_value_base == Decimal("0")
    assert snapshot.pricing_coverage < Decimal("1")
    assert snapshot.metadata_["cash_carried_forward"] == []
    assert snapshot.metadata_["cash_stale_forward"] == [
        {"cash_currency": "EUR", "valuation_date": TUESDAY.isoformat()}
    ]
    assert snapshot.daily_return is None


def test_stale_cash_with_later_transaction_stays_not_carried_as_before(db):
    """La obsolescencia no cambia la regla de 'una operacion posterior mueve la
    caja': sigue sin arrastrarse, y ademas no se marca como obsoleta (ya no
    era candidata)."""
    company = _company(db)
    portfolio, _ = _portfolio_positions(db, company, as_of=MONDAY)
    _cash(db, 500, THURSDAY)
    db.add(
        Transaction(
            portfolio_id=portfolio.id,
            trade_date=MONDAY,
            action="buy",
            quantity=Decimal("1"),
            price=Decimal("10"),
            currency="EUR",
            external_id="buy-stale",
        )
    )
    db.commit()
    snapshot = PortfolioSnapshotService().capture(db, as_of=MONDAY)

    assert snapshot.metadata_["cash_carried_forward"] == []
    assert snapshot.metadata_["cash_stale_forward"] == []

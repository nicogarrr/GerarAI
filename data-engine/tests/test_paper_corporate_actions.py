"""Dividendos y splits del paper book: fuente etiquetada, cierres intocables."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import Tenant
from app.models.entities import Company, CorporateAction, DividendRecord
from app.models.paper_trading import PaperTrade
from app.schemas.paper_trading import PaperProposal
from app.services.paper_corporate_actions_service import (
    CLOSED_SPLIT_WARNING,
    PENDING_SPLIT_WARNING,
    accrued_dividends,
    sync_corporate_actions,
    sync_dividends,
    sync_splits_for_quote,
)
from app.services.paper_cost_service import PaperCostAssumptions, current_assumptions, execution_fee, pnl_net
from app.services.paper_trading_service import apply_quote, pnl, refresh_trades, scoreboard, trade_out

NOW = datetime(2026, 10, 8, 12, tzinfo=UTC)
COSTS = PaperCostAssumptions(commission_flat=Decimal("1.00"), spread_bps=Decimal("5"), version="supuesto-v1|fija=1.00|spread_bps=5")


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        session.add(Tenant(id=1, external_id="a"))
        session.commit()
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


def company(db, ticker="ASTS"):
    row = Company(ticker=ticker, name=ticker, exchange="NASDAQ", company_type="large_cap", valuation_model="dcf")
    db.add(row)
    db.flush()
    return row


def dividend(db, co, ex, amount, currency="USD", source="yahoo_finance"):
    row = DividendRecord(company_id=co.id, ex_date=ex, amount=Decimal(str(amount)), currency=currency, source=source)
    row.tenant_id = 1
    db.add(row)
    db.flush()
    return row


def split(db, co, effective, ratio, source="yahoo_finance"):
    row = CorporateAction(company_id=co.id, action_type="split", effective_date=effective, ratio=Decimal(str(ratio)), source=source)
    row.tenant_id = 1
    db.add(row)
    db.flush()
    return row


def body(**kwargs):
    return {"proposal_key": "run-1-ASTS", "ticker": "ASTS", "direction": "long",
            "horizon": "short", "thesis": "Una tesis simulada con fuente y riesgos", "conviction": "0.8",
            "proposed_entry": "100", "stop": "90", "target": "120", "quantity": "2",
            "inference_basis": "Inferido a partir de los documentos oficiales", **kwargs}


def trade(**kwargs):
    return PaperTrade(**PaperProposal(**body(**kwargs)).model_dump(), author="LLM",
                      inference_label="inferencia", status="pending", created_at=NOW - timedelta(days=1))


def quote(price=100, at=NOW, currency="USD"):
    return {"live_c": price, "live_t": at.timestamp(), "currency": currency}


def test_long_accrues_dividend_in_window(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    dividend(db, co, NOW.date() + timedelta(days=1), "0.5")
    accrual = accrued_dividends(db, row, until=NOW.date() + timedelta(days=2))
    assert accrual.total == Decimal("1.0")  # 0,5 x 2 acciones
    assert accrual.count == 1
    # Fuera de ventana no cuenta
    dividend(db, co, NOW.date() - timedelta(days=3), "9.99")  # anterior a la entrada
    assert accrued_dividends(db, row, until=NOW.date() + timedelta(days=2)).count == 1


def test_short_pays_dividend(db):
    co = company(db)
    row = trade(direction="short", stop=110, target=80)
    db.add(row)
    apply_quote(row, quote(102), NOW, costs=COSTS)
    dividend(db, co, NOW.date() + timedelta(days=1), "0.5")
    accrual = accrued_dividends(db, row, until=NOW.date() + timedelta(days=2))
    assert accrual.total == Decimal("-1.0")


def test_wrong_currency_skipped_and_counted(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    dividend(db, co, NOW.date() + timedelta(days=1), "0.5", currency="EUR")
    accrual = accrued_dividends(db, row, until=NOW.date() + timedelta(days=2))
    assert accrual.total == 0 and accrual.count == 0 and accrual.wrong_currency == 1


def test_uncertain_yahoo_group_excluded(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    ex = NOW.date() + timedelta(days=1)
    dividend(db, co, ex, "0.5")
    dividend(db, co, ex, "0.25")  # mismo dia ex, importe distinto: INCIERTO
    accrual = accrued_dividends(db, row, until=NOW.date() + timedelta(days=2))
    assert accrual.count == 0 and accrual.uncertain == 1 and accrual.total == 0


def test_split_adjusts_open_trade_idempotent(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    split(db, co, NOW.date() + timedelta(days=1), "4")
    assert sync_corporate_actions(db, row)
    assert row.quantity == Decimal(8)
    assert row.entry_price == Decimal("25.000000")
    assert row.stop == Decimal("22.500000")
    assert row.target == Decimal("30.000000")
    assert row.proposed_entry == Decimal("100.000000")  # propuesta: inmutable
    assert row.split_adjustments == 1
    assert "yahoo_finance" in row.last_corporate_action
    assert not sync_corporate_actions(db, row)  # idempotente
    assert row.quantity == Decimal(8)


def test_split_blocks_pending_fills(db):
    co = company(db)
    row = trade()
    db.add(row)
    db.flush()
    split(db, co, NOW.date() - timedelta(hours=12), "4")  # tras la propuesta, antes del fill
    result = refresh_trades(db, fetch_quote=lambda ticker: quote(99))
    row2 = db.get(PaperTrade, row.id)
    assert row2.corporate_action_warning == PENDING_SPLIT_WARNING
    assert row2.status == "pending"  # sin fill: niveles pre-split no son comparables
    assert row2.entry_price is None


def test_split_on_closed_flags_without_rewrite_and_excludes_hitrate(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    later = NOW + timedelta(days=2)
    apply_quote(row, quote(120, later), later, costs=COSTS)  # cierra por objetivo
    assert row.status == "closed"
    split(db, co, NOW.date() + timedelta(days=1), "4")  # dentro de (entrada, salida]
    assert sync_corporate_actions(db, row)
    assert row.corporate_action_warning == CLOSED_SPLIT_WARNING
    assert row.exit_price == Decimal("120")  # cierre intacto
    board = scoreboard([row], later)
    group = board["groups"][0]
    assert group["closed"] == 0  # excluida de las estadisticas
    assert group["closed_distorted"] == 1
    assert group["hit_rate"] is None


def test_closed_net_includes_dividends(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    dividend(db, co, NOW.date() + timedelta(days=1), "0.5")
    later = NOW + timedelta(days=3)
    apply_quote(row, quote(85, later), later, costs=COSTS)  # stop
    assert sync_dividends(db, row)
    assert row.dividends_total == Decimal("1.0")
    net = pnl_net(row, row.exit_price)
    gross = pnl(row, row.exit_price)
    assert net == gross - row.entry_fee - row.exit_fee + Decimal("1.0")
    out = trade_out(row, later)
    assert out["realized_pnl_net"] == net
    assert out["dividends_total"] == Decimal("1.0")
    assert out["dividends_count"] == 1
    assert out["dividends_source"] is not None



def test_london_trade_in_pence_accrues_gbx_dividends(db):
    """Yahoo cotiza Londres en GBp y la ingesta guarda el dividendo en GBX.

    Es la misma moneda y la misma unidad (peniques): antes se contaba como
    «divisa distinta» y el devengo quedaba en 0.
    """
    co = company(db, "VOD.L")
    row = trade(ticker="VOD.L", proposal_key="run-1-VOD")
    db.add(row)
    apply_quote(row, quote(100, currency="GBp"), NOW, costs=COSTS)
    dividend(db, co, NOW.date() + timedelta(days=1), "4.5", currency="GBX")
    accrual = accrued_dividends(db, row, until=NOW.date() + timedelta(days=2))
    assert accrual.wrong_currency == 0
    assert accrual.count == 1
    assert accrual.total == Decimal("9.0")  # 4,5 p x 2 acciones, en peniques


def test_split_invalidates_old_mark_and_blocks_delayed_quotes_across_refreshes(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes.paper_trading import router
    from app.core.database import get_db

    # Fija ambas caras de medianoche UTC sin depender de la hora de la prueba.
    now = NOW + timedelta(hours=14)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr("app.services.paper_trading_service.datetime", Clock)
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    apply_quote(row, quote(100, NOW + timedelta(hours=1)), NOW + timedelta(hours=1), costs=COSTS)
    split(db, co, now.date(), "4")
    db.commit()

    refresh_trades(db, fetch_quote=lambda ticker: {})
    assert row.quantity == Decimal(8)
    assert row.entry_price == Decimal(25)
    assert row.mark_at is None and row.mark_price is None
    assert trade_out(row, now)["unrealized_pnl"] is None

    app = FastAPI()
    app.include_router(router, prefix="/paper-trading")
    app.dependency_overrides[get_db] = lambda: db
    delayed = quote(100, NOW + timedelta(hours=2))
    monkeypatch.setattr("app.api.routes.market.market_quote", lambda ticker: delayed)
    with TestClient(app) as client:
        response = client.post(f"/paper-trading/proposals/{row.id}/close")
        assert response.status_code == 409, response.text
        proposal = client.get("/paper-trading/proposals").json()[0]
        assert proposal["status"] == "open"
        assert proposal["quote_status"] == "sin_datos"
        assert proposal["realized_pnl"] is None

    refresh_trades(db, fetch_quote=lambda ticker: quote(25, now))
    assert row.status == "open"
    assert row.split_adjustments == 1
    assert trade_out(row, now)["unrealized_pnl"] == Decimal(0)


def test_announced_future_split_cannot_adjust_or_close_today(db):
    co = company(db)
    row = trade()
    db.add(row)
    now = datetime.now(UTC)
    entry = now - timedelta(days=2)
    row.created_at = entry - timedelta(days=1)
    apply_quote(row, quote(100, entry), entry, costs=COSTS)
    split(db, co, now.date() + timedelta(days=1), "4")
    refresh_trades(db, fetch_quote=lambda ticker: quote(100, now))
    assert row.quantity == Decimal(2)
    assert row.entry_price == Decimal(100)
    assert row.split_adjustments is None
    assert row.status == "open"


@pytest.mark.parametrize(("direction", "sign"), [("long", 1), ("short", -1)])
def test_refresh_values_dividends_at_each_share_scale_with_reverse_split(db, direction, sign):
    # BCF-02: dos acciones -> ocho -> cuatro. Cada importe existía ANTES
    # del siguiente cambio, y un dividendo del mismo día ya usa la base nueva.
    now = datetime.now(UTC)
    start = now - timedelta(days=6)
    co = company(db)
    row = trade() if direction == "long" else trade(direction="short", stop=110, target=80)
    row.created_at = start - timedelta(days=1)
    db.add(row)
    apply_quote(row, quote(100, start), start, costs=COSTS)
    split(db, co, (start + timedelta(days=2)).date(), "4")
    reverse = split(db, co, (start + timedelta(days=4)).date(), "0.5")
    reverse.action_type = "reverse_split"
    for day, amount in [(1, "1"), (2, "0.25"), (3, "0.125"), (4, "0.5")]:
        stamp = start + timedelta(days=day)
        dividend(db, co, stamp.date(), amount).fetched_at = stamp
    db.commit()

    for _ in range(2):
        refresh_trades(db, fetch_quote=lambda ticker: quote(50, now))
        out = trade_out(row, now)
        assert out["quantity"] == Decimal("4")
        assert out["split_adjustments"] == 2
        assert out["dividends_total"] == Decimal(sign * 7)  # 2 + 2 + 1 + 2
        assert out["dividends_count"] == 4 and out["dividends_uncertain"] == 0
        exit_fee = execution_fee(Decimal(50), row.quantity, current_assumptions())
        assert out["unrealized_pnl_net"] == Decimal(sign * 7) - row.entry_fee - exit_fee


@pytest.mark.parametrize(
    ("source", "fetched_day", "amount", "total", "uncertain"),
    [
        ("yahoo_finance", 1, "1", "2", 0),   # original, ya en base ex
        ("yahoo_finance", 3, "0.25", "2", 0),  # reajustado: no dividir dos veces
        ("fmp", 1, "1", "2", 0),
        ("fmp", 3, "1", "0", 1),  # no consta si FMP usó adjDividend o dividend
        ("yahoo_finance", None, "1", "0", 1),
        ("yahoo_finance", 2, "1", "0", 1),  # solo conocemos el día efectivo
    ],
)
def test_dividend_basis_uses_fetch_date_and_provider(db, source, fetched_day, amount, total, uncertain):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    rec = dividend(db, co, NOW.date() + timedelta(days=1), amount, source=source)
    if fetched_day is not None:
        rec.fetched_at = NOW + timedelta(days=fetched_day)
    split(db, co, NOW.date() + timedelta(days=2), "4")
    until = NOW.date() + timedelta(days=4)
    sync_splits_for_quote(db, row, as_of=until)
    accrual = accrued_dividends(db, row, until=until)
    assert accrual.total == Decimal(total)
    assert accrual.count == 1 - uncertain and accrual.uncertain == uncertain
    assert row.quantity == Decimal(8)


def test_dividend_split_from_another_tenant_does_not_change_accrual(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    dividend(db, co, NOW.date() + timedelta(days=1), "1")
    db.add(Tenant(id=2, external_id="b"))
    db.flush()
    db.info["tenant_id"] = 2
    db.add(CorporateAction(
        tenant_id=2, company_id=co.id, action_type="split",
        effective_date=NOW.date() + timedelta(days=2), ratio=Decimal(4),
    ))
    db.flush()
    db.info["tenant_id"] = 1
    accrual = accrued_dividends(db, row, until=NOW.date() + timedelta(days=4))
    assert accrual.total == Decimal(2) and accrual.uncertain == 0


def test_yahoo_updated_after_close_converts_units_without_rewriting_closed_trade(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    end = NOW + timedelta(days=2)
    apply_quote(row, quote(121, end), end, costs=COSTS)
    assert row.status == "closed"
    dividend(db, co, NOW.date() + timedelta(days=1), "0.25").fetched_at = NOW + timedelta(days=4)
    split(db, co, NOW.date() + timedelta(days=3), "4")
    accrual = accrued_dividends(db, row, until=end.date())
    assert accrual.total == Decimal(2) and accrual.count == 1
    assert row.quantity == Decimal(2) and row.exit_price == Decimal(121)


def test_lost_split_history_marks_dividend_uncertain(db):
    co = company(db)
    row = trade()
    db.add(row)
    apply_quote(row, quote(100), NOW, costs=COSTS)
    dividend(db, co, NOW.date() + timedelta(days=1), "1").fetched_at = NOW + timedelta(days=1)
    row.applied_split_ids, row.split_adjustments = "999", 1
    accrual = accrued_dividends(db, row, until=NOW.date() + timedelta(days=3))
    assert accrual.uncertain == 1 and accrual.count == 0 and accrual.total == 0

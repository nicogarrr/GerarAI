"""Backfill profundo (2 anos) por lotes: seleccion, rotacion, presupuesto y actores."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, MarketPrice
from app.services import market_close_sync as mcs
from app.services.propicks_price_service import PriceBar

TODAY = date(2026, 12, 8)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _co(db, ticker, **over):
    kw = dict(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD", sector="S", industry="I",
        company_type="holding", valuation_model="unassigned", special_sources=[],
        special_risks=[], factor_tags=[],
    )
    kw.update(over)
    c = Company(**kw)
    db.add(c)
    db.flush()
    return c


def _prices(db, company, n, *, start=None, close="10"):
    start = start or TODAY - timedelta(days=1)
    for i in range(n):
        d = start - timedelta(days=i)
        db.add(MarketPrice(company_id=company.id, date=d, open=Decimal(close), high=Decimal(close),
                           low=Decimal(close), close=Decimal(close), adj_close=Decimal(close),
                           source="yfinance"))
    db.flush()


def test_closes_boundary_251_is_lacking_252_is_not(db):
    a, b = _co(db, "AAA"), _co(db, "BBB")
    _prices(db, a, 251)
    _prices(db, b, 252)
    assert mcs.companies_lacking_deep_history(db, today=TODAY) == [a.id]


def test_closes_outside_the_window_or_zero_do_not_count(db):
    old = _co(db, "OLD")
    _prices(db, old, 300, start=TODAY - timedelta(days=401))
    zero = _co(db, "ZER")
    _prices(db, zero, 300, close="0")
    edge = _co(db, "EDG")
    _prices(db, edge, 252, start=TODAY - timedelta(days=1))
    assert set(mcs.companies_lacking_deep_history(db, today=TODAY)) == {old.id, zero.id}


def test_window_start_day_is_included(db):
    c = _co(db, "WIN")
    _prices(db, c, 251, start=TODAY - timedelta(days=1))
    db.add(MarketPrice(company_id=c.id, date=TODAY - timedelta(days=400), open=1,
                       high=1, low=1, close=1, adj_close=1, source="yfinance"))
    db.flush()
    assert mcs.companies_lacking_deep_history(db, today=TODAY) == []


def test_delisted_and_no_symbol_companies_are_skipped(db):
    live = _co(db, "LIV")
    _co(db, "DEL", delisted_at=datetime(2026, 1, 1, tzinfo=UTC))
    _co(db, "NOS", exchange="UNKNOWNX", currency="EUR")
    assert mcs.companies_lacking_deep_history(db, today=TODAY) == [live.id]


def test_ids_filter_restricts_the_selection(db):
    a, b = _co(db, "AAA"), _co(db, "BBB")
    assert mcs.companies_lacking_deep_history(db, today=TODAY, ids=[b.id]) == [b.id]
    assert mcs.companies_lacking_deep_history(db, today=TODAY, ids=[]) == []
    assert set(mcs.companies_lacking_deep_history(db, today=TODAY)) == {a.id, b.id}


def test_deep_backfill_asks_for_two_years_and_writes(db):
    c = _co(db, "AAA")
    seen = {}

    def fetcher(symbols, period):
        seen["period"] = period
        return {"AAA": [PriceBar(date(2026, 12, 1), Decimal("5"), Decimal("5"), 1)]}

    out = mcs.backfill_company_history(db, c, fetcher=fetcher, today=TODAY, deep=True)
    assert seen["period"] == "2y" and out["status"] == "ok" and out["period"] == "2y"


def test_standard_backfill_still_uses_one_year(db):
    c = _co(db, "AAA")
    seen = {}

    def fetcher(symbols, period):
        seen["period"] = period
        return {"AAA": [PriceBar(date(2026, 12, 1), Decimal("5"), Decimal("5"), 1)]}

    mcs.backfill_company_history(db, c, fetcher=fetcher, today=TODAY)
    assert seen["period"] == "1y"


def test_deep_backfill_skips_when_there_are_enough_closes_even_if_history_starts_late(db):
    c = _co(db, "AAA")
    _prices(db, c, 260)
    out = mcs.backfill_company_history(db, c, fetcher=lambda s, period: pytest.fail("no debe descargar"),
                                       today=TODAY, deep=True)
    assert out == {"status": "skipped", "reason": "historico suficiente"}


def test_deep_backfill_with_a_source_without_bars_is_declared_skip(db):
    c = _co(db, "AAA")
    out = mcs.backfill_company_history(db, c, fetcher=lambda s, period: {}, today=TODAY, deep=True)
    assert out == {"status": "skipped", "reason": "fuente sin barras"}


def _companies(db, n):
    return [_co(db, f"T{i:02d}").id for i in range(n)]


def test_enqueue_respects_the_budget_and_staggers(db):
    ids = _companies(db, 10)
    sent = []
    out = mcs.enqueue_deep_price_backfills(
        db, tenant_id=7, user_id="u", budget=4, stagger_ms=1000, today=TODAY,
        sender=lambda *a: sent.append(a),
    )
    assert out["pending"] == 10 and out["enqueued"] == 4
    assert [d for *_, d in sent] == [0, 1000, 2000, 3000]
    assert all(t == 7 and u == "u" for _, t, u, _ in sent)
    assert {c for c, *_ in sent} <= set(ids)


def test_enqueue_rotates_by_day_so_everybody_gets_a_turn(db):
    ids = _companies(db, 6)
    seen = set()
    for k in range(3):
        sent = []
        mcs.enqueue_deep_price_backfills(
            db, budget=2, today=date(2026, 12, 8) + timedelta(days=k), sender=lambda *a, s=sent: s.append(a[0]),
        )
        seen |= set(sent)
    # budget 2 con 6 pendientes: tres dias consecutivos con offset ordinal*2 % 6 cubren los 6
    assert seen == set(ids)


def test_enqueue_offset_is_ordinal_times_budget_mod_pending(db):
    _companies(db, 5)
    out = mcs.enqueue_deep_price_backfills(db, budget=2, today=TODAY, sender=lambda *a: None)
    assert out["offset"] == (TODAY.toordinal() * 2) % 5


def test_enqueue_with_zero_budget_or_nothing_pending_does_nothing(db):
    _companies(db, 3)
    calls = []
    zero = mcs.enqueue_deep_price_backfills(db, budget=0, today=TODAY, sender=lambda *a: calls.append(a))
    assert zero == {"pending": 3, "enqueued": 0, "offset": 0} and calls == []
    neg = mcs.enqueue_deep_price_backfills(db, budget=-1, today=TODAY, sender=lambda *a: calls.append(a))
    assert neg["enqueued"] == 0 and calls == []


def test_enqueue_with_no_pending_returns_zero(db):
    c = _co(db, "AAA")
    _prices(db, c, 260)
    out = mcs.enqueue_deep_price_backfills(db, today=TODAY, sender=lambda *a: pytest.fail("nada"))
    assert out == {"pending": 0, "enqueued": 0, "offset": 0}


def test_default_budget_is_25(db):
    assert mcs.DEEP_BATCH_BUDGET == 25 and mcs.DEEP_MIN_CLOSES == 252 and mcs.DEEP_PERIOD == "2y"
    _companies(db, 30)
    out = mcs.enqueue_deep_price_backfills(db, today=TODAY, sender=lambda *a: None)
    assert out["enqueued"] == 25


def test_default_sender_sends_the_deep_flag(monkeypatch):
    from app.workers import dramatiq_app

    captured = {}
    monkeypatch.setattr(
        dramatiq_app.backfill_company_price_history, "send_with_options",
        lambda **kw: captured.update(kw),
    )
    mcs._send_deep_backfill(5, 7, "u", 2000)
    assert captured == {"args": (5,), "kwargs": {"tenant_id": 7, "user_id": "u", "deep": True}, "delay": 2000}


def test_actor_passes_deep_to_the_service(monkeypatch, db):
    from app.workers import dramatiq_app

    c = _co(db, "AAA")
    seen = {}
    monkeypatch.setattr(dramatiq_app, "_session", lambda t, u: db)
    monkeypatch.setattr(mcs, "backfill_company_history",
                        lambda _db, company, deep=False: seen.update(deep=deep) or {"status": "ok"})
    monkeypatch.setattr(db, "close", lambda: None)
    out = dramatiq_app.backfill_company_price_history.fn(c.id, 1, "u", deep=True)
    assert seen == {"deep": True} and out["status"] == "ok"
    dramatiq_app.backfill_company_price_history.fn(c.id, 1, "u")
    assert seen == {"deep": False}


def test_batch_actor_delegates_and_reports(monkeypatch, db):
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app, "_session", lambda t, u: db)
    monkeypatch.setattr(db, "close", lambda: None)
    monkeypatch.setattr(mcs, "enqueue_deep_price_backfills",
                        lambda _db, tenant_id, user_id: {"pending": 3, "enqueued": 2, "offset": 1,
                                                         "ctx": (tenant_id, user_id)})
    out = dramatiq_app.enqueue_deep_price_backfills.fn(9, "usr")
    assert out == {"actor": "enqueue_deep_price_backfills", "pending": 3, "enqueued": 2, "offset": 1,
                   "ctx": (9, "usr")}


def test_batch_actor_without_context_is_handled(monkeypatch):
    from app.workers import dramatiq_app

    def boom(t, u):
        raise ValueError("sin tenant")

    monkeypatch.setattr(dramatiq_app, "_session", boom)
    monkeypatch.setattr(dramatiq_app, "_handle_actor_error", lambda name, exc, **kw: {"err": name})
    assert dramatiq_app.enqueue_deep_price_backfills.fn(None, None) == {"err": "enqueue_deep_price_backfills"}


def test_batch_actor_error_rolls_back_and_is_handled(monkeypatch, db):
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app, "_session", lambda t, u: db)
    monkeypatch.setattr(db, "close", lambda: None)
    rolled = []
    monkeypatch.setattr(dramatiq_app, "_rollback", lambda d: rolled.append(d))
    monkeypatch.setattr(mcs, "enqueue_deep_price_backfills", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(dramatiq_app, "_handle_actor_error", lambda name, exc, **kw: {"err": name})
    assert dramatiq_app.enqueue_deep_price_backfills.fn(1, "u") == {"err": "enqueue_deep_price_backfills"}
    assert rolled == [db]


def test_taxonomy_and_wrapper(monkeypatch):
    from app.workers import dramatiq_app, queue_taxonomy, scheduler

    assert queue_taxonomy.ACTOR_CLASS["enqueue_deep_price_backfills"] == queue_taxonomy.INGESTA
    assert dramatiq_app.enqueue_deep_price_backfills.queue_name == dramatiq_app.backfill_company_price_history.queue_name
    got = {}
    monkeypatch.setattr(scheduler, "enqueue_once", lambda actor, **kw: got.update(actor=actor) or {"ok": 1})
    assert scheduler.enqueue_deep_price_backfills_once() == {"ok": 1}
    assert got["actor"] is scheduler.enqueue_deep_price_backfills


def test_scheduler_registers_the_daily_cron_outside_the_official_closes_window(monkeypatch):
    from app.workers import scheduler as sched

    seen = {}
    orig = sched._register

    def spy(scheduler, func, trigger, *, job_id, **kw):
        orig(scheduler, func, trigger, job_id=job_id, **kw)
        seen[job_id] = (trigger, dict(kw), func)

    monkeypatch.setenv("CAVAAI_ENABLE_DEEP_PRICE_BACKFILL", "1")
    monkeypatch.setattr(sched, "_register", spy)
    sched.build_scheduler(background=True)
    trigger, kw, func = seen["deep_price_backfill_daily"]
    assert trigger == "cron" and (kw["hour"], kw["minute"]) == (3, 10)
    assert func is sched.enqueue_deep_price_backfills_once


def test_deep_backfill_cron_off_por_defecto(monkeypatch):
    """Sin la variable, y con "0", el cron diario NO se registra (composicion
    final del deploy). Mata los mutantes `if True` y `if getenv(...) truthy`."""
    from app.workers import scheduler as sched

    for valor in (None, "0"):
        seen = {}
        if valor is None:
            monkeypatch.delenv("CAVAAI_ENABLE_DEEP_PRICE_BACKFILL", raising=False)
        else:
            monkeypatch.setenv("CAVAAI_ENABLE_DEEP_PRICE_BACKFILL", valor)
        monkeypatch.setattr(sched, "_register", lambda scheduler, func, trigger, *, job_id, **kw: seen.update({job_id: trigger}))
        sched.build_scheduler(background=True)
        assert "deep_price_backfill_daily" not in seen, f"registrado con valor={valor!r}"


def test_a_close_one_day_past_the_window_does_not_count(db):
    c = _co(db, "WIN")
    _prices(db, c, 251, start=TODAY - timedelta(days=1))
    db.add(MarketPrice(company_id=c.id, date=TODAY - timedelta(days=401), open=1, high=1, low=1,
                       close=1, adj_close=1, source="yfinance"))
    db.flush()
    assert mcs.companies_lacking_deep_history(db, today=TODAY) == [c.id]

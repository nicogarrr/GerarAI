"""Rango de peticion Flex para curar huecos: plan de fechas, download con
fechas, ancla del flujo global y aceptacion de informes de rango."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

from sqlalchemy import select

import app.services.market_close_sync as prices
from app.core.database import SessionLocal, init_db
from app.models import Transaction
from app.services import ibkr_connection_service as service
from tests.test_ibkr_tenant_connection import report, save, settings, tenant

# 2026-11-30 es lunes; 2026-12-03 es jueves (referencias fijas de los tests).
MONDAY = date(2026, 11, 30)
THURSDAY = date(2026, 12, 3)


# --- gap_request_plan -----------------------------------------------------


def test_plan_without_statement_date_asks_default_period():
    plan = service.gap_request_plan(None, today=THURSDAY)
    assert plan == (None, None, False)


def test_plan_without_gap_asks_default_period():
    # Ultimo extracto = ultimo dia habil cerrado (miercoles 2): no hay hueco.
    plan = service.gap_request_plan(date(2026, 12, 2), today=THURSDAY)
    assert plan == (None, None, False)
    # Extracto de HOY (todavia no cerrado): tampoco hay hueco.
    assert service.gap_request_plan(THURSDAY, today=THURSDAY) == (None, None, False)


def test_plan_covers_gap_from_day_after_statement_to_last_closed_business_day():
    plan = service.gap_request_plan(date(2026, 11, 27), today=THURSDAY)
    assert plan.from_date == "20261128"
    assert plan.to_date == "20261202"
    assert plan.capped is False


def test_plan_weekend_math_lands_on_friday():
    # Hoy lunes: el ultimo habil cerrado es el viernes 27.
    assert service.last_closed_business_day(MONDAY) == date(2026, 11, 27)
    # Extracto del jueves 26: el rango es solo el viernes.
    plan = service.gap_request_plan(date(2026, 11, 26), today=MONDAY)
    assert plan.from_date == "20261127" and plan.to_date == "20261127"
    # Extracto del viernes 27: sin hueco.
    assert service.gap_request_plan(date(2026, 11, 27), today=MONDAY) == (None, None, False)
    # Domingo y sabado tambien caen al viernes.
    assert service.last_closed_business_day(date(2026, 11, 29)) == date(2026, 11, 27)
    assert service.last_closed_business_day(date(2026, 11, 28)) == date(2026, 11, 27)


def test_plan_cap_over_365_days_falls_back_with_notice():
    # IBKR Flex Web Service acepta como maximo 365 dias por peticion.
    capped = service.gap_request_plan(date(2025, 11, 1), today=THURSDAY)
    assert capped == (None, None, True)
    # Justo 365 dias: permitido.
    plan = service.gap_request_plan(date(2025, 12, 2), today=THURSDAY)
    assert plan.from_date == "20251203" and plan.to_date == "20261202"
    assert plan.capped is False
    # 366 dias: capped.
    assert service.gap_request_plan(date(2025, 12, 1), today=THURSDAY) == (None, None, True)


# --- download -------------------------------------------------------------


def test_download_forwards_dates_to_the_client(monkeypatch):
    captured: dict[str, str | None] = {}

    class FakeClient:
        def __init__(self, token, query_id):
            pass

        async def fetch_latest_xml(self, from_date=None, to_date=None):
            captured["from"] = from_date
            captured["to"] = to_date
            return "<xml/>"

    monkeypatch.setattr(service, "IBKRFlexClient", FakeClient)
    assert (
        asyncio.run(service.download("1234567890123456", "12345", from_date="20261128", to_date="20261202"))
        == "<xml/>"
    )
    assert captured == {"from": "20261128", "to": "20261202"}
    asyncio.run(service.download("1234567890123456", "12345"))
    assert captured == {"from": None, "to": None}


# --- check_report con informe de rango ------------------------------------


def test_check_report_accepts_rows_dated_inside_the_requested_range():
    # Un extracto real de rango trae filas por dia: cualquier fecha del periodo vale.
    today = date.today()
    from_day = (today - timedelta(days=4)).strftime("%Y%m%d")
    mid = (today - timedelta(days=2)).strftime("%Y%m%d")
    xml = report(position_date=mid, cash_date=mid).replace("toDate=", f'fromDate="{from_day}" toDate=')
    assert service.check_report(xml, "U123456") == today


def test_check_report_rejects_rows_outside_the_requested_range():
    import pytest

    today = date.today()
    from_day = (today - timedelta(days=4)).strftime("%Y%m%d")
    for bad in ((today + timedelta(days=1)).strftime("%Y%m%d"), (today - timedelta(days=5)).strftime("%Y%m%d")):
        xml = report(position_date=bad, cash_date=bad).replace("toDate=", f'fromDate="{from_day}" toDate=')
        with pytest.raises(service.SyncError, match="fechas distintas"):
            service.check_report(xml, "U123456")


# --- import_report con informe de rango -----------------------------------


def _range_report(from_day: str, to_day: str, trade_day: str) -> str:
    return (
        report()
        .replace(
            "toDate=",
            f'fromDate="{from_day}" toDate=',
        )
        .replace(
            "</FlexStatement>",
            f'<Trades><Trade accountId="U123456" assetCategory="STK" symbol="TEST" currency="USD" buySell="BUY" quantity="2" tradePrice="9" tradeDate="{trade_day}" tradeID="synthetic-gap-trade-1" /></Trades></FlexStatement>',
        )
    )


def test_import_report_accepts_range_statement_and_heals_gap(monkeypatch):
    monkeypatch.setattr(prices, "enqueue_price_backfills", lambda *a, **k: 0)
    today = date.today()
    from_day = (today - timedelta(days=3)).strftime("%Y%m%d")
    trade_day = (today - timedelta(days=2)).strftime("%Y%m%d")
    xml = _range_report(from_day, today.strftime("%Y%m%d"), trade_day)
    init_db()
    with SessionLocal() as db:
        tenant(db)
        save(db)
        row = service.connection(db)
        row.statement_date = today - timedelta(days=4)
        db.commit()
        _, _, account, revision = service.credentials(db, settings())
        result = service.import_report(db, xml, account, revision)["last_sync"]
        assert result["period_start"] == today - timedelta(days=3)
        assert result["period_end"] == today
        assert result["counts"]["trades_imported"] == 1
        assert service.connection(db).statement_date == today
        assert len(db.scalars(select(Transaction)).all()) == 1
        # Reimportar el mismo rango: idempotente por external_id.
        again = service.import_report(db, xml, account, revision)["last_sync"]
        assert again["counts"]["trades_imported"] == 0
        assert len(db.scalars(select(Transaction)).all()) == 1


def test_stale_single_day_report_is_still_rejected():
    init_db()
    with SessionLocal() as db:
        tenant(db)
        save(db)
        row = service.connection(db)
        row.statement_date = date.today() + timedelta(days=30)
        db.commit()
        _, _, account, revision = service.credentials(db, settings())
        import pytest

        with pytest.raises(service.SyncError, match="anterior"):
            service.import_report(
                db,
                _range_report(
                    date.today().strftime("%Y%m%d"),
                    date.today().strftime("%Y%m%d"),
                    date.today().strftime("%Y%m%d"),
                ),
                account,
                revision,
            )


# --- note_receipt ---------------------------------------------------------


def test_note_receipt_annotates_running_receipt_and_import_preserves_it(monkeypatch):
    monkeypatch.setattr(prices, "enqueue_price_backfills", lambda *a, **k: 0)
    init_db()
    with SessionLocal() as db:
        tenant(db)
        save(db)
        _, _, account, revision = service.credentials(db, settings())
        receipt_id = service.start_receipt(db, revision=revision, origin="scheduled")
        service.note_receipt(db, receipt_id, "gap_request_capped", True)
        service.note_receipt(db, None, "ignored", True)
        result = service.import_report(db, report(), account, revision, receipt_id=receipt_id)["last_sync"]
        assert result["counts"]["gap_request_capped"] is True
        assert "ignored" not in result["counts"]
        # Un receipt ya cerrado no se anota.
        service.note_receipt(db, receipt_id, "late", True)
        assert "late" not in service.view(db)["last_sync"]["counts"]


# --- latest_imported_report_date ------------------------------------------


def test_latest_imported_report_date_anchors_on_raw_rows(monkeypatch):
    monkeypatch.setattr(prices, "enqueue_price_backfills", lambda *a, **k: 0)
    init_db()
    with SessionLocal() as db:
        owner = tenant(db)
        save(db)
        _, _, account, revision = service.credentials(db, settings())
        assert service.latest_imported_report_date(db, owner) is None
        service.import_report(db, report(), account, revision)
        assert service.latest_imported_report_date(db, owner) == date.today()
        other = tenant(db)
        assert service.latest_imported_report_date(db, other) is None

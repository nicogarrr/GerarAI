"""Subcausa cerrada del error "report" en el receipt de IBKR (sin mensajes ni datos del extracto)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.database import SessionLocal, init_db
from app.models import IBKRSyncReceipt
from app.services import ibkr_connection_service as service
from tests.test_ibkr_tenant_connection import report, save, tenant


@pytest.fixture()
def db():
    init_db()
    with SessionLocal() as session:
        tenant(session)
        yield session


@pytest.mark.parametrize(
    ("xml", "reason"),
    [
        ("x" * 20_000_001, "too_large"),
        ("<not-xml", "incomplete_or_pending"),
        (report(account="U999999"), "account_or_date_mismatch"),
        (report(position_date="20200101"), "dates_differ"),
        (report(cash_date="20200101"), "dates_differ"),
        (report().replace("CashReport", "WrongSection"), "missing_sections"),
    ],
)
def test_check_report_marks_the_failed_validation(xml, reason):
    with pytest.raises(service.SyncError) as exc:
        service.check_report(xml, "U123456")
    assert exc.value.kind == "report"
    assert exc.value.reason == reason
    assert service.error_reason(exc.value) == reason


@pytest.mark.parametrize("bad_date", ["not-a-date", "2026-13-45", "20261345"])
def test_unparseable_report_date_maps_to_dates_differ(monkeypatch, bad_date):
    # validate_flex_xml rechaza antes una fecha ilegible (incomplete_or_pending); se anula para
    # fijar la rama defensiva de check_report que convierte el ValueError de parseo.
    monkeypatch.setattr(service, "validate_flex_xml", lambda xml: [])
    with pytest.raises(service.SyncError) as exc:
        service.check_report(report(position_date=bad_date), "U123456")
    assert exc.value.kind == "report"
    assert exc.value.reason == "dates_differ"


def test_reason_vocabulary_is_exactly_these_seven():
    assert frozenset({
        "too_large", "incomplete_or_pending", "account_or_date_mismatch", "missing_sections",
        "missing_report_date", "dates_differ", "statement_older",
    }) == service.ERROR_REASONS


def test_older_statement_has_its_own_reason(db):
    save(db)
    row = service.connection(db)
    row.statement_date = date.today() + timedelta(days=30)
    db.commit()
    with pytest.raises(service.SyncError) as exc:
        service.import_report(db, report(), "U123456", 1)
    assert exc.value.reason == "statement_older"


def test_every_reason_in_the_vocabulary_is_raised_by_some_site():
    import inspect

    source = inspect.getsource(service)
    # missing_report_date es la guarda de ultima linea de check_report: validate_flex_xml la
    # alcanza antes (incomplete_or_pending), asi que no tiene caso de entrada propio.
    for reason in service.ERROR_REASONS:
        assert f'reason="{reason}"' in source


def test_error_reason_ignores_unknown_or_missing_values():
    assert service.error_reason(ValueError("x")) is None
    assert service.error_reason(service.SyncError("report", "m")) is None
    assert service.error_reason(service.SyncError("report", "m", reason="inventado")) is None


def test_record_failure_persists_only_known_reasons_in_counts(db):
    save(db)
    ok = service.start_receipt(db, revision=1, origin="scheduled")
    service.record_failure(db, revision=1, receipt_id=ok, error_code="report", error_reason="dates_differ")
    receipt = db.get(IBKRSyncReceipt, ok)
    assert receipt.error_code == "report"
    assert receipt.counts["error_reason"] == "dates_differ"
    assert receipt.counts["origin"] == "scheduled"  # no pisa los counts existentes

    save(db)
    bad = service.start_receipt(db, revision=1, origin="manual")
    service.record_failure(db, revision=1, receipt_id=bad, error_code="report", error_reason="texto libre del extracto")
    assert "error_reason" not in db.get(IBKRSyncReceipt, bad).counts

    none = service.start_receipt(db, revision=1)
    service.record_failure(db, revision=1, receipt_id=none, error_code="report")
    assert "error_reason" not in db.get(IBKRSyncReceipt, none).counts


def test_manual_route_stores_the_reason_of_a_report_failure(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    from app.api.routes import settings as routes
    from tests.test_ibkr_tenant_connection import settings

    init_db()
    monkeypatch.setattr(routes, "get_settings", settings)

    async def download(*args, **kwargs):
        return report(position_date="20200101")  # posiciones fechadas fuera del periodo

    monkeypatch.setattr(service, "download", download)
    with SessionLocal() as db:
        owner = tenant(db)
        save(db)
        with pytest.raises(HTTPException):
            asyncio.run(routes.sync_ibkr_connection(db))
    with SessionLocal() as db:
        db.info["tenant_id"] = owner
        last = service.view(db)["last_sync"]
        assert last["error_code"] == "report"
        assert last["counts"]["error_reason"] == "dates_differ"

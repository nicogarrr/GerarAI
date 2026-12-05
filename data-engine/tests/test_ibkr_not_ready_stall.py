"""not_ready de IBKR: periodo y mensaje en el receipt, racha y atasco >24 h.

Veracidad: el receipt guarda QUE extracto se rechazo y por que; tras 24 h el
mensaje al usuario dice la verdad (desde cuando, cuantos intentos, ultimo
extracto valido) y se baja a un intento al dia. Nada se importa ignorando el PyG.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import dramatiq
import pytest

from app.core.database import SessionLocal, init_db
from app.models import IBKRConnection, IBKRSyncReceipt
from app.services import ibkr_connection_service as service
from app.workers import dramatiq_app as worker
from tests.test_ibkr_tenant_connection import save, tenant

NOT_READY_XML = (
    "<FlexQueryResponse><FlexStatements>"
    '<FlexStatement accountId="U1234567" fromDate="20261203" toDate="20261204">'
    "<Message>Realized P/L is not ready for account U1234567; realized fields are disabled.</Message>"
    "</FlexStatement></FlexStatements></FlexQueryResponse>"
)


@pytest.fixture()
def db():
    init_db()
    with SessionLocal() as session:
        tenant(session)
        yield session


def _receipt(db, *, hours_ago, result="error", code="not_ready", revision=1):
    row = IBKRSyncReceipt(
        tenant_id=db.info["tenant_id"],
        revision=revision,
        result=result,
        error_code=code,
        started_at=datetime.now(UTC) - timedelta(hours=hours_ago),
    )
    db.add(row)
    db.commit()
    return row.id


# --- statement_period / not_ready_message ------------------------------------


def test_statement_period_reads_both_formats_and_never_raises():
    assert service.statement_period(NOT_READY_XML) == (date(2026, 12, 3), date(2026, 12, 4))
    iso = '<R><FlexStatement fromDate="2026-12-03" toDate="2026-12-04;x"/></R>'
    assert service.statement_period(iso) == (date(2026, 12, 3), date(2026, 12, 4))
    assert service.statement_period("<no-xml") == (None, None)
    assert service.statement_period("<R/>") == (None, None)
    assert service.statement_period('<R><FlexStatement fromDate="bad" toDate=""/></R>') == (None, None)


def test_not_ready_message_is_only_that_message_redacted_and_capped():
    text = service.not_ready_message(NOT_READY_XML)
    assert text == "Realized P/L is not ready for account [cuenta]; realized fields are disabled."
    assert "U1234567" not in text
    long_xml = "<R><Message>" + "Realized P/L is not ready " + "x" * 500 + "</Message></R>"
    assert len(service.not_ready_message(long_xml)) == 300
    other = "<R><Message>Other notice</Message></R>"
    assert service.not_ready_message(other) is None
    assert service.not_ready_message("<no-xml") is None
    assert service.not_ready_message("<R><Other>Realized P/L is not ready</Other></R>") is None


# --- not_ready_streak / stalled ------------------------------------------------


def test_streak_counts_consecutive_not_ready_of_same_revision_and_stops_at_other(db):
    save(db)
    _receipt(db, hours_ago=80, code="credentials")  # corta la racha
    _receipt(db, hours_ago=50)
    _receipt(db, hours_ago=30, result="running", code=None)  # en curso: ni suma ni corta
    _receipt(db, hours_ago=26)
    _receipt(db, hours_ago=2)
    _receipt(db, hours_ago=1, revision=7)  # otra revision: ignorada
    count, first = service.not_ready_streak(db, db.info["tenant_id"], 1)
    assert count == 3
    assert abs((datetime.now(UTC) - first) - timedelta(hours=50)) < timedelta(minutes=1)


def test_streak_is_broken_by_a_success_and_empty_without_receipts(db):
    save(db)
    assert service.not_ready_streak(db, db.info["tenant_id"], 1) == (0, None)
    _receipt(db, hours_ago=40)
    _receipt(db, hours_ago=20, result="synced", code=None)
    _receipt(db, hours_ago=2)
    count, _ = service.not_ready_streak(db, db.info["tenant_id"], 1)
    assert count == 1


def test_stalled_boundary_is_24_hours(db):
    save(db)
    tid = db.info["tenant_id"]
    now = datetime.now(UTC)
    row = IBKRSyncReceipt(
        tenant_id=tid,
        revision=1,
        result="error",
        error_code="not_ready",
        started_at=now - timedelta(hours=24),
    )
    db.add(row)
    db.commit()
    assert service.not_ready_stalled(db, tid, 1, now=now) is True
    row.started_at = now - timedelta(hours=24) + timedelta(seconds=1)
    db.commit()
    assert service.not_ready_stalled(db, tid, 1, now=now) is False
    assert service.not_ready_stalled(db, tid, 99, now=now) is False


def test_naive_started_at_is_treated_as_utc():
    naive = datetime(2026, 12, 4, 6, 0)
    assert service._aware(naive).tzinfo is UTC
    aware = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
    assert service._aware(aware) is aware


# --- record_failure: contador y mensaje veraz ------------------------------------


def test_record_failure_under_24h_keeps_the_normal_waiting_message_and_counts(db):
    save(db)
    rid = service.start_receipt(db, revision=1, origin="scheduled")
    service.record_failure(db, revision=1, receipt_id=rid, error_code="not_ready")
    row = service.connection(db)
    assert "aún prepara la PyG" in row.message
    assert db.get(IBKRSyncReceipt, rid).counts["not_ready_streak"] == 1
    assert db.get(IBKRSyncReceipt, rid).counts["origin"] == "scheduled"


def test_record_failure_after_24h_tells_the_truth_with_last_valid_statement(db):
    save(db)
    row = service.connection(db)
    row.statement_date = date(2026, 11, 27)
    db.commit()
    _receipt(db, hours_ago=50)
    _receipt(db, hours_ago=26)
    rid = service.start_receipt(db, revision=1, origin="scheduled")
    service.record_failure(db, revision=1, receipt_id=rid, error_code="not_ready")
    message = service.connection(db).message
    assert "3 intentos seguidos" in message
    assert "27/11/2026" in message
    assert "una vez al día" in message
    assert "aún prepara" not in message
    assert len(message) <= 500
    assert db.get(IBKRSyncReceipt, rid).counts["not_ready_streak"] == 3


def test_stalled_message_without_any_valid_statement():
    first = datetime(2026, 12, 4, 6, 50, tzinfo=UTC)
    text = service.stalled_message(4, first, None)
    assert "04/12/2026" in text and "todavía no hay ningún extracto válido" in text


def test_record_failure_other_error_does_not_use_stall_message(db):
    save(db)
    _receipt(db, hours_ago=50)
    rid = service.start_receipt(db, revision=1)
    service.record_failure(db, revision=1, receipt_id=rid, error_code="timeout")
    assert "No se pudo sincronizar" in service.connection(db).message
    assert "not_ready_streak" not in (db.get(IBKRSyncReceipt, rid).counts or {})


# --- import_report: periodo y mensaje del XML rechazado ------------------------------


def test_import_report_stamps_period_and_ibkr_message_on_not_ready(db):
    save(db)
    rid = service.start_receipt(db, revision=1, origin="scheduled")
    with pytest.raises(service.SyncError) as exc:
        service.import_report(db, NOT_READY_XML, "U1234567", 1, receipt_id=rid)
    assert exc.value.kind == "not_ready"
    service.record_failure(db, revision=1, receipt_id=rid, error_code="not_ready")
    receipt = db.get(IBKRSyncReceipt, rid)
    assert (receipt.period_start, receipt.period_end) == (date(2026, 12, 3), date(2026, 12, 4))
    assert receipt.counts["ibkr_message"].startswith("Realized P/L is not ready")
    assert receipt.result == "error" and receipt.error_code == "not_ready"
    assert db.query(IBKRConnection).one().statement_date == date.today()  # nada se importo


def test_import_report_other_errors_do_not_stamp_period(db):
    save(db)
    rid = service.start_receipt(db, revision=1)
    with pytest.raises(service.SyncError) as exc:
        service.import_report(db, "<not-xml", "U1234567", 1, receipt_id=rid)
    assert exc.value.kind != "not_ready"
    receipt = db.get(IBKRSyncReceipt, rid)
    assert receipt.period_start is None and receipt.period_end is None


def test_stamp_period_ignores_missing_dead_or_unreadable(db):
    save(db)
    service._stamp_period(db, None, NOT_READY_XML)
    service._stamp_period(db, 424242, NOT_READY_XML)
    done = _receipt(db, hours_ago=1)
    service._stamp_period(db, done, NOT_READY_XML)
    assert db.get(IBKRSyncReceipt, done).period_start is None
    rid = service.start_receipt(db, revision=1)
    service._stamp_period(db, rid, "<no-xml")
    assert db.get(IBKRSyncReceipt, rid).period_start is None


# --- actor: sin reintento horario si esta atascado ----------------------------------


def _drive(monkeypatch, *, stalled):
    db = MagicMock()

    @contextmanager
    def fake_session(tenant_id, user_id):
        yield db

    @contextmanager
    def free_lease(db):
        yield

    async def failing_download(token, query_id, from_date=None, to_date=None):
        raise service.SyncError("not_ready", "PyG pendiente")

    monkeypatch.setattr(worker, "_session", fake_session)
    monkeypatch.setattr(service, "sync_lease", free_lease)
    monkeypatch.setattr(service, "credentials", lambda db, settings: ("t", "q", "U1", 1))
    monkeypatch.setattr(service, "connection", lambda db: None)
    monkeypatch.setattr(service, "start_receipt", lambda db, **kw: 1)
    monkeypatch.setattr(service, "download", failing_download)
    monkeypatch.setattr(service, "record_failure", MagicMock())
    seen = []
    monkeypatch.setattr(service, "not_ready_stalled", lambda db, tid, rev: seen.append((tid, rev)) or stalled)
    return seen


def test_actor_retries_hourly_while_not_stalled(monkeypatch):
    seen = _drive(monkeypatch, stalled=False)
    with pytest.raises(dramatiq.Retry):
        worker.sync_one_tenant_ibkr.fn(2, "user")
    assert seen == [(2, 1)]


def test_actor_does_not_retry_when_stalled(monkeypatch):
    seen = _drive(monkeypatch, stalled=True)
    result = worker.sync_one_tenant_ibkr.fn(2, "user")
    assert result["reason"] == "pnl_not_ready"
    assert seen == [(2, 1)]


# --- recuperacion diferida: no se relanza si esta atascado -----------------------------


@pytest.mark.parametrize("hours_before, expected", [(1, 1), (30, 0)])
def test_deferred_recovery_skips_stalled_tenants(monkeypatch, hours_before, expected):
    init_db()
    import app.core.database as database
    from app.models import Tenant

    with SessionLocal() as session:
        owner = Tenant(external_id=f"stall-{hours_before}-{datetime.now(UTC).timestamp()}", name="s")
        session.add(owner)
        session.flush()
        session.add(
            IBKRConnection(
                tenant_id=owner.id,
                query_id="1",
                account_id="SYN",
                token_ciphertext="enc",
                enabled=True,
                revision=1,
                status="error",
            )
        )
        session.add(
            IBKRSyncReceipt(
                tenant_id=owner.id,
                revision=1,
                result="error",
                error_code="not_ready",
                started_at=datetime.now(UTC) - timedelta(hours=hours_before),
            )
        )
        if hours_before > 24:
            session.add(
                IBKRSyncReceipt(
                    tenant_id=owner.id,
                    revision=1,
                    result="error",
                    error_code="not_ready",
                    started_at=datetime.now(UTC) - timedelta(hours=2),
                )
            )
        session.commit()
        ctx = [(owner.id, "u")]
    monkeypatch.setattr(worker, "tenant_contexts", lambda: ctx)
    monkeypatch.setattr(worker, "get_settings", lambda: SimpleNamespace(ibkr_dedicated_sync_enabled=False))
    sent = []
    monkeypatch.setattr(worker.sync_one_tenant_ibkr, "send", lambda *a: sent.append(a))
    assert database.SessionLocal is SessionLocal
    out = worker.retry_deferred_tenant_ibkr_connections.fn()
    assert out == {"scheduled": expected}
    assert len(sent) == expected

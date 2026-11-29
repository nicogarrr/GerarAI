"""ibkr_connection_service: validacion, lease PostgreSQL simulado y ramas de fallo."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models import IBKRConnection, IBKRSyncReceipt
from app.services import ibkr_connection_service as service
from tests.test_ibkr_tenant_connection import report, save, settings, tenant


@pytest.fixture()
def db():
    init_db()
    with SessionLocal() as session:
        tenant(session)
        yield session


# --- validate_input -------------------------------------------------------

def test_validate_input_normalizes_and_rejects_each_field():
    assert service.validate_input(" 1234567890 ", " 77 ", " u123456 ") == ("1234567890", "77", "U123456")
    with pytest.raises(service.ConnectionError, match="token"):
        service.validate_input("12ab", "1", "U123456")
    with pytest.raises(service.ConnectionError, match="Query ID"):
        service.validate_input("1234567890", "abc", "U123456")
    with pytest.raises(service.ConnectionError, match="cuenta"):
        service.validate_input("1234567890", "1", "1")


# --- check_report ---------------------------------------------------------

def test_check_report_rejects_oversized_and_incomplete_extracts():
    with pytest.raises(service.SyncError) as big:
        service.check_report("x" * 20_000_001, "U123456")
    assert big.value.kind == "report"
    with pytest.raises(service.SyncError) as broken:
        service.check_report("<not-xml", "U123456")
    assert broken.value.kind in {"report", "not_ready"}


def test_check_report_requires_a_report_date_on_each_section():
    xml = report()
    start = xml.index(' reportDate="')
    end = xml.index('"', start + len(' reportDate="')) + 1
    with pytest.raises(service.SyncError) as exc:
        service.check_report(xml[:start] + xml[end:], "U123456")
    assert exc.value.kind == "report"


def test_check_report_maps_pnl_not_ready_to_not_ready(monkeypatch):
    monkeypatch.setattr(service, "validate_flex_xml", lambda _xml: [service._PNL_NOT_READY_MESSAGE])
    with pytest.raises(service.SyncError) as exc:
        service.check_report(report(), "U123456")
    assert exc.value.kind == "not_ready"


# --- sync_lease -----------------------------------------------------------

def test_sqlite_lease_is_exclusive_per_tenant(db):
    with service.sync_lease(db):
        with pytest.raises(service.SyncBusy):
            with service.sync_lease(db):
                pass
    with service.sync_lease(db):
        pass


def test_unsupported_dialect_is_refused():
    fake = SimpleNamespace(info={"tenant_id": 7},
                           get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="mysql")))
    with pytest.raises(service.ConnectionError, match="PostgreSQL"):
        with service.sync_lease(fake):
            pass


class _Lease:
    def __init__(self, acquired=True, fail_unlock=False):
        self.acquired, self.fail_unlock = acquired, fail_unlock
        self.statements, self.commits, self.invalidated = [], 0, False

    def scalar(self, statement, params=None):
        self.statements.append(str(statement))
        return self.acquired

    def execute(self, statement, params=None):
        self.statements.append(str(statement))
        if self.fail_unlock:
            raise RuntimeError("connection lost")

    def commit(self):
        self.commits += 1

    def invalidate(self):
        self.invalidated = True


def _pg_db(lease):
    @contextmanager
    def connect():
        yield lease

    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"), connect=connect)
    return SimpleNamespace(info={"tenant_id": 7}, get_bind=lambda: engine)


def test_postgres_lease_acquires_and_releases_advisory_lock():
    lease = _Lease()
    with service.sync_lease(_pg_db(lease)):
        pass
    assert any("pg_try_advisory_lock" in s for s in lease.statements)
    assert any("pg_advisory_unlock" in s for s in lease.statements)
    assert lease.commits == 2 and not lease.invalidated


def test_postgres_lease_busy_when_lock_is_taken():
    lease = _Lease(acquired=False)
    with pytest.raises(service.SyncBusy):
        with service.sync_lease(_pg_db(lease)):
            pass
    assert not any("unlock" in s for s in lease.statements)


def test_postgres_lease_invalidates_connection_when_unlock_fails():
    lease = _Lease(fail_unlock=True)
    with pytest.raises(RuntimeError):
        with service.sync_lease(_pg_db(lease)):
            pass
    assert lease.invalidated


# --- save / disconnect ----------------------------------------------------

def test_save_rejects_legacy_source_account_mismatch(db):
    tenant_id = db.info["tenant_id"]
    legacy = Settings(_env_file=None, app_env="test",
                      llm_settings_encryption_key="test-ibkr-key-at-least-thirty-two-bytes",
                      ibkr_flex_tenant_id=tenant_id, ibkr_flex_account_id="U999999")
    with pytest.raises(service.ConnectionError, match="fuente IBKR existente"):
        service.save_connection(db, legacy, token="1234567890123456", query_id="1",
                                account_id="U123456", complete_query=False, statement_date=date.today())


def test_save_rejects_other_account_and_older_statement(db):
    save(db)
    with pytest.raises(service.ConnectionError, match="otra cuenta"):
        save(db, account="U654321")
    with pytest.raises(service.SyncError, match="anterior"):
        service.save_connection(db, settings(), token="1234567890123456", query_id="12345",
                                account_id="U123456", complete_query=False,
                                statement_date=date.today() - timedelta(days=3))


def test_disconnect_without_connection_is_a_noop_view(db):
    result = service.disconnect(db)
    assert result["connected"] is False and result["status"] == "not_connected"


def test_credentials_require_enabled_connection_and_decryptable_token(db):
    with pytest.raises(service.SyncError, match="Conecta IBKR"):
        service.credentials(db, settings())
    save(db)
    token, query_id, account, revision = service.credentials(db, settings())
    assert (query_id, account, revision) == ("12345", "U123456", 1) and token.isdigit()
    other = Settings(_env_file=None, app_env="test",
                     llm_settings_encryption_key="another-key-at-least-thirty-two-bytes!!")
    with pytest.raises(service.SyncError, match="descifrar"):
        service.credentials(db, other)


# --- import_report / record_failure --------------------------------------

def test_import_report_rejects_changed_connection_stale_date_and_dead_receipt(db):
    with pytest.raises(service.SyncError) as gone:
        service.import_report(db, report(), "U123456", 1)
    assert gone.value.kind == "connection_changed"
    save(db)
    with pytest.raises(service.SyncError) as wrong_revision:
        service.import_report(db, report(), "U123456", 99)
    assert wrong_revision.value.kind == "connection_changed"
    row = service.connection(db)
    row.statement_date = date.today() + timedelta(days=30)
    db.commit()
    with pytest.raises(service.SyncError, match="anterior"):
        service.import_report(db, report(), "U123456", 1)
    row = service.connection(db)
    row.statement_date = date.today()
    db.commit()
    with pytest.raises(service.SyncError, match="ya no es válido"):
        service.import_report(db, report(), "U123456", 1, receipt_id=987654)


def test_record_failure_without_revision_only_rolls_back(db):
    save(db)
    service.record_failure(db, revision=None)
    assert service.connection(db).status == "connected"


def test_record_failure_marks_receipt_and_connection_for_current_revision(db):
    save(db)
    receipt_id = service.start_receipt(db, revision=1, origin="manual")
    service.record_failure(db, revision=1, receipt_id=receipt_id, error_code="not_ready")
    receipt = db.get(IBKRSyncReceipt, receipt_id)
    assert receipt.result == "error" and receipt.error_code == "not_ready"
    row = service.connection(db)
    assert row.status == "error" and "PyG" in row.message


def test_record_failure_unknown_code_and_stale_revision_are_contained(db):
    save(db)
    receipt_id = service.start_receipt(db, revision=1, origin="scheduled")
    service.record_failure(db, revision=1, receipt_id=receipt_id, error_code="weird")
    assert db.get(IBKRSyncReceipt, receipt_id).error_code == "sync_failed"
    assert "No se pudo sincronizar" in service.connection(db).message
    # revision antigua: ni receipt ajeno ni conexion renovada cambian
    other = service.start_receipt(db, revision=1)
    service.record_failure(db, revision=5, receipt_id=other)
    assert db.get(IBKRSyncReceipt, other).result == "running"
    service.record_failure(db, revision=1, receipt_id=424242)
    row = db.query(IBKRConnection).one()
    row.revision = 9
    db.commit()
    service.record_failure(db, revision=1)
    assert service.connection(db).revision == 9

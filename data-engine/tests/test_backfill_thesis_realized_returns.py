"""Backfill de thesis_realized_returns: diagnostico por motivo, idempotencia y barreras de produccion."""

from __future__ import annotations

import importlib.util
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice, ThesisVersion
from app.models.entities import Base
from app.models.thesis_realized_return import ThesisRealizedReturn
from app.services.thesis_track_record_service import (
    ineligibility_reason,
    missing_rows_report,
    refresh_track_record,
)

_spec = importlib.util.spec_from_file_location(
    "backfill_trr", Path(__file__).resolve().parent.parent / "scripts" / "backfill_thesis_realized_returns.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

TODAY = date(2026, 12, 6)
ISSUE = date(2026, 1, 5)


def _db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return Session(engine)


def _company(db, ticker):
    c = Company(ticker=ticker, name=ticker, exchange="TEST", currency="USD", sector="x", industry="x",
                company_type="standard", valuation_model="standard_dcf")
    db.add(c)
    db.flush()
    return c


def _v(db, c, *, status="published", base="120", n=1, basis=None, expected=None):
    v = ThesisVersion(
        company_id=c.id, version=n, status=status, thesis_markdown="t", executive_summary="s",
        base_value=Decimal(base) if base is not None else None,
        expected_value=Decimal(expected) if expected is not None else None,
        current_price=Decimal("100"), valuation_basis=basis,
        created_at=datetime(ISSUE.year, ISSUE.month, ISSUE.day, 15, tzinfo=UTC),
    )
    db.add(v)
    db.flush()
    return v


def _prices(db, c):
    for i in range(400):
        d = ISSUE + timedelta(days=i)
        if d.weekday() < 5:
            db.add(MarketPrice(company_id=c.id, date=d, close=Decimal("100") + Decimal(i) / 20, source="t"))
    db.flush()


def _seed(db):
    ok = _company(db, "OKK")
    _prices(db, ok)
    nop = _company(db, "NOP")  # sin precios
    _v(db, ok)                                           # elegible
    _v(db, ok, n=2, base=None, expected=None)            # sin valor razonable
    _v(db, ok, n=3, status="insufficient_data")          # status excluido (no es 'published': no cuenta)
    _v(db, nop, n=1)                                     # elegible sin precios
    _v(db, ok, n=4, status="draft", basis={"valuation_publishable": False})  # borrador (no 'published')
    _v(db, ok, n=5, expected="130", base=None)           # elegible por expected_value
    db.commit()
    return ok, nop


@pytest.mark.parametrize("status,base,expected,basis,want", [
    ("published", "120", None, None, None),
    ("published", None, "130", None, None),
    ("published", None, None, None, "sin_valor_razonable"),
    ("insufficient_data", "120", None, None, "status_excluido"),
    ("draft_failed_audit", "120", None, None, "status_excluido"),
    ("draft", "120", None, {"valuation_publishable": False}, "borrador_no_publicable"),
    ("draft", "120", None, {"valuation_publishable": True}, None),
    ("draft", "120", None, {}, None),
    ("published", "120", None, {"valuation_publishable": False}, None),
])
def test_ineligibility_reason(status, base, expected, basis, want):
    v = SimpleNamespace(status=status, base_value=base, expected_value=expected, valuation_basis=basis)
    assert ineligibility_reason(v) == want


def test_report_classifies_missing_published_versions_by_reason():
    db = _db()
    _seed(db)
    rep = missing_rows_report(db)
    assert rep["versiones"] == 4 and rep["sin_fila"] == 4 and rep["con_fila"] == 0
    assert rep["por_motivo"] == {"elegible_pendiente": 2, "empresa_sin_precios": 1, "sin_valor_razonable": 1}
    assert len(rep["ids_elegibles_sin_fila"]) == 3
    assert missing_rows_report(db, status="draft")["por_motivo"] == {"borrador_no_publicable": 1}


def test_report_counts_rows_and_apply_is_idempotent_and_never_invents_fair_value():
    db = _db()
    _seed(db)
    first = script.run(db, apply=True, copia_confirmada=True, is_production=False)
    assert first["applied"] is True and first["refresh"]["created"] == 3 and first["refresh"]["errors_count"] == 0
    assert first["despues"]["con_fila"] == 3 and first["despues"]["sin_fila"] == 1
    assert first["despues"]["por_motivo"] == {"sin_valor_razonable": 1}
    rows_before = {r.thesis_version_id: (r.revision, r.price_fingerprint) for r in db.scalars(select(ThesisRealizedReturn))}
    second = script.run(db, apply=True, copia_confirmada=True, is_production=False)
    closed = db.scalar(select(func.count()).select_from(ThesisRealizedReturn).where(
        ThesisRealizedReturn.judgement_status.in_(["complete", "excluded"])))
    assert second["refresh"]["created"] == 0 and second["refresh"]["updated"] == 0
    assert second["refresh"]["unchanged"] + closed == 3  # las cerradas ni se recalculan
    rows_after = {r.thesis_version_id: (r.revision, r.price_fingerprint) for r in db.scalars(select(ThesisRealizedReturn))}
    assert rows_before == rows_after
    assert db.scalar(select(func.count()).select_from(ThesisRealizedReturn)) == 3
    sin_vr = db.scalar(select(ThesisVersion.id).where(ThesisVersion.base_value.is_(None), ThesisVersion.expected_value.is_(None)))
    assert sin_vr not in rows_after


def test_dry_run_writes_nothing():
    db = _db()
    _seed(db)
    out = script.run(db, apply=False, copia_confirmada=False, is_production=False)
    assert out["applied"] is False and "refresh" not in out and "despues" not in out
    assert db.scalar(select(func.count()).select_from(ThesisRealizedReturn)) == 0


def test_apply_refused_in_production_and_without_copy_flag():
    db = _db()
    _seed(db)
    with pytest.raises(SystemExit, match="is_production"):
        script.run(db, apply=True, copia_confirmada=True, is_production=True)
    with pytest.raises(SystemExit, match="copia-confirmada"):
        script.run(db, apply=True, copia_confirmada=False, is_production=False)
    assert db.scalar(select(func.count()).select_from(ThesisRealizedReturn)) == 0


def test_main_refuses_apply_when_settings_say_production(monkeypatch):
    monkeypatch.setattr(script, "get_settings", lambda: SimpleNamespace(is_production=True))
    called = []
    monkeypatch.setattr(script, "SessionLocal", lambda: called.append(1))
    with pytest.raises(SystemExit, match="is_production"):
        script.main(["--tenant-id", "2", "--apply", "--copia-confirmada"])
    assert called == []


def test_refresh_service_unchanged_behaviour_on_closed_rows():
    db = _db()
    ok, _ = _seed(db)
    refresh_track_record(db, today=TODAY)
    res = refresh_track_record(db, today=TODAY)
    assert res["created"] == 0 and res["errors_count"] == 0


def test_simulate_scores_in_a_rolled_back_savepoint_and_persists_nothing():
    db = _db()
    _seed(db)
    out = script.run(db, apply=False, copia_confirmada=True, is_production=False, simular=True)
    assert out["applied"] is False and "refresh" not in out
    sim = out["simulacion"]
    assert sim["empresas"] == 2 and sim["versiones"] == 3 and sim["se_crearian"] == 3
    assert sim["empresas_con_error"] == 0 and sim["errores"] == []
    assert db.scalar(select(func.count()).select_from(ThesisRealizedReturn)) == 0
    db.commit()
    assert db.scalar(select(func.count()).select_from(ThesisRealizedReturn)) == 0


def test_simulate_reports_company_errors_like_the_job_does(monkeypatch):
    from app.services import thesis_track_record_service as svc

    db = _db()
    ok, nop = _seed(db)
    real = svc.score_version

    def boom(**kw):
        if kw["stored_price"] == 100.0 and not kw["prices"]:
            raise ValueError("precio raro")
        return real(**kw)

    monkeypatch.setattr(svc, "score_version", boom)
    sim = script.run(db, apply=False, copia_confirmada=True, is_production=False, simular=True)["simulacion"]
    assert sim["empresas_con_error"] == 1 and sim["errores"][0]["ticker"] == "NOP"
    assert sim["errores"][0]["error"].startswith("ValueError: precio raro") and sim["errores"][0]["versions"] == 1
    assert sim["se_crearian"] == 2
    assert db.scalar(select(func.count()).select_from(ThesisRealizedReturn)) == 0


def test_simulate_refused_in_production_without_copy_flag_and_in_main(monkeypatch):
    db = _db()
    _seed(db)
    with pytest.raises(SystemExit, match="is_production"):
        script.run(db, apply=False, copia_confirmada=True, is_production=True, simular=True)
    with pytest.raises(SystemExit, match="copia-confirmada"):
        script.run(db, apply=False, copia_confirmada=False, is_production=False, simular=True)
    monkeypatch.setattr(script, "get_settings", lambda: SimpleNamespace(is_production=True))
    monkeypatch.setattr(script, "SessionLocal", lambda: pytest.fail("no debe abrir sesion"))
    with pytest.raises(SystemExit, match="is_production"):
        script.main(["--tenant-id", "2", "--simular", "--copia-confirmada"])


def test_plain_dry_run_never_simulates():
    db = _db()
    _seed(db)
    assert "simulacion" not in script.run(db, apply=False, copia_confirmada=False, is_production=False)


def test_simulate_skips_versions_that_already_have_a_row():
    db = _db()
    _seed(db)
    refresh_track_record(db, today=TODAY)
    sim = script.run(db, apply=False, copia_confirmada=True, is_production=False, simular=True)["simulacion"]
    assert sim == {"empresas": 0, "versiones": 0, "se_crearian": 0, "empresas_con_error": 0, "errores": []}


# ---- deuda de tests del audit de #6925: mensajes de error del backfill ----

_SECRET = "hunter2-SECRETO-9f3a"


def _many_failing_companies(db, n=25):
    for i in range(n):
        c = _company(db, f"E{i:02d}")
        _v(db, c)
    db.commit()


def _boom_with_secret(monkeypatch):
    from app.services import thesis_track_record_service as svc

    def boom(*_a, **_k):
        raise RuntimeError(f"fallo password={_SECRET} " + "x" * 600)

    monkeypatch.setattr(svc, "_score_company", boom)


def _assert_error_message_redacted_and_truncated(message):
    assert _SECRET not in message
    assert "REDACTED" in message
    # Prefijo del tipo + exactamente 200 chars del texto ya redactado.
    assert len(message) == len("RuntimeError: ") + 200


def test_simulate_error_messages_are_redacted_truncated_and_capped_at_20(monkeypatch):
    from app.services.thesis_track_record_service import simulate_missing_scoring

    db = _db()
    _many_failing_companies(db)
    _boom_with_secret(monkeypatch)
    sim = simulate_missing_scoring(db, today=TODAY)
    assert sim["empresas_con_error"] == 25
    assert len(sim["errores"]) == 20
    for e in sim["errores"]:
        _assert_error_message_redacted_and_truncated(e["error"])


def test_refresh_error_messages_are_redacted_truncated_and_capped_at_20(monkeypatch):
    db = _db()
    _many_failing_companies(db)
    _boom_with_secret(monkeypatch)
    res = refresh_track_record(db, today=TODAY)
    assert res["status"] == "partial" and res["errors_count"] == 25
    assert len(res["errors"]) == 20
    for e in res["errors"]:
        _assert_error_message_redacted_and_truncated(e["error"])

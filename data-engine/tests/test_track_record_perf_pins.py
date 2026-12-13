"""Rendimiento de «Nuestro acierto»: la lectura no hidrata el texto de las tesis.

En produccion (2026-12-13) GET /api/thesis-track-record tardo 6,7 s: cada
select(ThesisVersion) traia thesis_markdown/executive_summary de todas las
versiones del tenant para quedarse con la primera fecha de madurez. Estos
pins fijan que el SQL de lectura no pide esas columnas y que la semantica
de primera madurez (valor razonable > 0) no cambia.
"""

from __future__ import annotations

from sqlalchemy import event

from app.services.thesis_track_record_service import missing_rows_report, tenant_track_record
from tests.test_backfill_thesis_realized_returns import _company, _db, _prices, _v


def _capture_sql(db, fn):
    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", _record)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    return result, statements


def test_tenant_track_record_never_selects_thesis_text():
    db = _db()
    company = _company(db, "OKK")
    _prices(db, company)
    _v(db, company, n=1)
    db.commit()
    db.expunge_all()

    payload, statements = _capture_sql(db, lambda: tenant_track_record(db))

    assert payload["status"] == "pending"
    assert payload["first_maturity_date"] is not None
    version_selects = [s for s in statements if "thesis_versions" in s]
    assert version_selects, "la lectura debe consultar las versiones"
    for statement in version_selects:
        assert "thesis_markdown" not in statement
        assert "executive_summary" not in statement


def test_missing_rows_report_never_selects_thesis_text():
    db = _db()
    company = _company(db, "OKK")
    _prices(db, company)
    _v(db, company, n=1)
    db.commit()
    db.expunge_all()

    report, statements = _capture_sql(db, lambda: missing_rows_report(db))

    assert report["versiones"] == 1
    for statement in statements:
        if "thesis_versions" in statement:
            assert "thesis_markdown" not in statement
            assert "executive_summary" not in statement


def test_first_maturity_skips_versions_without_positive_fair_value():
    db = _db()
    company = _company(db, "OKK")
    _prices(db, company)
    _v(db, company, n=1, base="0", expected=None)   # sin valor razonable: no cuenta
    _v(db, company, n=2, base=None, expected="90")  # expected_value si cuenta
    db.commit()
    db.expunge_all()

    payload = tenant_track_record(db)

    assert payload["status"] == "pending"
    assert payload["first_maturity_date"] is not None

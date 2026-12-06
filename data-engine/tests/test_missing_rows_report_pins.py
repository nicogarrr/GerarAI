"""missing_rows_report: capa explicita de tenant (sin el listener) y truncamiento de ids a 50."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.database import _scope_tenant_queries
from app.models import ThesisVersion
from app.models.thesis_realized_return import ThesisRealizedReturn
from app.services.thesis_track_record_service import missing_rows_report
from tests.test_backfill_thesis_realized_returns import ISSUE, _company, _db, _prices, _v

CREATED = datetime(ISSUE.year, ISSUE.month, ISSUE.day, 15, tzinfo=UTC)


@contextmanager
def _without_listener():
    """El listener global ya acota por tenant; se quita para medir SOLO los predicados explicitos."""
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


def _version(db, company, *, tenant, n):
    v = ThesisVersion(
        company_id=company.id, version=n, status="published", thesis_markdown="t", executive_summary="s",
        base_value=Decimal("120"), current_price=Decimal("100"), created_at=CREATED, tenant_id=tenant,
    )
    db.add(v)
    db.flush()
    return v


def _row(db, v, *, tenant):
    db.add(ThesisRealizedReturn(
        company_id=v.company_id, ticker="OKK", thesis_version_id=v.id, thesis_version=v.version,
        thesis_published_at=CREATED, tenant_id=tenant,
    ))
    db.flush()


def test_explicit_tenant_predicates_isolate_versions_and_rows_without_the_listener():
    db = _db()
    company = _company(db, "OKK")
    _prices(db, company)
    mine = _version(db, company, tenant=1, n=1)         # tenant 1: elegible, sin fila
    theirs = _version(db, company, tenant=2, n=2)       # tenant 2: con fila
    _row(db, theirs, tenant=2)
    _row(db, mine, tenant=2)                            # fila de OTRO tenant sobre mi version: no debe contar
    db.commit()
    db.info["tenant_id"] = 1

    with _without_listener():
        rep = missing_rows_report(db)

    assert rep["versiones"] == 1  # sin el filtro de ThesisVersion veria tambien la del tenant 2
    assert rep["sin_fila"] == 1 and rep["con_fila"] == 0  # sin el de ThesisRealizedReturn la fila ajena la taparia
    assert rep["ids_elegibles_sin_fila"] == [mine.id]
    assert rep["por_motivo"] == {"elegible_pendiente": 1}


def test_pending_ids_are_truncated_to_the_first_50_by_id_but_counts_stay_complete():
    db = _db()
    company = _company(db, "OKK")
    _prices(db, company)
    ids = [_v(db, company, n=n).id for n in range(1, 56)]
    db.commit()

    rep = missing_rows_report(db)

    assert rep["sin_fila"] == 55 and rep["por_motivo"] == {"elegible_pendiente": 55}
    assert len(rep["ids_elegibles_sin_fila"]) == 50
    assert rep["ids_elegibles_sin_fila"] == sorted(ids)[:50]


def test_pending_ids_below_the_cap_are_not_padded_or_cut():
    db = _db()
    company = _company(db, "OKK")
    _prices(db, company)
    ids = [_v(db, company, n=n).id for n in range(1, 50)]  # 49
    db.commit()
    assert missing_rows_report(db)["ids_elegibles_sin_fila"] == sorted(ids)

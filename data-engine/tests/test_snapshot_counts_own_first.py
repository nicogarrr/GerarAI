"""resolved_snapshot_counts en dos pasos == la agregacion unica anterior (test diferencial)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import and_, case, create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import CalculatedMetric, Company, FinancialFact, Tenant
from app.services import shared_public_fundamentals as spf
from app.services.shared_public_fundamentals import (
    _donor_rank_key,
    public_financial_fact_filter,
    resolved_snapshot_counts,
)

BASE = datetime(2026, 12, 1, tzinfo=UTC)


def _reference_counts(
    db: Session,
    entity: Any,
    company_ids: list[int],
    *,
    public_where: tuple[Any, ...] = (),
    ok_column: Any | None = None,
) -> dict[int, int]:
    """Conteo por empresa en UNA query: propio si >0; si es 0, del donante publico."""
    if not company_ids:
        return {}
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        rows = db.execute(
            select(entity.company_id, func.count())
            .where(entity.company_id.in_(company_ids))
            .group_by(entity.company_id)
        ).all()
        return {int(cid): int(n) for cid, n in rows}

    own_count = func.sum(case((entity.tenant_id == tenant_id, 1), else_=0))
    pub_cond = (
        and_(entity.tenant_id != tenant_id, *public_where)
        if public_where
        else (entity.tenant_id != tenant_id)
    )
    public_count = func.sum(case((pub_cond, 1), else_=0))
    ok_expr = (
        func.sum(case((and_(pub_cond, ok_column == "ok"), 1), else_=0))
        if ok_column is not None
        else public_count
    )
    latest = func.max(entity.updated_at)

    rows = db.execute(
        select(entity.company_id, entity.tenant_id, own_count, public_count, ok_expr, latest)
        .where(entity.company_id.in_(company_ids))
        .group_by(entity.company_id, entity.tenant_id)
        .execution_options(include_all_tenants=True)
    ).all()

    own_by_company: dict[int, int] = {}
    donor_best: dict[int, tuple[tuple[int, int, float, tuple[int, Any]], int]] = {}
    for cid, tid, own_n, pub_n, ok_n, upd in rows:
        cid_int = int(cid)
        if tid == tenant_id:
            own_val = int(own_n or 0)
            if own_val > 0:
                own_by_company[cid_int] = own_val
            continue
        if tid is None:
            continue
        pub_val = int(pub_n or 0)
        if pub_val <= 0:
            continue
        rank = _donor_rank_key(int(ok_n or 0), pub_val, upd, tid)
        if cid_int not in donor_best or rank < donor_best[cid_int][0]:
            donor_best[cid_int] = (rank, pub_val)

    return {
        int(cid): (
            own_by_company[int(cid)]
            if int(cid) in own_by_company
            else donor_best[int(cid)][1]
            if int(cid) in donor_best
            else 0
        )
        for cid in company_ids
    }




@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(engine)()
    for tid in (1, 2, 3):
        s.add(Tenant(id=tid, external_id=f"t{tid}"))
    for cid in range(1, 8):
        s.add(Company(id=cid, ticker=f"T{cid}", name=f"C{cid}", exchange="NYSE", currency="USD", sector="x",
                      industry="x", company_type="large_cap", valuation_model="dcf"))
    s.commit()
    return s


def _metric(db, tenant, cid, n, status="ok", day=0, start=0):
    for k in range(start, start + n):
        db.add(CalculatedMetric(
            tenant_id=tenant, company_id=cid, metric=f"m{k}", value=1.0, period=f"2026-01-{k + 1:02d}",
            formula="t", definition_version="v1", status=status, unit="x", fiscal_year=2026,
            updated_at=BASE + timedelta(days=day)))


def _fact(db, tenant, cid, n, source_type="sec"):
    for k in range(n):
        db.add(FinancialFact(
            tenant_id=tenant, company_id=cid, metric=f"f{k}", value=1.0, unit="USD", period=f"FY{2020 + k}",
            fiscal_year=2020 + k, source_type=source_type, updated_at=BASE))


def _seed(db):
    # c1: propias (t1) + otros; c2: sin propias, donantes t2 y t3 (t3 gana por mas "ok");
    # c3: solo un donante con filas no ok; c4: nada; c5: propias solo; c6: empate de donantes; c7: tenant sin id solo en facts.
    _metric(db, 1, 1, 3); _metric(db, 2, 1, 9); _metric(db, 3, 1, 4)
    _metric(db, 2, 2, 2); _metric(db, 3, 2, 5, day=1)
    _metric(db, 2, 3, 4, status="error")
    _metric(db, 1, 5, 2)
    _metric(db, 2, 6, 3, day=2); _metric(db, 3, 6, 3, day=2)
    _metric(db, 2, 7, 5, status="error"); _metric(db, 2, 7, 1, status="ok", start=5); _metric(db, 3, 7, 3)
    _fact(db, 1, 1, 2); _fact(db, 2, 1, 6)
    _fact(db, 2, 2, 3); _fact(db, 3, 2, 3, source_type="manual")
    _fact(db, 3, 3, 2, source_type="own_thesis")
    _fact(db, 1, 5, 4)
    _fact(db, 2, 6, 2); _fact(db, 3, 6, 2)
    db.commit()


CASES = [
    (CalculatedMetric, {"ok_column": CalculatedMetric.status}),
    (CalculatedMetric, {}),
    (FinancialFact, {"public_where": (public_financial_fact_filter(),)}),
    (FinancialFact, {}),
]


@pytest.mark.parametrize("entity,kwargs", CASES)
@pytest.mark.parametrize("tenant", [1, 2, 3])
def test_two_step_equals_single_aggregation(db, entity, kwargs, tenant):
    _seed(db)
    db.info["tenant_id"] = tenant
    ids = [1, 2, 3, 4, 5, 6, 7]
    got = resolved_snapshot_counts(db, entity, ids, **kwargs)
    assert got == _reference_counts(db, entity, ids, **kwargs)


def test_no_tenant_and_empty_ids_unchanged(db):
    _seed(db)
    assert resolved_snapshot_counts(db, CalculatedMetric, []) == {}
    db.info.pop("tenant_id", None)
    got = resolved_snapshot_counts(db, CalculatedMetric, [1, 2])
    assert got == _reference_counts(db, CalculatedMetric, [1, 2])


def test_own_rows_win_and_donor_only_for_missing(db):
    _seed(db)
    db.info["tenant_id"] = 1
    got = resolved_snapshot_counts(db, CalculatedMetric, [1, 2, 4, 5], ok_column=CalculatedMetric.status)
    assert got == {1: 3, 2: 5, 4: 0, 5: 2}
    # c7: el donante t2 tiene mas filas (6) pero menos "ok" (1) que t3 (3 ok): gana t3 -> 3
    assert resolved_snapshot_counts(db, CalculatedMetric, [7], ok_column=CalculatedMetric.status) == {7: 3}


def test_donor_query_only_runs_for_companies_without_own_rows(db, monkeypatch):
    _seed(db)
    db.info["tenant_id"] = 1
    stmts = []
    real = db.execute

    def spy(stmt, *a, **k):
        stmts.append(str(stmt.compile(compile_kwargs={"literal_binds": True})))
        return real(stmt, *a, **k)

    monkeypatch.setattr(db, "execute", spy)
    resolved_snapshot_counts(db, CalculatedMetric, [1, 5], ok_column=CalculatedMetric.status)
    assert len(stmts) == 1          # todas con propias: no se agrega a otros tenants
    stmts.clear()
    resolved_snapshot_counts(db, CalculatedMetric, [1, 2], ok_column=CalculatedMetric.status)
    assert len(stmts) == 2
    where = stmts[1].split("WHERE", 1)[1].split("GROUP BY", 1)[0]
    assert "company_id IN (2)" in where and "tenant_id != 1" in where


def test_timestamp_score_variants():
    aware = datetime(2026, 1, 1, tzinfo=UTC)
    assert spf._timestamp_score(aware) == aware.timestamp()
    assert spf._timestamp_score(datetime(2026, 1, 1)) == aware.timestamp()
    assert spf._timestamp_score("2026-01-01T00:00:00+00:00") == aware.timestamp()
    assert spf._timestamp_score("2026-01-01T00:00:00") == aware.timestamp()
    assert spf._timestamp_score("no-fecha") == 0.0
    assert spf._timestamp_score(None) == 0.0


def test_own_rows_helpers_without_tenant_or_ids(db):
    _seed(db)
    assert spf.tenant_has_company_rows(db, CalculatedMetric, 1) is False
    assert spf.companies_with_own_rows(db, CalculatedMetric, [1]) == set()
    db.info["tenant_id"] = 1
    assert spf.companies_with_own_rows(db, CalculatedMetric, []) == set()
    assert spf.companies_with_own_rows(db, CalculatedMetric, [1, 2, 5]) == {1, 5}
    assert spf.tenant_has_company_rows(db, CalculatedMetric, 1) is True
    assert spf.tenant_has_company_rows(db, CalculatedMetric, 2) is False


def _cm(db, cid, metric, trace=None, facts=None):
    row = CalculatedMetric(
        tenant_id=2, company_id=cid, metric=metric, value=1.0, period="2026-01-01", formula="t",
        definition_version="v1", status="ok", unit="x", fiscal_year=2026,
        calculation_trace=trace if trace is not None else {}, source_fact_ids=facts if facts is not None else [])
    db.add(row)
    db.commit()
    return row


def test_filter_private_calculated_metrics(db):
    assert spf._filter_private_calculated_metrics(db, []) == []
    _fact(db, 2, 1, 1, source_type="sec")
    _fact(db, 2, 1, 1, source_type="manual")
    db.commit()
    facts = db.scalars(select(FinancialFact).where(FinancialFact.company_id == 1)).all()
    public_id = next(f.id for f in facts if f.source_type == "sec")
    private_id = next(f.id for f in facts if f.source_type == "manual")
    plain = _cm(db, 1, "a")                                                       # sin hechos: se queda
    traced = _cm(db, 1, "b", trace={"inputs": {"x": {"source_type": " Manual "}, "y": "texto"}})   # input privado: fuera
    mixed = _cm(db, 1, "c", facts=[public_id, private_id])                       # un hecho privado: fuera
    ok = _cm(db, 1, "d", facts=[public_id])                                      # todos publicos: se queda
    assert spf._filter_private_calculated_metrics(db, [plain, traced]) == [plain]   # sin sospechosos
    assert spf._filter_private_calculated_metrics(db, [plain, traced, mixed, ok]) == [plain, ok]


@pytest.mark.parametrize("entity,kwargs", CASES)
@pytest.mark.parametrize("tenant", [1, 2, 3])
@pytest.mark.parametrize("cid", range(1, 8))
def test_single_company_one_pass_equals_reference(db, entity, kwargs, tenant, cid):
    _seed(db)
    db.info["tenant_id"] = tenant
    assert resolved_snapshot_counts(db, entity, [cid], **kwargs) == _reference_counts(db, entity, [cid], **kwargs)


@pytest.mark.parametrize("cid", [2, 4])  # sin propias en tenant 1: antes eran 2 queries
def test_single_company_is_one_query_even_without_own_rows(db, monkeypatch, cid):
    _seed(db)
    db.info["tenant_id"] = 1
    stmts = []
    real = db.execute

    def spy(stmt, *a, **k):
        stmts.append(stmt)
        return real(stmt, *a, **k)

    monkeypatch.setattr(db, "execute", spy)
    resolved_snapshot_counts(db, CalculatedMetric, [cid], ok_column=CalculatedMetric.status)
    resolved_snapshot_counts(db, FinancialFact, [cid], public_where=(public_financial_fact_filter(),))
    assert len(stmts) == 2  # una por entidad
    assert spf._ONE_PASS_MAX_COMPANIES == 1  # 2+ empresas siguen en dos pasos (test anterior)

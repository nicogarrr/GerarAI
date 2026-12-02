"""Frontera de tenant de ProPicks (#6227/#6228): solo tests.

El embudo es publico: un tenant sin seleccion util sirve la del otro en solo
lectura (shared=True). Una seleccion propia util, o un run de otro tenant que
no es util, nunca se sustituye ni se filtra. Dos sesiones sobre la misma BBDD,
una por tenant, con el listener global de scope por tenant activo.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import propicks as route
from app.models import Company, ProPickCandidate, ProPickRun, Tenant
from app.models.entities import Base

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        a, b = Tenant(external_id="pa", name="A"), Tenant(external_id="pb", name="B")
        setup.add_all([a, b])
        for ticker in ("PAAA", "PBBB"):
            setup.add(Company(
                ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD", sector="T",
                industry="T", company_type="stock", valuation_model="dcf",
                special_sources=[], special_risks=[], factor_tags=[],
            ))
        setup.commit()
        ids = (a.id, b.id)
        companies = {c.ticker: c.id for c in setup.query(Company).all()}
    sessions: list[Session] = []

    def session_for(tenant_id: int) -> Session:
        session = Session(engine)
        session.info["tenant_id"] = tenant_id
        sessions.append(session)
        return session

    yield session_for, ids, companies
    for session in sessions:
        session.close()
    engine.dispose()


def _run(session_for, tenant_id, companies, *, passed_count=1, status="completed", age=0, candidates=None):
    """Crea un run del tenant con candidatos (PAAA apta, PBBB descartada)."""
    db = session_for(tenant_id)
    run = ProPickRun(
        as_of=NOW - timedelta(hours=age), status=status, funnel_version="t",
        universe_size=2, passed_count=passed_count, top_n=20, duration_ms=1, params={},
    )
    db.add(run)
    db.flush()
    for ticker, passed, rank in (candidates or [("PAAA", True, 1), ("PBBB", False, None)]):
        db.add(ProPickCandidate(
            run_id=run.id, company_id=companies[ticker], passed=passed, rank=rank,
            score=1.0 if passed else None, failed_gates=[] if passed else ["roic"],
            metrics={}, coverage={},
        ))
    db.commit()
    return run.id


def _list(db):
    return route.list_runs(limit=20, db=db)


# --- list_runs ---------------------------------------------------------------------
def test_tenant_without_runs_gets_the_shared_selection_read_only(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies)
    out = _list(session_for(b))
    assert [r.id for r in out] == [run_a]
    assert all(r.shared is True for r in out)


def test_empty_own_run_still_falls_back_to_the_shared_selection(world):
    """#6228: un run propio completado con 0 aptos no es una seleccion util."""
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies, age=5)
    _run(session_for, b, companies, passed_count=0)
    out = _list(session_for(b))
    assert run_a in [r.id for r in out]
    assert all(r.shared is True for r in out)


def test_failed_own_run_with_passed_count_is_not_usable_either(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies)
    _run(session_for, b, companies, status="failed", passed_count=3)
    out = _list(session_for(b))
    assert run_a in [r.id for r in out]
    assert all(r.shared is True for r in out)


def test_own_usable_selection_is_never_replaced_by_the_shared_one(world):
    session_for, (a, b), companies = world
    _run(session_for, a, companies)  # mas reciente
    run_b = _run(session_for, b, companies, age=30)
    out = _list(session_for(b))
    assert [r.id for r in out] == [run_b]
    assert out[0].shared is False


def test_unusable_runs_of_other_tenants_are_not_shared(world):
    session_for, (a, b), companies = world
    _run(session_for, a, companies, passed_count=0)
    _run(session_for, a, companies, status="failed", passed_count=4)
    own_empty = _run(session_for, b, companies, passed_count=0)
    out = _list(session_for(b))
    assert [r.id for r in out] == [own_empty]
    assert out[0].shared is False


def test_tenant_a_never_sees_runs_of_b_in_its_own_listing(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies)
    _run(session_for, b, companies, age=1)
    out = _list(session_for(a))
    assert [r.id for r in out] == [run_a]
    assert out[0].shared is False


def test_no_runs_anywhere_is_an_empty_list(world):
    session_for, (a, b), _ = world
    assert _list(session_for(b)) == []


# --- get_run -----------------------------------------------------------------------
def test_get_run_of_another_tenant_is_served_shared_with_its_candidates(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies)
    detail = route.get_run(run_a, only_passed=False, db=session_for(b))
    assert detail.shared is True
    assert [c.ticker for c in detail.candidates] == ["PAAA", "PBBB"]


def test_get_run_of_another_tenant_honours_only_passed(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies)
    detail = route.get_run(run_a, only_passed=True, db=session_for(b))
    assert detail.shared is True
    assert [c.ticker for c in detail.candidates] == ["PAAA"]


def test_get_run_of_the_own_tenant_is_not_shared(world):
    session_for, (a, b), companies = world
    run_b = _run(session_for, b, companies)
    detail = route.get_run(run_b, only_passed=False, db=session_for(b))
    assert detail.shared is False
    assert len(detail.candidates) == 2


def test_get_run_unknown_id_is_404_for_any_tenant(world):
    session_for, (a, b), companies = world
    _run(session_for, a, companies)
    with pytest.raises(HTTPException) as exc:
        route.get_run(999_999, only_passed=True, db=session_for(b))
    assert exc.value.status_code == 404


def test_get_run_does_not_mix_candidates_of_other_runs(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies)
    _run(session_for, b, companies, candidates=[("PBBB", True, 1)])
    detail = route.get_run(run_a, only_passed=True, db=session_for(b))
    assert [c.ticker for c in detail.candidates] == ["PAAA"]


# --- #6236: el listado compartido devuelve solo runs usables ---------------------------
def test_newer_empty_own_run_is_not_listed_over_an_older_usable_foreign_one(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies, age=10)
    own_empty = _run(session_for, b, companies, passed_count=0, age=0)
    out = _list(session_for(b))
    assert [r.id for r in out] == [run_a]
    assert own_empty not in [r.id for r in out]
    assert out[0].shared is True


def test_shared_listing_excludes_every_unusable_run_and_keeps_usable_ones_in_order(world):
    session_for, (a, b), companies = world
    old_a = _run(session_for, a, companies, age=20)
    new_a = _run(session_for, a, companies, age=10)
    _run(session_for, a, companies, passed_count=0, age=1)
    _run(session_for, a, companies, status="failed", passed_count=5, age=2)
    _run(session_for, b, companies, passed_count=0, age=0)
    _run(session_for, b, companies, status="failed", passed_count=3, age=3)
    out = _list(session_for(b))
    assert [r.id for r in out] == [new_a, old_a]
    assert all(r.shared is True for r in out)


def test_shared_listing_respects_the_limit_before_filtering_usable_runs(world):
    session_for, (a, b), companies = world
    run_a = _run(session_for, a, companies, age=10)
    _run(session_for, b, companies, passed_count=0, age=0)
    out = route.list_runs(limit=2, db=session_for(b))
    assert [r.id for r in out] == [run_a]

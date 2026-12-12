"""Retencion ProPicks: techo de runs por tenant + reuse_same_day.

Cada run persiste el universo entero y propick_candidates llego a
~1,05 M filas / 1,4 GB sin techo (12-dic-2026). Todos los lectores
usan el ultimo run completado; conservar 30 por tenant acota la tabla.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, ProPickCandidate, ProPickRun, Tenant
from app.services.propicks_funnel_service import execute_run, prune_old_runs


def _db() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="retention-test", name="Retention test")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    return db


def _company(db: Session, ticker: str = "RET") -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Co", exchange="TEST", currency="USD",
        sector="Industrials", industry="Test", company_type="standard",
        valuation_model="standard_dcf", special_sources=[],
        special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _run(db: Session, company: Company, *, days_ago: int,
         status: str = "completed", tenant_id: int | None = None) -> ProPickRun:
    run = ProPickRun(
        tenant_id=db.info["tenant_id"] if tenant_id is None else tenant_id,
        as_of=datetime.now(UTC) - timedelta(days=days_ago),
        status=status, funnel_version="propicks-funnel-v1",
        universe_size=1, passed_count=0, top_n=20, duration_ms=1, params={},
    )
    db.add(run)
    db.flush()
    db.add(ProPickCandidate(
        tenant_id=run.tenant_id, run_id=run.id, company_id=company.id,
        passed=False, failed_gates=["coverage"], metrics={}, coverage={},
    ))
    db.commit()
    return run


def test_prune_conserva_los_ultimos_y_borra_candidatos():
    with _db() as db:
        company = _company(db)
        runs = [_run(db, company, days_ago=d) for d in range(5, 0, -1)]

        dry = prune_old_runs(db, tenant_id=db.info["tenant_id"], keep=2, apply=False)
        assert dry == {"runs": 3, "candidates": 3}
        assert len(db.scalars(select(ProPickRun)).all()) == 5

        stats = prune_old_runs(db, tenant_id=db.info["tenant_id"], keep=2)
        assert stats == {"runs": 3, "candidates": 3}
        remaining = {r.id for r in db.scalars(select(ProPickRun)).all()}
        assert remaining == {runs[-1].id, runs[-2].id}
        candidates = db.scalars(select(ProPickCandidate)).all()
        assert {c.run_id for c in candidates} == remaining


def test_prune_no_toca_otro_tenant_ni_el_ultimo_completado():
    with _db() as db:
        company = _company(db)
        other = Tenant(external_id="otro", name="Otro")
        db.add(other)
        db.flush()
        db.info["tenant_id"] = other.id
        other_run = _run(db, company, days_ago=90, tenant_id=other.id)
        db.info["tenant_id"] = 1
        completed = _run(db, company, days_ago=10)
        _run(db, company, days_ago=1, status="failed")
        newest_failed = _run(db, company, days_ago=0, status="failed")

        # keep=1 conservaria solo el fallido mas nuevo; el ultimo
        # completado se protege siempre.
        prune_old_runs(db, tenant_id=1, keep=1)
        remaining = {
            r.id for r in db.scalars(
                select(ProPickRun).execution_options(include_all_tenants=True)
            ).all()
        }
        assert remaining == {other_run.id, completed.id, newest_failed.id}


def test_execute_run_poda_y_reuse_same_day_no_duplica():
    with _db() as db:
        company = _company(db)
        for d in range(40, 5, -1):
            _run(db, company, days_ago=d)
        db.commit()

        run = execute_run(db, top_n=10, reuse_same_day=True)
        total_runs = len(db.scalars(select(ProPickRun)).all())
        assert total_runs <= 30
        assert run.id in {r.id for r in db.scalars(select(ProPickRun)).all()}

        # Segundo disparo el mismo dia (reintento del actor): mismo run,
        # sin persistir otro universo de candidatos.
        candidates_before = len(db.scalars(select(ProPickCandidate)).all())
        again = execute_run(db, top_n=10, reuse_same_day=True)
        assert again.id == run.id
        assert len(db.scalars(select(ProPickCandidate)).all()) == candidates_before

        # Sin reuse (POST manual): run nuevo aunque ya haya uno hoy.
        manual = execute_run(db, top_n=10)
        assert manual.id != run.id


def test_reuse_same_day_no_reusa_run_con_top_n_menor():
    # Run manual de hoy con top_n=20 no cubre al actor diario (top_n=100):
    # reutilizarlo dejaria los ranks 21-100 sin persistir todo el dia.
    with _db() as db:
        company = _company(db)
        manual = _run(db, company, days_ago=0)
        assert manual.top_n == 20

        run = execute_run(db, top_n=100, reuse_same_day=True)
        assert run.id != manual.id
        assert run.top_n == 100

        again = execute_run(db, top_n=100, reuse_same_day=True)
        assert again.id == run.id

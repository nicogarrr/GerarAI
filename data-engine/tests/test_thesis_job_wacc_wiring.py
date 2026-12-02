"""Cableado WACC/metricas en run_thesis_job (#6224, cdd935bb): solo tests.

Antes de modelar, el job calcula el WACC trazable y deriva las metricas de los
hechos ya ingeridos; ninguna de las dos cosas puede romper la generacion.
"""
from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.database import SessionLocal, init_db
from app.models import Company, Tenant
from app.models.entities import CalculatedMetric, WorkflowRun, WorkflowStepRun
from app.seed import seed
from app.services import thesis_job_service as jobs
from app.services import wacc_input_service
from app.services.metric_calculation_service import MetricCalculationService
from app.services.thesis_service import ThesisService
from tests.test_thesis_jobs import _enqueue_without_dispatch


@pytest.fixture(autouse=True)
def _db():
    init_db()
    seed()
    db = SessionLocal()
    if db.query(Company).filter(Company.ticker == "AAPL").first() is None:
        # AAPL no esta en el maestro: los tests directos de ensure_traceable_wacc
        # lo necesitan aunque xdist reparta el fichero entre workers.
        db.add(Company(
            ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
            sector="Technology", industry="Consumer electronics", company_type="stock",
            valuation_model="dcf", special_sources=[], special_risks=[], factor_tags=[],
        ))
        db.commit()
    db.close()
    yield
    db = SessionLocal()
    for model in (WorkflowStepRun, WorkflowRun):
        db.query(model).delete()
    db.commit()
    db.close()


@pytest.fixture
def calls(monkeypatch):
    log: list[tuple] = []

    def generate(self, db, ticker, force_new_version=False, phase_callback=None, **kwargs):
        log.append(("generate", ticker, db.info.get("tenant_id")))
        for phase in jobs.THESIS_PHASES:
            if phase_callback:
                phase_callback(phase)

        class _T:
            id = 7
            version = 1
            status = "final"

        return _T()

    def wacc(db, company):
        log.append(("wacc", company.ticker, db.info.get("tenant_id")))
        return None

    def calculate_all(self, db, company, persist=True):
        log.append(("metrics", company.ticker, db.info.get("tenant_id"), persist))
        return []

    monkeypatch.setattr(ThesisService, "generate", generate)
    monkeypatch.setattr(wacc_input_service, "ensure_traceable_wacc", wacc)
    monkeypatch.setattr(MetricCalculationService, "calculate_all", calculate_all)
    return log


def _status(run_id):
    with SessionLocal() as db:
        return db.get(WorkflowRun, run_id).status


def test_wacc_and_metrics_run_before_modeling_in_that_order(monkeypatch, calls):
    run, _ = _enqueue_without_dispatch(monkeypatch)
    jobs.run_thesis_job(run.id)
    assert [c[0] for c in calls] == ["wacc", "metrics", "generate"]
    assert {c[1] for c in calls} == {"AAPL"}
    assert _status(run.id) == "succeeded"


def test_calculate_all_persists(monkeypatch, calls):
    run, _ = _enqueue_without_dispatch(monkeypatch)
    jobs.run_thesis_job(run.id)
    metrics = [c for c in calls if c[0] == "metrics"]
    assert len(metrics) == 1 and metrics[0][3] is True


def test_wacc_and_metrics_run_under_the_job_tenant(monkeypatch, calls):
    external_id = f"wacc-wiring-{uuid4().hex[:8]}"
    with SessionLocal() as db:
        tenant = Tenant(external_id=external_id, name="WACC wiring", metadata_={"created_by": "u-wacc"})
        db.add(tenant)
        db.commit()
        tenant_id = tenant.id
    run_id = None
    try:
        run, _ = _enqueue_without_dispatch(monkeypatch, ticker="AAPL", tenant_id=tenant_id, user_id="u-wacc")
        run_id = run.id
        jobs.run_thesis_job(run.id)
        assert [c[0] for c in calls] == ["wacc", "metrics", "generate"]
        assert all(c[2] == tenant_id for c in calls)
        assert _status(run.id) == "succeeded"
    finally:
        with SessionLocal() as db:
            if run_id is not None:
                db.query(WorkflowStepRun).filter(WorkflowStepRun.run_id == run_id).delete(synchronize_session=False)
                db.query(WorkflowRun).filter(WorkflowRun.id == run_id).delete(synchronize_session=False)
            db.query(Tenant).filter(Tenant.id == tenant_id).delete(synchronize_session=False)
            db.commit()


def test_wacc_failure_does_not_break_generation_and_skips_metrics(monkeypatch, calls):
    def boom(db, company):
        calls.append(("wacc", company.ticker, None))
        raise RuntimeError("FRED caido")

    monkeypatch.setattr(wacc_input_service, "ensure_traceable_wacc", boom)
    run, _ = _enqueue_without_dispatch(monkeypatch)
    jobs.run_thesis_job(run.id)
    assert [c[0] for c in calls] == ["wacc", "generate"]
    assert _status(run.id) == "succeeded"


def test_metrics_failure_does_not_break_generation(monkeypatch, calls):
    def boom(self, db, company, persist=True):
        calls.append(("metrics", company.ticker, None, persist))
        raise RuntimeError("hechos incompletos")

    monkeypatch.setattr(MetricCalculationService, "calculate_all", boom)
    run, _ = _enqueue_without_dispatch(monkeypatch)
    jobs.run_thesis_job(run.id)
    assert [c[0] for c in calls] == ["wacc", "metrics", "generate"]
    assert _status(run.id) == "succeeded"


# --- ensure_traceable_wacc: idempotente ------------------------------------------------
@pytest.fixture
def refresh_log(monkeypatch):
    log: list[str] = []

    async def refresh(self, db, company, *, shared=None):
        log.append(company.ticker)
        return {"missing": []}

    monkeypatch.setattr(wacc_input_service.WaccInputService, "refresh", refresh)
    return log


def _company(db):
    return db.query(Company).filter(Company.ticker == "AAPL").one()


def _metric(db, company, status="ok", value=Decimal("0.09")):
    db.add(CalculatedMetric(
        company_id=company.id, metric="wacc", value=value, period="current",
        status=status, formula="wacc", definition_version=f"t-{uuid4().hex[:6]}",
    ))
    db.commit()


def test_ensure_traceable_wacc_does_not_touch_an_existing_ok_wacc(refresh_log):
    with SessionLocal() as db:
        company = _company(db)
        _metric(db, company)
        assert wacc_input_service.ensure_traceable_wacc(db, company) is None
        assert wacc_input_service.ensure_traceable_wacc(db, company) is None
        assert refresh_log == []
        db.query(CalculatedMetric).filter_by(company_id=company.id, metric="wacc").delete()
        db.commit()


@pytest.mark.parametrize("status,value", [("insufficient_data", None), ("ok", None), ("stale", Decimal("0.1"))])
def test_ensure_traceable_wacc_refreshes_when_no_servable_wacc(refresh_log, status, value):
    with SessionLocal() as db:
        company = _company(db)
        db.query(CalculatedMetric).filter_by(company_id=company.id, metric="wacc").delete()
        db.commit()
        _metric(db, company, status=status, value=value)
        assert wacc_input_service.ensure_traceable_wacc(db, company) == {"missing": []}
        assert refresh_log == ["AAPL"]
        db.query(CalculatedMetric).filter_by(company_id=company.id, metric="wacc").delete()
        db.commit()


def test_ensure_traceable_wacc_refreshes_when_there_is_no_metric_at_all(refresh_log):
    with SessionLocal() as db:
        company = _company(db)
        db.query(CalculatedMetric).filter_by(company_id=company.id, metric="wacc").delete()
        db.commit()
        assert wacc_input_service.ensure_traceable_wacc(db, company) == {"missing": []}
        assert refresh_log == ["AAPL"]


# --- commit previo y rollback del except -------------------------------------------------
@pytest.fixture
def tx_log(monkeypatch):
    """Marca commit/rollback de Session en el mismo log que las llamadas espiadas."""
    from sqlalchemy.orm import Session

    log: list[str] = []
    real_commit, real_rollback = Session.commit, Session.rollback

    def commit(self):
        log.append("commit")
        return real_commit(self)

    def rollback(self):
        log.append("rollback")
        return real_rollback(self)

    monkeypatch.setattr(Session, "commit", commit)
    monkeypatch.setattr(Session, "rollback", rollback)
    return log


def test_job_commits_before_the_wacc_network_call(monkeypatch, tx_log):
    open_tx: list[bool] = []

    def wacc(db, company):
        tx_log.append("wacc")
        open_tx.append(db.in_transaction())

    def calculate_all(self, db, company, persist=True):
        tx_log.append("metrics")
        return []

    def generate(self, db, ticker, force_new_version=False, phase_callback=None, **kwargs):
        tx_log.append("generate")
        for phase in jobs.THESIS_PHASES:
            if phase_callback:
                phase_callback(phase)

        class _T:
            id = 7
            version = 1
            status = "final"

        return _T()

    monkeypatch.setattr(wacc_input_service, "ensure_traceable_wacc", wacc)
    monkeypatch.setattr(MetricCalculationService, "calculate_all", calculate_all)
    monkeypatch.setattr(ThesisService, "generate", generate)
    run, _ = _enqueue_without_dispatch(monkeypatch)
    jobs.run_thesis_job(run.id)
    assert tx_log.index("wacc") > 0 and tx_log[tx_log.index("wacc") - 1] == "commit"
    # la lectura de resolve_company no queda abierta durante la llamada de red
    assert open_tx == [False]
    assert tx_log.index("wacc") < tx_log.index("metrics") < tx_log.index("generate")


@pytest.mark.parametrize("failing", ["wacc", "metrics"])
def test_failure_in_wacc_or_metrics_rolls_back_before_generating(monkeypatch, tx_log, failing):
    def wacc(db, company):
        tx_log.append("wacc")
        if failing == "wacc":
            raise RuntimeError("boom")

    def calculate_all(self, db, company, persist=True):
        tx_log.append("metrics")
        raise RuntimeError("boom")

    def generate(self, db, ticker, force_new_version=False, phase_callback=None, **kwargs):
        tx_log.append("generate")
        for phase in jobs.THESIS_PHASES:
            if phase_callback:
                phase_callback(phase)

        class _T:
            id = 7
            version = 1
            status = "final"

        return _T()

    monkeypatch.setattr(wacc_input_service, "ensure_traceable_wacc", wacc)
    monkeypatch.setattr(MetricCalculationService, "calculate_all", calculate_all)
    monkeypatch.setattr(ThesisService, "generate", generate)
    run, _ = _enqueue_without_dispatch(monkeypatch)
    jobs.run_thesis_job(run.id)
    failed_at = tx_log.index(failing)
    between = tx_log[failed_at + 1 : tx_log.index("generate")]
    assert between == ["rollback"]
    assert _status(run.id) == "succeeded"

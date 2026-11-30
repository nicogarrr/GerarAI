"""run_workflow: re-consulta del run por idempotency_key cuando el servicio no trae run_id.

Runs grabados antes de que el servicio devolviera ``run_id`` no lo llevan en el
resultado: la ruta lo recupera por clave de idempotencia, acotado al tenant y
al nombre del workflow, nunca "el ultimo del tenant" (ver BE-04).
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.routes.workflows import WorkflowRunRequest, run_workflow
from app.core.database import Base, _scope_tenant_queries
from app.models import Company, Tenant, WorkflowRun
from app.services import workflow_run_service as wrs

SHADOW = "ThesisShadowComparisonWorkflow"
APPROVAL = "ThesisApprovalWorkflow"


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    tenants = [Tenant(external_id="t1", name="t1"), Tenant(external_id="t2", name="t2")]
    session.add_all(tenants)
    session.add(Company(ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
                        sector="Tech", industry="x", company_type="large_cap",
                        valuation_model="dcf"))
    session.commit()
    session.info["tenant_id"] = tenants[0].id
    session.info["other_tenant_id"] = tenants[1].id
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def explicit_scope_only():
    """Quita el listener global de scope por tenant.

    Es una segunda capa: con ella activa, el predicado explicito de la ruta
    (tenant_filters) es redundante y borrarlo no se notaria. Sin ella, solo el
    predicado de la ruta separa los tenants.
    """
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


def _run(db, tenant_id, name, key):
    row = WorkflowRun(tenant_id=tenant_id, workflow_name=name, status="running",
                      idempotency_key=key, input_payload={}, attempt=1,
                      started_at=wrs._utcnow())
    current = db.info.get("tenant_id")
    db.info["tenant_id"] = tenant_id  # el guard de escrituras cross-tenant exige el contexto del dueno
    try:
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.info["tenant_id"] = current


def _payload():
    return WorkflowRunRequest(ticker="aapl")


def _patch(monkeypatch, cls_path, method, result):
    monkeypatch.setattr(f"{cls_path}.{method}", lambda self, *a, **kw: dict(result))


# --- ThesisApprovalWorkflow --------------------------------------------------

def test_approval_without_run_id_is_resolved_by_key_within_tenant(db, monkeypatch, explicit_scope_only):
    # Distractores ANTES del correcto: db.scalar devuelve la primera fila, asi que
    # sin el filtro de clave o de tenant acertaria el distractor.
    _run(db, db.info["tenant_id"], "AAAOtherWorkflow", "k-1")  # misma clave, otro workflow (ordena antes)
    _run(db, db.info["tenant_id"], APPROVAL, "k-2")  # otro run del mismo tenant
    _run(db, db.info["other_tenant_id"], APPROVAL, "k-1")  # misma clave, otro tenant
    mine = _run(db, db.info["tenant_id"], APPROVAL, "k-1")
    _patch(monkeypatch, "app.services.thesis_graph_approval_service.ThesisGraphApprovalService",
           "start", {"status": "awaiting_approval"})
    out = run_workflow(APPROVAL, _payload(), db=db, idempotency_key="k-1")
    assert out["run_id"] == mine
    assert out["status"] == "awaiting_approval" and out["ticker"] == "AAPL"


def test_approval_without_key_or_run_keeps_run_id_none(db, monkeypatch):
    _run(db, db.info["tenant_id"], APPROVAL, "k-1")
    _patch(monkeypatch, "app.services.thesis_graph_approval_service.ThesisGraphApprovalService",
           "start", {"status": "awaiting_approval"})
    out = run_workflow(APPROVAL, _payload(), db=db, idempotency_key=None)
    assert out["run_id"] is None  # nunca "el ultimo del tenant"


def test_approval_prefers_run_id_from_service(db, monkeypatch):
    _run(db, db.info["tenant_id"], APPROVAL, "k-1")
    _patch(monkeypatch, "app.services.thesis_graph_approval_service.ThesisGraphApprovalService",
           "start", {"status": "ok", "run_id": 4242})
    assert run_workflow(APPROVAL, _payload(), db=db, idempotency_key="k-1")["run_id"] == 4242


def test_approval_requires_tenant_context(db):
    db.info.pop("tenant_id")
    with pytest.raises(HTTPException) as exc:
        run_workflow(APPROVAL, _payload(), db=db, idempotency_key="k")
    assert exc.value.status_code == 403


# --- ThesisShadowComparisonWorkflow -------------------------------------------

def test_shadow_replay_without_run_id_is_resolved_by_key_within_tenant(db, monkeypatch, explicit_scope_only):
    _run(db, db.info["tenant_id"], APPROVAL, "s-1")  # misma clave, otro workflow
    _run(db, db.info["tenant_id"], SHADOW, "s-2")  # otra clave, mismo tenant
    _run(db, db.info["other_tenant_id"], SHADOW, "s-1")  # misma clave, otro tenant
    mine = _run(db, db.info["tenant_id"], SHADOW, "s-1")
    _patch(monkeypatch, "app.services.thesis_shadow_service.ThesisShadowService", "run",
           {"status": "completed", "idempotent_replay": True})
    out = run_workflow(SHADOW, _payload(), db=db, idempotency_key="s-1")
    assert out["run_id"] == mine and out["workflow"] == SHADOW
    assert out["estimated_minutes"] == 0


def test_shadow_replay_keeps_run_id_from_service(db, monkeypatch):
    _patch(monkeypatch, "app.services.thesis_shadow_service.ThesisShadowService", "run",
           {"status": "completed", "idempotent_replay": True, "run_id": 77})
    assert run_workflow(SHADOW, _payload(), db=db, idempotency_key="s-1")["run_id"] == 77


def test_shadow_fresh_run_returns_result_run_id(db, monkeypatch):
    _patch(monkeypatch, "app.services.thesis_shadow_service.ThesisShadowService", "run",
           {"status": "completed", "run_id": 9})
    out = run_workflow(SHADOW, _payload(), db=db, idempotency_key="s-1")
    assert out["run_id"] == 9 and out["status"] == "completed" and out["ticker"] == "AAPL"


def test_shadow_requires_known_company_and_tenant(db, monkeypatch):
    with pytest.raises(HTTPException) as unknown:
        run_workflow(SHADOW, WorkflowRunRequest(ticker="NOPE"), db=db, idempotency_key=None)
    assert unknown.value.status_code == 404
    db.info.pop("tenant_id")
    with pytest.raises(HTTPException) as no_tenant:
        run_workflow(SHADOW, _payload(), db=db, idempotency_key=None)
    assert no_tenant.value.status_code == 403


@pytest.mark.parametrize("name", [APPROVAL, "GenerateThesisWorkflow", "EarningsWorkflow", "RedTeamWorkflow"])
def test_unknown_company_is_404_before_any_run_is_opened(db, name):
    with pytest.raises(HTTPException) as exc:
        run_workflow(name, WorkflowRunRequest(ticker="NOPE"), db=db, idempotency_key="k")
    assert exc.value.status_code == 404
    assert db.query(WorkflowRun).count() == 0


@pytest.mark.parametrize("name", [APPROVAL, SHADOW, "GenerateThesisWorkflow", "EarningsWorkflow",
                                  "RedTeamWorkflow"])
def test_ticker_is_required(db, name):
    with pytest.raises(HTTPException) as exc:
        run_workflow(name, WorkflowRunRequest(), db=db, idempotency_key=None)
    assert exc.value.status_code == 422

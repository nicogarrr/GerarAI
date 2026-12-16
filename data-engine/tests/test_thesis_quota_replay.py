"""Reentregas de GenerateThesisWorkflow: no hay otra generación que cobrar."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import workflows
from app.core import new_account_quota as quota
from app.core.database import Base, get_db
from app.models import Company, Tenant, WorkflowRun
from app.services.thesis_service import ThesisService

NOW = datetime(2026, 12, 16, 20, tzinfo=UTC)
URL = "/api/workflows/GenerateThesisWorkflow/run"
KEY = {"Idempotency-Key": "idem-thesis-1"}
BODY = {"ticker": "AAPL", "params": {"scope": {"quality": True, "levels": [2, 3]}}}


@pytest.fixture
def scenario(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant = Tenant(name="Prueba", external_id="quota-test", created_at=NOW - timedelta(days=1))
        db.add(tenant)
        for ticker in ("AAPL", "MSFT"):
            db.add(
                Company(
                    ticker=ticker,
                    name=ticker,
                    currency="USD",
                    exchange="X",
                    company_type="company",
                    valuation_model="fcf",
                )
            )
        db.commit()
        tenant_id = tenant.id

    charges = []
    calls = []

    def redis_eval(script, nkeys, key, cap):
        assert script == quota._SCRIPT and nkeys == 1 and cap == 1
        assert key == f"cavaai:new-account-thesis:{tenant_id}:day:{NOW:%Y%m%d}"
        charges.append(key)
        return 1 if len(charges) == 1 else 0

    def generate(self, db, ticker, **kwargs):
        calls.append(ticker)
        return SimpleNamespace(id=42, version=3, status="approved", rating="hold")

    cfg = SimpleNamespace(new_account_quota_enabled=True, new_account_days=7, new_account_theses_per_day=1)
    monkeypatch.setattr(ThesisService, "generate", generate)
    monkeypatch.setattr(quota, "get_settings", lambda: cfg)
    monkeypatch.setattr(workflows, "get_settings", lambda: cfg)
    monkeypatch.setattr(quota, "datetime", SimpleNamespace(now=lambda tz: NOW.astimezone(tz)))
    monkeypatch.setattr("app.core.cache._redis_client", lambda: SimpleNamespace(eval=redis_eval))

    def session():
        with Session(engine) as scoped:
            scoped.info["tenant_id"] = tenant_id
            yield scoped

    app = FastAPI()
    app.include_router(workflows.router, prefix="/api/workflows")
    app.dependency_overrides[get_db] = session
    try:
        with TestClient(app) as client:
            initial = client.post(URL, json=BODY, headers=KEY)
            assert initial.status_code == 200 and initial.json()["status"] == "completed"
            assert calls == ["AAPL"] and len(charges) == 1
            yield client, session, initial.json(), charges, calls
    finally:
        engine.dispose()


def test_same_committed_result_is_read_without_a_second_charge(scenario):
    client, _, initial, charges, calls = scenario
    reordered = {"ticker": " aapl ", "params": {"scope": {"levels": [2, 3], "quality": True}}}
    second = client.post(URL, json=reordered, headers=KEY)
    assert second.status_code == 200
    assert second.json() == {**initial, "idempotent_replay": True}
    assert len(charges) == 1 and calls == ["AAPL"]


@pytest.mark.parametrize(
    ("body", "headers"),
    [
        (BODY, {}),
        (BODY, {"Idempotency-Key": "new-key"}),
        ({**BODY, "ticker": "MSFT"}, KEY),
        ({"ticker": "AAPL", "params": {"scope": {"quality": 1, "levels": [2, 3]}}}, KEY),
        ({"ticker": "AAPL", "params": {"scope": {"quality": True, "levels": [3, 2]}}}, KEY),
    ],
)
def test_any_other_request_still_hits_the_real_guard(scenario, body, headers):
    client, _, _, charges, calls = scenario
    denied = client.post(URL, json=body, headers=headers)
    assert denied.status_code == 429 and denied.headers["retry-after"] == "14400"
    assert len(charges) == 2 and calls == ["AAPL"]


@pytest.mark.parametrize(
    "change",
    [
        {"status": "failed"},
        {"status": "running"},
        {"finished_at": None},
        {"input_payload": None},
        {"result_payload": None},
        {"result_payload": {"status": "completed", "result": {}}},
        {"result_payload": {"status": "completed", "result": {"thesis_id": True}}},
        {"result_payload": {"status": "failed", "result": {"thesis_id": 42}}},
    ],
)
def test_only_completed_thesis_with_saved_result_qualifies(scenario, change):
    client, session, _, charges, calls = scenario
    for db in session():
        row = db.scalars(select(WorkflowRun)).one()
        for field, value in change.items():
            setattr(row, field, value)
        db.commit()
    assert client.post(URL, json=BODY, headers=KEY).status_code == 429
    assert len(charges) == 2 and calls == ["AAPL"]


def test_company_is_still_checked_before_the_replay(scenario):
    client, _, _, charges, calls = scenario
    assert client.post(URL, json={**BODY, "ticker": "NOPE"}, headers=KEY).status_code == 404
    assert len(charges) == 1 and calls == ["AAPL"]


def test_no_tenant_still_fails_closed_before_any_replay(scenario):
    _, session, _, charges, calls = scenario
    for db in session():
        db.info.pop("tenant_id")
        with pytest.raises(HTTPException) as exc:
            workflows.run_workflow(
                "GenerateThesisWorkflow",
                workflows.WorkflowRunRequest.model_validate(BODY),
                db=db,
                idempotency_key=KEY["Idempotency-Key"],
            )
        assert exc.value.status_code == 403
    assert len(charges) == 1 and calls == ["AAPL"]

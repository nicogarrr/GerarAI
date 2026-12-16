"""Panel y workflow de expertos: la misma identidad al guardar y volver a abrir."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.models import Company, ThesisVersion
from app.services.expert_team import job
from tests.test_expert_team_job import _fake_reasoner
from tests.test_expert_team_thesis_store import _FakeProvider, _ordinary_versions, _seed_route_company, client

WORKFLOW = "/api/workflows/ExpertTeamThesisWorkflow/run"


@pytest.fixture(autouse=True)
def _enable_experts(monkeypatch):
    monkeypatch.setenv("EXPERT_TEAM_ENABLED", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(job, "_dispatch", lambda run: None)
    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *_a, **_kw: _FakeProvider())
    init_db()
    yield
    get_settings.cache_clear()


def _queued_report(root: str) -> int:
    response = client.post(root + "/experts/run")
    assert response.status_code == 202, response.text
    run_id = response.json()["job"]["id"]
    job.run_job(run_id, reasoner=_fake_reasoner)
    status = client.get(root + "/experts/job").json()["job"]
    assert status["id"] == run_id and status["status"] == "completed"
    return run_id


@pytest.mark.parametrize(("ticker", "alias"), [("XRQ.A", "xrq-a"), ("XRR-B", "xrr.b"), ("XRM", "xrm.mc")])
def test_panel_reopens_a_completed_job_via_the_same_alias(ticker, alias):
    _seed_route_company(ticker)
    if ticker == "XRM":
        with SessionLocal() as db:
            company = db.scalar(select(Company).where(Company.ticker == ticker))
            assert company is not None
            company.exchange = "BME"
            db.commit()
    ids = _ordinary_versions(ticker, primary_status="published")
    root = f"/api/thesis/{alias}"
    run_id = _queued_report(root)
    canonical = client.get(f"/api/thesis/{ticker}/experts").json()
    assert canonical["run_id"] == run_id and canonical["ticker"] == ticker
    assert client.get(root + "/experts").json() == canonical
    assert client.get(root + f"/experts?run={run_id}").json() == canonical
    with SessionLocal() as db:
        original = db.get(ThesisVersion, ids[0])
        assert original is not None and original.status == "published" and original.expected_value == 135
    assert [row["id"] for row in client.get(root + "/versions").json()] == ids


def test_workflow_and_panel_share_history_and_exact_run_for_an_alias():
    ticker, alias = "XRS.B", "XRS-B"
    _seed_route_company(ticker)
    root = f"/api/thesis/{alias}"
    previous = _queued_report(root)
    headers = {"Idempotency-Key": "test-expert-alias-replay"}
    response = client.post(WORKFLOW, json={"ticker": alias}, headers=headers)
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    assert response.json()["ticker"] == ticker
    replay = client.post(WORKFLOW, json={"ticker": ticker}, headers=headers)
    assert replay.json()["idempotent_replay"] and replay.json()["run_id"] == run_id
    latest = client.get(root + "/experts").json()
    assert latest["run_id"] == run_id and latest["is_latest"]
    assert [run["run_id"] for run in latest["history"]] == [previous]
    old = client.get(root + f"/experts?run={previous}").json()
    assert old["run_id"] == previous and not old["is_latest"]
    assert old["history"][0]["run_id"] == run_id
    assert client.get(f"/api/thesis/{ticker}/experts?run={run_id}").json() == latest
    assert client.get(root + "/versions").json() == []


def test_exact_share_class_wins_and_a_different_listing_does_not_inherit_the_report():
    _seed_route_company("XRT.B")
    _seed_route_company("XRT-B")
    _seed_route_company("XRUS")
    dotted = _queued_report("/api/thesis/XRT.B")
    dashed = _queued_report("/api/thesis/XRT-B")
    us_run = _queued_report("/api/thesis/XRUS")
    assert client.get("/api/thesis/XRT-B/experts").json()["run_id"] == dashed
    assert client.get(f"/api/thesis/XRT-B/experts?run={dotted}").status_code == 404
    assert client.get("/api/thesis/XRUS.MC/experts").json() is None
    assert client.get(f"/api/thesis/XRUS.MC/experts?run={us_run}").status_code == 404
    assert client.post(WORKFLOW, json={"ticker": "XRUS.MC"}).status_code == 404

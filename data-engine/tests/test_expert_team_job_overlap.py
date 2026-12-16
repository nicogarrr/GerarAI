"""Una ejecución síncrona no puede hacer perder ni duplicar el trabajo del panel."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.llm import LLMResponse, Message, Usage
from app.models import WorkflowRun
from app.services.expert_team import job
from tests.test_expert_team_thesis_store import _FakeProvider, _seed_route_company, client


@pytest.fixture()
def sent(monkeypatch):
    monkeypatch.setenv("EXPERT_TEAM_ENABLED", "true")
    get_settings.cache_clear()
    init_db()
    messages = []
    monkeypatch.setattr(job, "_dispatch", lambda run: messages.append(run.id))
    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *_a, **_kw: _FakeProvider())
    yield messages
    get_settings.cache_clear()


def _sync(ticker: str) -> int:
    response = client.post("/api/workflows/ExpertTeamThesisWorkflow/run", json={"ticker": ticker})
    assert response.status_code == 200, response.text
    return response.json()["run_id"]


@pytest.mark.parametrize("with_fact", [True, False])
def test_panel_translates_succeeded_without_changing_the_workflow(with_fact, sent):
    # Incluso sin fact anual, valoración puede aportar otras fuentes válidas.
    ticker = "XJSYNC" if with_fact else "XJVALU"
    _seed_route_company(ticker, with_fact=with_fact)
    root = f"/api/thesis/{ticker}/experts"
    run_id = _sync(ticker)
    data = client.get(root + "/job").json()["job"]
    assert data["id"] == run_id and data["status"] == "completed"
    assert data["answered"] and data["error_class"] is None
    assert client.get(root).json()["run_id"] == run_id
    with SessionLocal() as db:
        row = db.get(WorkflowRun, run_id)
        assert row is not None and row.status == "succeeded" and row.error_class is None
    assert sent == []


def test_succeeded_without_citations_is_not_a_ready_report(monkeypatch, sent):
    class EmptyProvider:
        async def complete(self, request):
            body = '{"summary": "", "stance": "neutral", "claims": []}'
            return LLMResponse(message=Message("assistant", body), usage=Usage(), model="fake", provider="fake")

    ticker = "XJEMPTY"
    _seed_route_company(ticker)
    root = f"/api/thesis/{ticker}/experts"
    good = _sync(ticker)
    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *_a, **_kw: EmptyProvider())
    empty = _sync(ticker)
    data = client.get(root + "/job").json()["job"]
    assert data["id"] == empty and data["status"] == "failed"
    assert data["answered"] == [] and data["error_class"] == "NoExpertAnswered"
    assert client.get(root).json()["run_id"] == good
    with SessionLocal() as db:
        row = db.get(WorkflowRun, empty)
        assert row is not None and row.status == "succeeded" and row.error_class is None
        assert row.result_payload is not None and row.result_payload["expert_report"] is None
    assert sent == []


@pytest.mark.parametrize("running", [False, True])
def test_newer_sync_result_does_not_hide_or_redispatch_an_active_job(running, sent):
    ticker = "XJRUN" if running else "XJQUEUE"
    _seed_route_company(ticker)
    root = f"/api/thesis/{ticker}/experts"
    first = client.post(root + "/run").json()["job"]["id"]
    if running:
        with SessionLocal() as db:
            row = db.get(WorkflowRun, first)
            assert row is not None
            row.status = "running"
            row.started_at = datetime.now(UTC)
            db.commit()
    newer = _sync(ticker)
    assert newer > first and client.get(root).json()["run_id"] == newer
    state = client.get(root + "/job").json()["job"]
    retry = client.post(root + "/run").json()
    assert sent == [first]
    assert state["id"] == first and state["status"] == ("running" if running else "queued")
    assert retry["job"]["id"] == first and retry["created"] is False


def test_stale_job_does_not_cover_a_newer_success_or_block_regeneration(sent):
    ticker = "XJSTALE"
    _seed_route_company(ticker)
    root = f"/api/thesis/{ticker}/experts"
    first = client.post(root + "/run").json()["job"]["id"]
    with SessionLocal() as db:
        row = db.get(WorkflowRun, first)
        assert row is not None
        row.status = "running"
        row.started_at = datetime.now(UTC) - job.STALE_AFTER - timedelta(seconds=5)
        db.commit()
    newer = _sync(ticker)
    assert client.get(root + "/job").json()["job"]["id"] == newer
    created = client.post(root + "/run").json()
    assert created["created"] and created["job"]["id"] > newer
    assert sent == [first, created["job"]["id"]]


def test_stale_poll_releases_the_button_without_mutating_the_run(sent):
    ticker = "XJRETRY"
    _seed_route_company(ticker)
    root = f"/api/thesis/{ticker}/experts"
    first = client.post(root + "/run").json()["job"]["id"]
    with SessionLocal() as db:
        row = db.get(WorkflowRun, first)
        assert row is not None
        row.created_at = datetime.now(UTC) - job.STALE_AFTER - timedelta(seconds=5)
        db.commit()
    status = client.get(root + "/job").json()["job"]
    assert status["status"] == "failed" and status["error_class"] == "StaleRun"
    with SessionLocal() as db:
        original = db.get(WorkflowRun, first)
        assert original is not None and original.status == "queued"
    retry = client.post(root + "/run").json()
    assert retry["created"] and sent == [first, retry["job"]["id"]]
    again = client.post(root + "/run").json()
    assert not again["created"] and again["job"]["id"] == retry["job"]["id"]
    assert len(sent) == 2


def test_pre_report_workflows_do_not_announce_a_missing_panel_as_completed():
    row = WorkflowRun(status="succeeded", result_payload={"result": {"reports": []}})
    projected = job.job_payload(row)
    assert projected is not None and projected["status"] == "failed"
    assert projected["error_class"] == "ExpertReportUnavailable"
    assert row.status == "succeeded"

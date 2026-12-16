"""Disparador del panel de expertos (A21): job en segundo plano + rutas.

Antes nada en la UI lanzaba ExpertTeamThesisWorkflow: el panel estaba
encendido en producción y no constaba ni una corrida. Aquí: encolar crea la
corrida (y reutiliza la activa), el actor la completa donde la vista ya lee
(status="completed") y con el flag apagado las rutas responden 404 sin
encolar nada. LLM falso, sin red.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

import main
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.models import Company, FinancialFact, ThesisVersion, WorkflowRun
from app.services.expert_team import job as expert_job
from tests.auth_helpers import csrf_client

client = csrf_client(main.app)
TICKER = "XJOB"


def _seed() -> None:
    init_db()
    db = SessionLocal()
    try:
        company = db.scalar(select(Company).where(Company.ticker == TICKER))
        if company is None:
            company = Company(ticker=TICKER, name=TICKER, exchange="NASDAQ", currency="USD", sector="Tech",
                              industry="Tech", company_type="operating", valuation_model="dcf",
                              special_sources=[], special_risks=[], factor_tags=[])
            db.add(company)
            db.flush()
        if db.scalar(select(FinancialFact).where(FinancialFact.company_id == company.id)) is None:
            db.add(FinancialFact(company_id=company.id, metric="revenue", value=1000, unit="USD",
                                 period="FY", fiscal_year=2025, source_type="sec", is_reported=True))
        db.commit()
    finally:
        db.close()


@pytest.fixture()
def flag_on(monkeypatch):
    monkeypatch.setenv("EXPERT_TEAM_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def flag_off(monkeypatch):
    monkeypatch.setenv("EXPERT_TEAM_ENABLED", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_flag_off_routes_404_and_nothing_queued(flag_off):
    _seed()
    assert client.post(f"/api/thesis/{TICKER}/experts/run").status_code == 404
    assert client.get(f"/api/thesis/{TICKER}/experts/job").status_code == 404


def test_enqueue_reuses_active_run(flag_on, monkeypatch):
    _seed()
    sent: list[int] = []
    monkeypatch.setattr(expert_job, "_dispatch", lambda run: sent.append(run.id))
    first = client.post(f"/api/thesis/{TICKER}/experts/run")
    assert first.status_code == 202, first.text
    job = first.json()["job"]
    assert job["status"] == "queued" and first.json()["created"] is True
    second = client.post(f"/api/thesis/{TICKER}/experts/run")
    assert second.json()["created"] is False
    assert second.json()["job"]["id"] == job["id"]
    assert sent == [job["id"]]
    latest = client.get(f"/api/thesis/{TICKER}/experts/job").json()["job"]
    assert latest["id"] == job["id"] and latest["status"] == "queued"
    # Limpieza: la corrida encolada no debe filtrarse a otros tests.
    db = SessionLocal()
    try:
        run = db.get(WorkflowRun, job["id"])
        assert run is not None
        run.status = "failed"
        db.commit()
    finally:
        db.close()


async def _fake_reasoner(system: str, user: str, max_tokens: int, task: str) -> str:
    payload = json.loads(user)
    claims = [{"text": "dato leído", "numbers": [], "citations": [ev["id"]]} for ev in payload["evidence"]]
    return json.dumps({"summary": "resumen", "stance": "neutral", "claims": claims})


def test_run_job_completes_where_the_view_reads(flag_on, monkeypatch):
    _seed()
    monkeypatch.setattr(expert_job, "_dispatch", lambda run: None)
    created = client.post(f"/api/thesis/{TICKER}/experts/run").json()
    run_id = created["job"]["id"]
    expert_job.run_job(run_id, reasoner=_fake_reasoner)
    db = SessionLocal()
    try:
        run = db.get(WorkflowRun, run_id)
        assert run is not None and run.status == "completed"
        result = (run.result_payload or {})["result"]
        assert "fundamental" in result["plan"]
        fundamental = next(r for r in result["reports"] if r["expert"] == "fundamental")
        assert any(not c["reason"] for c in fundamental["claims"])
        report = (run.result_payload or {})["expert_report"]
        assert report["status"] == "draft"
        assert report["trace"]["workflow_run_id"] == run_id
        assert "dato leído [" in report["markdown"]
        company = db.scalar(select(Company).where(Company.ticker == TICKER))
        assert company is not None
        assert db.scalars(select(ThesisVersion).where(ThesisVersion.company_id == company.id)).all() == []
    finally:
        db.close()
    # Y la vista del panel ya lo sirve con confianza derivada.
    body = client.get(f"/api/thesis/{TICKER}/experts").json()
    section = next(s for s in body["sections"] if s["expert"] == "fundamental")
    assert section["cited"] >= 1
    assert client.get(f"/api/thesis/{TICKER}/latest").status_code == 404
    assert client.get(f"/api/thesis/{TICKER}/experts?run={run_id}").json()["run_id"] == run_id
    assert section["confidence"] in {"high", "medium", "low"}


async def _failing_reasoner(system: str, user: str, max_tokens: int, task: str) -> str:
    raise RuntimeError("cuota en pausa")


def test_run_without_answers_fails_and_keeps_previous_verdict(flag_on, monkeypatch):
    # Cuota en pausa: ningún experto responde. La corrida queda failed y la
    # vista sigue sirviendo el último veredicto bueno, no una corrida vacía.
    _seed()
    monkeypatch.setattr(expert_job, "_dispatch", lambda run: None)
    good_id = client.post(f"/api/thesis/{TICKER}/experts/run").json()["job"]["id"]
    expert_job.run_job(good_id, reasoner=_fake_reasoner)
    assert client.get(f"/api/thesis/{TICKER}/experts").json()["run_id"] == good_id

    bad_id = client.post(f"/api/thesis/{TICKER}/experts/run").json()["job"]["id"]
    expert_job.run_job(bad_id, reasoner=_failing_reasoner)
    db = SessionLocal()
    try:
        run = db.get(WorkflowRun, bad_id)
        assert run is not None and run.status == "failed"
        assert run.error_class == "NoExpertAnswered"
    finally:
        db.close()
    assert client.get(f"/api/thesis/{TICKER}/experts").json()["run_id"] == good_id
    latest_job = client.get(f"/api/thesis/{TICKER}/experts/job").json()["job"]
    assert latest_job["id"] == bad_id and latest_job["status"] == "failed"

"""Informe de expertos persistido aparte de las versiones de la tesis fundamental."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from sqlalchemy import select

import main
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.llm import LLMResponse, Message, Usage
from app.models import Company, FinancialFact, ThesisVersion, WorkflowRun
from app.services.expert_team.models import Claim, ExpertReport, RunContext, TeamResult
from app.services.expert_team.thesis_store import prepare_team_report
from app.services.thesis_service import ThesisService
from tests.auth_helpers import csrf_client

client = csrf_client(main.app)


def _result(*, verdict: dict | None = None, claims: list[dict] | None = None) -> dict:
    return {
        "context": {"tenant_id": 1, "ticker": "MSFT", "mode": "thesis", "lang": "es"},
        "plan": ["fundamental", "valuation", "news"],
        "reports": [
            {
                "expert": "fundamental",
                "status": "ok",
                "summary": "Crece",
                "stance": "positive",
                "prompt_version": "expert_fundamental-v3",
                "claims": claims
                if claims is not None
                else [
                    {
                        "text": "Ingresos 245 mil millones",
                        "numbers": [245.0],
                        "citations": ["ev-1"],
                        "reason": "",
                    },
                    {"text": "Cifra sin fuente", "numbers": [], "citations": [], "reason": "uncited"},
                ],
                "dropped": [],
            },
            {"expert": "valuation", "status": "timeout", "summary": "", "stance": "neutral", "claims": []},
            {"expert": "news", "status": "ok", "summary": "x", "stance": "neutral", "claims": []},
        ],
        "sources": [
            {
                "id": "ev-1",
                "table": "financial_facts",
                "source": "SEC EDGAR",
                "period": "FY",
                "date": "2025",
                "url": "https://www.sec.gov/Archives/edgar/data/789019/x-index.htm",
            }
        ],
        "conflicts": [{"type": "stance", "positive": ["fundamental"], "negative": ["risk"]}],
        "verdict": verdict
        if verdict is not None
        else {"source": "judge", "label": "positive", "rationale": "Pesa más el crecimiento."},
    }


@pytest.fixture()
def flag_on(monkeypatch):
    """El workflow solo corre con el flag del piloto (defecto apagado)."""
    monkeypatch.setenv("EXPERT_TEAM_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_report_preserves_evidence_and_trace():
    saved = prepare_team_report(_result(), "MSFT", workflow_run_id=42)["expert_report"]
    assert saved is not None and saved["status"] == "draft"
    markdown = saved["markdown"]
    assert "No es consejo financiero" in markdown
    assert "Ingresos 245 mil millones [1]" in markdown
    assert "Veredicto del juez: a favor. Pesa más el crecimiento." in markdown
    assert "Cifra sin fuente" not in markdown
    trace = saved["trace"]
    assert trace["workflow_run_id"] == 42
    assert trace["validated_claims"] == 1 and trace["dropped_claims"] == 1
    assert trace["sources"][0]["id"] == "ev-1"
    assert trace["verdict"]["label"] == "positive"
    assert trace["experts"][0]["dropped"] == [{"text": "Cifra sin fuente", "reason": "uncited"}]


def test_live_result_and_json_roundtrip_have_equal_reports_without_mutating_input():
    result = TeamResult(
        context=RunContext(tenant_id=1, ticker="MSFT"),
        plan=["fundamental"],
        reports=[ExpertReport(
            expert="fundamental", status="ok",
            claims=[
                Claim(text="Ingresos 245", citations=("ev-1",)),
                Claim(text="Dato ajeno", citations=("ev-2",)),
                Claim(text="Dato marcado", citations=("ev-1",), reason="mark:unsupported"),
            ],
        )],
        sources=[
            {"id": "ev-1", "expert": "fundamental", "table": "financial_facts"},
            {"id": "ev-2", "expert": "risk", "table": "risk_events"},
        ],
    ).to_dict()
    serialized = json.dumps(result)
    live = prepare_team_report(result, "MSFT", workflow_run_id=42)
    replayed = prepare_team_report(json.loads(serialized), "MSFT", workflow_run_id=42)
    assert json.loads(json.dumps(live)) == replayed
    assert json.dumps(result) == serialized
    draft = live["expert_report"]
    assert "Ingresos 245 [1]" in draft["markdown"]
    assert "Dato ajeno" not in draft["markdown"] and "Dato marcado" not in draft["markdown"]
    assert draft["trace"]["validated_claims"] == 1 and draft["trace"]["dropped_claims"] == 2
    assert draft["trace"]["experts"][0]["claims"][0]["citations"] == ["ev-1"]


@pytest.mark.parametrize("citations", [None, "ev-1", (), (" ",), [None], [1], ["ev-404"], ["ev-1", "ev-404"]])
def test_bad_or_unresolved_citations_are_not_evidence(citations):
    result = _result(claims=[{"text": "No hay respaldo", "citations": citations}])
    value = prepare_team_report(result, "MSFT", workflow_run_id=42)
    assert value["expert_report"] is None
    assert value["result"]["reports"][0]["claims"][0]["reason"] == "uncited"


def test_ambiguous_source_id_never_proves_a_claim():
    result = _result()
    result["sources"].append({"id": "ev-1", "table": "risk_events"})
    assert prepare_team_report(result, "MSFT", workflow_run_id=42)["expert_report"] is None


def test_judge_timeout_keeps_a_cited_report_without_a_verdict():
    result = _result(verdict={"label": "neutral", "rationale": "", "source": "timeout"})
    report = prepare_team_report(result, "MSFT", workflow_run_id=42)["expert_report"]
    assert report is not None and "no llegó a tiempo" in report["markdown"]
    assert report["trace"]["judge_timed_out"] is True


class _FakeProvider:
    def __init__(self) -> None:
        self.tasks: list[str] = []

    async def complete(self, request):
        self.tasks.append(dict(request.metadata).get("expert_team_task", ""))
        payload = json.loads(request.messages[-1].content)
        claims = [
            {"text": "dato leído", "numbers": [], "citations": [ev["id"]]} for ev in payload["evidence"]
        ]
        body = json.dumps({"summary": "resumen", "stance": "neutral", "claims": claims})
        return LLMResponse(message=Message("assistant", body), usage=Usage(), model="fake", provider="fake")


def _seed_route_company(ticker: str, *, with_fact: bool = True) -> None:
    db = SessionLocal()
    try:
        company = db.scalar(select(Company).where(Company.ticker == ticker))
        if company is None:
            company = Company(
                ticker=ticker,
                name=ticker,
                exchange="NASDAQ",
                currency="USD",
                sector="Tech",
                industry="Tech",
                company_type="operating",
                valuation_model="dcf",
                special_sources=[],
                special_risks=[],
                factor_tags=[],
            )
            db.add(company)
            db.commit()
        if with_fact and (
            db.scalar(select(FinancialFact).where(FinancialFact.company_id == company.id)) is None
        ):
            db.add(
                FinancialFact(
                    company_id=company.id,
                    metric="revenue",
                    value=Decimal("100"),
                    unit="USD",
                    period="FY",
                    fiscal_year=2025,
                    source_type="SEC",
                    is_reported=True,
                )
            )
            db.commit()
    finally:
        db.close()


def _ordinary_versions(ticker: str, *, primary_status: str | None) -> list[int]:
    db = SessionLocal()
    try:
        company = db.scalar(select(Company).where(Company.ticker == ticker))
        assert company is not None
        statuses = [] if primary_status is None else ["published"]
        if primary_status == "draft":
            statuses.append("draft")
        rows = [
            ThesisVersion(
                company_id=company.id, version=version, status=status,
                current_price=100, expected_value=135,
                thesis_markdown=f"Tesis fundamental {version}",
                executive_summary=f"Resumen fundamental {version}", rating="watch",
            )
            for version, status in enumerate(statuses, 1)
        ]
        db.add_all(rows)
        db.commit()
        return [row.id for row in rows]
    finally:
        db.close()


@pytest.mark.parametrize("primary_status", [None, "draft", "published"])
def test_workflow_report_is_persisted_without_displacing_current_thesis(primary_status, monkeypatch, flag_on):
    init_db()
    ticker = f"XR{primary_status or 'NONE'}".upper()
    _seed_route_company(ticker)
    ids = _ordinary_versions(ticker, primary_status=primary_status)
    thesis_url = f"/api/thesis/{ticker}"
    before = client.get(thesis_url + "/latest")
    history = client.get(thesis_url + "/history").json()
    fake = _FakeProvider()
    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *a, **k: fake)
    workflow_url = "/api/workflows/ExpertTeamThesisWorkflow/run"
    first = client.post(workflow_url, json={"ticker": ticker})
    second = client.post(workflow_url, json={"ticker": ticker})
    assert first.status_code == second.status_code == 200
    assert "expert_team.fundamental" in fake.tasks
    assert first.json()["thesis_version_id"] is None
    assert second.json()["thesis_version_id"] is None
    run_id, new_id = first.json()["run_id"], second.json()["run_id"]
    assert run_id != new_id

    # Nueva sesión: no basta con que el informe estuviera en memoria del handler.
    db = SessionLocal()
    try:
        run = db.get(WorkflowRun, run_id)
        assert run is not None and run.status == "succeeded"
        report = run.result_payload["expert_report"]
        assert report["status"] == "draft"
        assert "dato leído [" in report["markdown"]
        assert report["trace"]["workflow_run_id"] == run_id
        service = ThesisService()
        published = service.latest_published(db, ticker)
        if ids:
            assert published is not None and published.id == ids[0] and published.expected_value == 135
            assert service.by_version(db, ticker, 1).id == ids[0]
        else:
            assert published is None
        assert service.by_version(db, ticker, len(ids) + 1) is None
    finally:
        db.close()

    current = client.get(thesis_url + "/latest")
    assert current.status_code == before.status_code == (200 if ids else 404)
    if ids:
        assert current.json()["id"] == before.json()["id"] == ids[-1]
        assert current.json()["status"] == primary_status
        assert current.json()["expected_value"] == before.json()["expected_value"]
    assert client.get(thesis_url + "/history").json() == history
    assert [row["id"] for row in client.get(thesis_url + "/versions").json()] == ids[::-1]

    # Ambos informes siguen ahí y abrir una corrida concreta no abre la reciente.
    panel = client.get(thesis_url + "/experts").json()
    assert panel["run_id"] == new_id
    assert any(item["run_id"] == run_id for item in panel["history"])
    old = client.get(thesis_url + f"/experts?run={run_id}").json()
    assert old["run_id"] == run_id and old["is_latest"] is False
    assert any(claim["refs"] for section in old["sections"] for claim in section["claims"])

    # No ejecutar la aprobación: comprobar solo qué id elegiría la ruta.
    captured = []
    def capture_approval(db, thesis_id, *_args, **_kwargs):
        captured.append(thesis_id)
        raise ValueError("Aprobación simulada, sin cambios")

    monkeypatch.setattr("app.api.routes.thesis.apply_approval_decision", capture_approval)
    approval = client.post(thesis_url + "/approve", json={
        "decision": "approved", "actor": "qa", "thesis_version_id": ids[-1] if ids else 2**31 - 1,
    })
    assert approval.status_code == (409 if ids else 404), approval.text
    assert captured == ([ids[-1]] if ids else [])


def test_workflow_without_evidence_cannot_cover_a_previous_report(monkeypatch, flag_on):
    init_db()
    ticker = "XRNOEVIDENCE"
    _seed_route_company(ticker)
    fake = _FakeProvider()
    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *a, **k: fake)
    workflow_url = "/api/workflows/ExpertTeamThesisWorkflow/run"
    good = client.post(workflow_url, json={"ticker": ticker})
    assert good.status_code == 200, good.text

    class UncitedProvider:
        async def complete(self, request):
            body = json.dumps({
                "summary": "Sin respaldo", "stance": "positive",
                "claims": [{"text": "Dato sin respaldo", "numbers": [], "citations": ["ev-404"]}],
            })
            return LLMResponse(message=Message("assistant", body), usage=Usage(), model="fake", provider="fake")

    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *a, **k: UncitedProvider())
    bad = client.post(workflow_url, json={"ticker": ticker})
    assert bad.status_code == 200, bad.text
    assert bad.json()["thesis_version_id"] is None
    bad_id = bad.json()["run_id"]
    db = SessionLocal()
    try:
        run = db.get(WorkflowRun, bad_id)
        assert run is not None and run.result_payload["expert_report"] is None
    finally:
        db.close()
    assert client.get(f"/api/thesis/{ticker}/latest").status_code == 404
    assert client.get(f"/api/thesis/{ticker}/experts").json()["run_id"] == good.json()["run_id"]
    assert client.get(f"/api/thesis/{ticker}/experts?run={bad_id}").status_code == 404

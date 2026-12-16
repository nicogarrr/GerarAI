"""El veredicto del equipo de expertos se persiste como borrador de tesis.

El workflow ExpertTeamThesisWorkflow guardaba su resultado solo en
``workflow_runs``. Ahora ``store_team_verdict`` lo persiste además como
``ThesisVersion`` en estado ``draft`` (nunca publicado: la publicación sigue
exigiendo aprobación humana) con su traza en una ``ThesisSection``
(``expert_team``): qué expertos, qué afirmaciones validadas, cuáles se
descartaron, fuentes, conflictos y veredicto del juez.

Sin LLM real en los tests de persistencia: el resultado del equipo se
construye a mano. El test de ruta usa el mismo LLM FALSO que
test_expert_team_workflow, con un hecho financiero sembrado para que el
experto fundamental tenga evidencia que citar.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import main
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.llm import LLMResponse, Message, Usage
from app.models import Company, FinancialFact, Tenant, ThesisSection, ThesisVersion
from app.models.entities import Base
from app.services.expert_team.models import Claim, ExpertReport, RunContext, TeamResult
from app.services.expert_team.thesis_store import (
    EXPERT_TEAM_SECTION_KEY,
    store_team_verdict,
    team_result_fingerprint,
)
from app.services.thesis_approval_service import APPROVABLE_STATUSES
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


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(Tenant(id=1, external_id="a"))
        session.add(
            Company(
                ticker="MSFT",
                name="Microsoft",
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
        )
        session.commit()
        yield session


def _company(db: Session) -> Company:
    return db.scalars(select(Company).where(Company.ticker == "MSFT")).one()


def _versions(db: Session) -> list[ThesisVersion]:
    return list(db.scalars(select(ThesisVersion).order_by(ThesisVersion.version)))


def test_store_creates_draft_never_published(db):
    thesis = store_team_verdict(db, _company(db), _result(), workflow_run_id=42)
    assert thesis is not None
    assert thesis.status == "draft"
    assert thesis.status != "published"
    assert thesis.version == 1
    assert thesis.rating == "watch"
    assert thesis.current_price is None
    assert thesis.base_value is None and thesis.bear_value is None and thesis.bull_value is None
    assert thesis.input_fingerprint == team_result_fingerprint(_result())
    assert "No es consejo financiero" in thesis.thesis_markdown
    assert "Not financial advice" in thesis.thesis_markdown
    assert "Ingresos 245 mil millones [1]" in thesis.thesis_markdown
    assert "https://www.sec.gov/Archives/edgar/data/789019/x-index.htm" in thesis.thesis_markdown
    assert "Veredicto del juez: a favor. Pesa más el crecimiento." in thesis.thesis_markdown
    assert "Cifra sin fuente" not in thesis.thesis_markdown
    assert "Borrador pendiente de aprobación humana" in thesis.executive_summary
    assert "borrador pendiente de aprobación humana" in thesis.thesis_markdown

    section = db.scalar(
        select(ThesisSection).where(
            ThesisSection.thesis_version_id == thesis.id,
            ThesisSection.section_key == EXPERT_TEAM_SECTION_KEY,
        )
    )
    assert section is not None
    assert section.status == "draft"
    trace = section.metadata_
    assert trace["workflow_run_id"] == 42
    assert trace["plan"] == ["fundamental", "valuation", "news"]
    assert trace["verdict"] == {
        "source": "judge",
        "label": "positive",
        "rationale": "Pesa más el crecimiento.",
    }
    assert trace["validated_claims"] == 1
    assert trace["dropped_claims"] == 1
    assert trace["judge_timed_out"] is False
    fundamental = next(e for e in trace["experts"] if e["name"] == "fundamental")
    assert fundamental["prompt_version"] == "expert_fundamental-v3"
    assert fundamental["claims"] == [
        {"text": "Ingresos 245 mil millones", "citations": ["ev-1"], "numbers": [245.0], "metric": None}
    ]
    assert fundamental["dropped"] == [{"text": "Cifra sin fuente", "reason": "uncited"}]
    assert trace["sources"][0]["id"] == "ev-1"
    assert trace["conflicts"] == [{"type": "stance", "positive": ["fundamental"], "negative": ["risk"]}]
    assert thesis.valuation_basis is not None
    assert thesis.valuation_basis["expert_team"]["fingerprint"] == thesis.input_fingerprint


def test_live_team_result_and_json_roundtrip_share_one_cited_draft(db):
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
    company = _company(db)
    live = store_team_verdict(db, company, result, workflow_run_id=42)
    assert live is not None and live.status == "draft"
    assert "Ingresos 245 [1]" in live.thesis_markdown
    assert "Dato ajeno" not in live.thesis_markdown and "Dato marcado" not in live.thesis_markdown
    assert live.valuation_basis is not None
    trace = live.valuation_basis["expert_team"]
    assert trace["validated_claims"] == 1 and trace["dropped_claims"] == 2
    assert trace["experts"][0]["claims"][0]["citations"] == ["ev-1"]
    assert json.dumps(result) == serialized  # no mutar los informes que se devuelven al cliente
    replayed = store_team_verdict(db, company, json.loads(serialized), workflow_run_id=43)
    assert replayed is not None and replayed.id == live.id
    assert len(_versions(db)) == 1


@pytest.mark.parametrize("citations", [None, "ev-1", (), (" ",), [None], [1], ["ev-404"], ["ev-1", "ev-404"]])
def test_bad_or_unresolved_citations_are_not_evidence(db, citations):
    result = _result(claims=[{"text": "No hay respaldo", "citations": citations}])
    assert store_team_verdict(db, _company(db), result, workflow_run_id=42) is None
    assert _versions(db) == []


def test_ambiguous_source_id_never_proves_a_claim(db):
    result = _result()
    result["sources"].append({"id": "ev-1", "table": "risk_events"})
    assert store_team_verdict(db, _company(db), result, workflow_run_id=42) is None
    assert _versions(db) == []


def test_store_is_idempotent_for_the_same_result(db):
    company = _company(db)
    first = store_team_verdict(db, company, _result(), workflow_run_id=42)
    second = store_team_verdict(db, company, _result(), workflow_run_id=43)
    assert first is not None and second is not None
    assert first.id == second.id
    assert len(_versions(db)) == 1


def test_store_creates_a_new_version_when_the_result_changes(db):
    company = _company(db)
    first = store_team_verdict(db, company, _result(), workflow_run_id=42)
    changed = _result(
        claims=[
            {"text": "Ingresos 250 mil millones", "numbers": [250.0], "citations": ["ev-1"], "reason": ""}
        ]
    )
    second = store_team_verdict(db, company, changed, workflow_run_id=43)
    assert first is not None and second is not None
    assert second.id != first.id
    assert [v.version for v in _versions(db)] == [1, 2]
    assert all(v.status == "draft" for v in _versions(db))


def test_store_without_valid_claims_persists_nothing(db):
    empty = _result(claims=[])
    empty["verdict"] = None
    assert store_team_verdict(db, _company(db), empty, workflow_run_id=42) is None
    assert _versions(db) == []
    dropped_only = _result(
        claims=[{"text": "Cifra sin fuente", "numbers": [], "citations": [], "reason": "uncited"}],
    )
    dropped_only["verdict"] = None
    assert store_team_verdict(db, _company(db), dropped_only, workflow_run_id=42) is None
    assert _versions(db) == []


def test_store_judge_timeout_keeps_draft_without_verdict(db):
    result = _result(verdict={"label": "neutral", "rationale": "", "source": "timeout"})
    thesis = store_team_verdict(db, _company(db), result, workflow_run_id=42)
    assert thesis is not None and thesis.status == "draft"
    assert "no llegó a tiempo" in thesis.thesis_markdown
    section = db.scalar(
        select(ThesisSection).where(
            ThesisSection.thesis_version_id == thesis.id,
            ThesisSection.section_key == EXPERT_TEAM_SECTION_KEY,
        )
    )
    assert section is not None
    assert section.metadata_["judge_timed_out"] is True
    assert section.metadata_["verdict"]["source"] == "timeout"


def test_draft_stays_a_draft_until_a_human_approves(db):
    """El borrador es aprobable por el camino humano, pero nada de aquí lo publica."""
    thesis = store_team_verdict(db, _company(db), _result(), workflow_run_id=42)
    assert thesis is not None
    assert thesis.status in APPROVABLE_STATUSES
    assert thesis.status == "draft"
    db.refresh(thesis)
    assert thesis.status == "draft"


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


def test_route_run_persists_the_verdict_as_a_draft(monkeypatch, flag_on):
    init_db()
    _seed_route_company("XSTORE")
    fake = _FakeProvider()
    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *a, **k: fake)
    response = client.post("/api/workflows/ExpertTeamThesisWorkflow/run", json={"ticker": "xstore"})
    assert response.status_code == 200, response.text
    thesis_version_id = response.json()["thesis_version_id"]
    assert "expert_team.fundamental" in fake.tasks
    assert thesis_version_id is not None

    db = SessionLocal()
    try:
        thesis = db.get(ThesisVersion, thesis_version_id)
        assert thesis is not None
        assert thesis.status == "draft"
        assert thesis.rating == "watch"
        assert "dato leído" in thesis.thesis_markdown
        assert "No es consejo financiero" in thesis.thesis_markdown
        section = db.scalar(
            select(ThesisSection).where(
                ThesisSection.thesis_version_id == thesis.id,
                ThesisSection.section_key == EXPERT_TEAM_SECTION_KEY,
            )
        )
        assert section is not None
        assert section.metadata_["workflow_run_id"] == response.json()["run_id"]
        assert section.metadata_["validated_claims"] >= 1
    finally:
        db.close()


def test_route_run_without_valid_claims_persists_no_thesis(monkeypatch, flag_on):
    """Sin evidencia que citar no hay borrador: la corrida queda en workflow_runs y punto.

    Sin hechos la única evidencia que el equipo recoge es la salida de estado
    del motor de valoración (sin cifras), que el LLM FALSO sí cita; para que
    no haya ninguna evidencia hay que simular además el motor caído.
    """
    init_db()
    _seed_route_company("XNODATA", with_fact=False)
    fake = _FakeProvider()
    monkeypatch.setattr("app.llm.chat_provider.create_background_llm_provider", lambda *a, **k: fake)
    def _valuation_down(*args, **kwargs):
        raise RuntimeError("motor de valoración caído")

    monkeypatch.setattr(
        "app.services.valuation_service.ValuationService.value_company",
        _valuation_down,
    )
    response = client.post("/api/workflows/ExpertTeamThesisWorkflow/run", json={"ticker": "xnodata"})
    assert response.status_code == 200, response.text
    assert response.json()["thesis_version_id"] is None
    db = SessionLocal()
    try:
        company = db.scalar(select(Company).where(Company.ticker == "XNODATA"))
        assert company is not None
        assert db.scalars(select(ThesisVersion).where(ThesisVersion.company_id == company.id)).all() == []
    finally:
        db.close()


def test_store_claim_without_citations_never_persists_even_without_reason(db):
    # Regresion r31: bastaba no traer reason para que una afirmacion sin
    # citas entrara en el borrador («solo cita verificada» era fail-open).
    uncited_no_reason = _result(
        claims=[{"text": "Ingresos 999 mil millones", "numbers": [999.0], "citations": []}],
    )
    uncited_no_reason["verdict"] = None
    assert store_team_verdict(db, _company(db), uncited_no_reason, workflow_run_id=42) is None
    assert _versions(db) == []

    # Mezcla: la citada persiste, la no citada queda como descartada uncited.
    mixed = _result(
        claims=[
            {"text": "Ingresos 245 mil millones", "numbers": [245.0], "citations": ["ev-1"]},
            {"text": "Margen inventado del 99%", "numbers": [99.0], "citations": []},
        ],
    )
    thesis = store_team_verdict(db, _company(db), mixed, workflow_run_id=43)
    assert thesis is not None and thesis.status == "draft"
    assert "Margen inventado" not in thesis.thesis_markdown
    section = db.scalar(
        select(ThesisSection).where(
            ThesisSection.thesis_version_id == thesis.id,
            ThesisSection.section_key == EXPERT_TEAM_SECTION_KEY,
        )
    )
    assert section is not None
    assert section.metadata_["validated_claims"] == 1
    assert section.metadata_["dropped_claims"] == 1

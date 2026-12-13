"""Cerebro: enrutamiento y procedencia por periodo con dos expertos, sin proveedores reales."""

import asyncio
import json
from datetime import date

import pytest
from sqlalchemy import delete, select

from app.llm import LLMResponse, Message, Usage
from app.models.entities import Company, FinancialFact, RiskEvent
from app.services.expert_team import Claim, EvidenceLedger, ExpertSpec
from app.services.expert_team import chat as team_chat
from app.services.expert_team.citations import citation_validator
from tests.test_expert_team_chat import _ask
from tests.test_expert_team_chat import db as db
from tests.test_expert_team_chat import flag_on as flag_on
from tests.test_expert_team_chat import synthesis_calls as synthesis_calls

QUESTION = "¿Qué riesgo y qué ingresos tiene CHAT en el ejercicio fiscal 2025?"


class _Provider:
    name = "fixture"

    def __init__(self):
        self.calls = []

    async def complete(self, request):
        task = request.metadata["expert_team_task"]
        self.calls.append((task, request.max_tokens))
        if task == "expert_team.judge":
            body = "VEREDICTO: neutral | Los ingresos de FY2024 no compensan el riesgo."
        else:
            evidence = json.loads(request.messages[-1].content)["evidence"]
            fundamental = task == "expert_team.fundamental"
            table = "financial_facts" if fundamental else "risk_events"
            key = next(row["id"] for row in evidence if row["source"]["table"] == table)
            claims = [{"text": "Presión sobre la deuda", "citations": [key]}]
            if fundamental:
                claims = [
                    {"text": "Ingresos FY2025: 130", "numbers": [130], "citations": [key]},
                    {"text": "Ingresos FY2024: 130", "numbers": [130], "citations": [key]},
                    {"text": "Ingresos en 2026: 130", "numbers": [130], "citations": [key]},
                    {"text": "Atribución inexistente", "citations": ["ev-99999"]},
                ]
            body = json.dumps({
                "summary": "Ingresos en FY2024: 130" if fundamental else "",
                "stance": "positive" if fundamental else "negative", "claims": claims,
            })
        return LLMResponse(message=Message("assistant", body), usage=Usage(), model="fixture", provider="fixture")


def test_company_chat_rejects_misdated_claim_summary_and_verdict_without_reasking(
    db, flag_on, synthesis_calls,
):
    company = db.scalar(select(Company).where(Company.ticker == "CHAT"))
    db.add(RiskEvent(tenant_id=1, company_id=company.id, severity="high", event_type="debt",
                     message="Presión sobre la deuda"))
    db.commit()
    provider = _Provider()
    response = _ask(db, QUESTION, provider, ticker=None)
    assert response.model == "expert_team" and not synthesis_calls
    assert {s["table"] for s in response.sources} == {"financial_facts", "risk_events"}
    assert len(response.sources) == 2
    assert {c for s in response.sections for c in s.citations} == {src["id"] for src in response.sources}
    assert "Ingresos FY2025: 130" in response.answer and "Presión sobre la deuda" in response.answer
    assert "Choques entre expertos" in response.answer
    assert "FY2024" not in response.answer and "2026" not in response.answer
    assert "Atribución inexistente" not in response.answer
    trace = response.llm_trace["expert_team"]
    assert set(trace["plan"]) == {"fundamental", "risk"} and trace["dropped"] == 3
    assert trace["conflicts"] == 1 and trace["judge"] == "judge"
    assert sorted(task for task, _ in provider.calls) == [
        "expert_team.fundamental", "expert_team.judge", "expert_team.risk",
    ]


def test_no_company_evidence_means_no_team_answer_or_provider_call(db):
    db.execute(delete(FinancialFact))
    db.commit()
    provider = _Provider()
    assert asyncio.run(team_chat.answer_with_team(db, QUESTION, "CHAT", provider)) is None
    assert provider.calls == []


def _check(text, *sources):
    ledger = EvidenceLedger()
    spec = ExpertSpec(name="fundamental", prompt_name="expert_fundamental", tools=("financial_facts",))
    ids = tuple(ledger.add(expert="fundamental", tool="financial_facts", source=source,
                           data={"values": {"revenue": value}}).id for source, value in sources)
    return citation_validator()(Claim(text=text, citations=ids), ledger, spec)


@pytest.mark.parametrize(("text", "supported"), [
    ("Ingresos FY2025: 130", True), ("Ingresos en 2025: 130", True),
    ("Ingresos FY2024: 130", False), ("Ingresos en 2026: 130", False),
    ("Ingresos del ejercicio fiscal 2024: 130", False), ("Revenue in fiscal year 2026: 130", False),
    ("Ingresos Q1 2025: 130", False), ("Ingresos CY2025: 130", False),
    ("Ingresos en FY2024–FY2025: 130", False), ("Ingresos en 2025–2026: 130", False),
    ("Ingresos 130,3", True), ("Ingresos 77777", False), ("Ingresos 77778", False),
    ("Ingresos de FY2025: 2025 USD", False),
])
def test_periods_are_not_rounded_and_ids_are_not_amounts(text, supported):
    source = {"period": "FY", "date": "2025", "id": 77777, "filing": "10-K:77778"}
    assert (not _check(text, (source, 130))) == supported


def test_missing_period_publication_date_and_copyright_are_not_fiscal_years():
    assert _check("Ingresos FY2025: 130", ({"date": "2025-03-01"}, 130))
    assert _check("Ingresos FY2025: 130", ({"filing": "SEC:2025", "source": "©2025"}, 130))
    assert _check("Ingresos FY2025: 2025", ({}, 2025))
    assert _check("Ingresos FY2025: 130", ({"period": "FY2024", "date": "2025-03-01"}, 130))


def test_quarter_is_bound_to_the_same_year_and_table_columns_to_their_own_sources(monkeypatch):
    prior = ({"period": "FY2024"}, 90)
    current = ({"period": "FY2025"}, 130)
    q1 = ({"period": "Q1", "date": "2025"}, 110)
    assert not _check("Ingresos Q1 2025: 110", q1)
    assert _check("Ingresos Q2 2025: 110", q1)
    assert _check("Ingresos Q1 2024: 110", q1, prior)
    assert _check("Ingresos FY2025: 90", prior, current)
    table = "| Dato | FY2024 | FY2025 |\n| --- | ---: | ---: |\n| Ingresos | "
    assert not _check(table + "90 | 130 |", prior, current)
    assert _check(table + "130 | 90 |", prior, current)
    monkeypatch.setattr("app.core.local_date.local_today", lambda: date(2026, 9, 15))
    assert _check("Ingresos de este año: 130", current)


@pytest.mark.parametrize(("claim", "correct"), [
    ("Ingresos FY2024–FY2025: 130", True), ("Ingresos FY2024–26: 130", False),
    ("Ingresos 2024–2026: 130", False), ("Ingresos 2025Q1: 130", False),
    ("Ingresos 1T 2025: 130", False), ("Ingresos en 2025: 90", False),
    ("Ingresos en 2025: 130", True), ("Ingresos 2025 USD", False),
])
def test_range_requires_backing_for_every_period_and_not_a_date_as_an_amount(claim, correct):
    assert (not _check(claim, ({"period": "FY2024"}, 90), ({"period": "FY2025"}, 130))) == correct


def test_identifiers_in_data_and_unlisted_citations_are_not_financial_observations():
    ledger = EvidenceLedger()
    spec = ExpertSpec(name="fundamental", prompt_name="expert_fundamental", tools=("financial_facts",))
    ev = ledger.add(expert="fundamental", tool="financial_facts",
                    source={"period": "FY2025"}, data={"source_fact_ids": [98765], "revenue": 130})
    for text in ("Ingresos 98765", "Ingresos 98766", "Ingresos 130 según ev-99999"):
        assert citation_validator()(Claim(text=text, citations=(ev.id,)), ledger, spec)


def test_matching_calendar_and_quarter_for_different_years_cannot_be_combined():
    assert not _check("Ingresos CY2024: 90", ({"period": "CY2024"}, 90))
    assert _check("Ingresos FY2024: 90", ({"period": "CY2024"}, 90))
    assert _check("Ingresos Q1–Q2 2025: 130", ({"period": "Q1 2024"}, 90), ({"period": "Q2 2025"}, 130))
    assert not _check("Ingresos Q1–Q2 2025: 130", ({"period": "Q1 2025"}, 90), ({"period": "Q2 2025"}, 130))


def test_summary_cannot_use_an_old_source_missing_from_the_final_citations(db):
    company = db.scalar(select(Company).where(Company.ticker == "CHAT"))
    db.add(FinancialFact(tenant_id=1, company_id=company.id, metric="revenue", value=130, unit="USD",
                         period="FY2024", fiscal_year=2024, source_type="filing"))
    db.commit()
    response = asyncio.run(team_chat.answer_with_team(db, QUESTION, "CHAT", _Provider()))
    assert response and "Ingresos FY2025: 130" in response.answer
    assert "FY2024" not in response.answer
    assert [s["period"] for s in response.sources] == ["FY2025"]


def test_exact_date_is_not_tied_to_approximate_numbers():
    source = ({"date": "2025-10-20"}, 130)
    assert not _check("Ingresos del 20 de octubre de 2025: 130", source)
    assert _check("Ingresos del 20 de noviembre de 2025: 130", source)
    assert _check("Ingresos del 2025-10-21: 130", source)
    assert _check("Ingresos del 2025-10-20: 2025 USD", source)

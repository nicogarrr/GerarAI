"""Synthetic audit of metric/period/amount commitments in Cerebro."""
from __future__ import annotations

import json
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.llm import LLMResponse, Message, Usage
from app.models.entities import Company, FinancialFact, RiskEvent
from app.services.expert_team import Claim, EvidenceLedger, ExpertSpec
from app.services.expert_team.citations import citation_validator
from tests.test_expert_team_chat import _ask
from tests.test_expert_team_chat import db as db
from tests.test_expert_team_chat import flag_on as flag_on
from tests.test_expert_team_chat import synthesis_calls as synthesis_calls

FACTS = {
    2024: {"revenue": 100_000_000, "net_income": -12_000_000, "net_debt": 130_000_000,
           "gross_margin": 0.25, "eps_diluted": -1.05},
    2025: {"revenue": 130_000_000, "net_income": 20_000_000, "net_debt": 100_000_000,
           "gross_margin": 0.30, "eps_diluted": 1.05},
}
UNITS = {"revenue": "USD", "net_income": "USD", "net_debt": "USD",
         "gross_margin": "decimal", "eps_diluted": "USD/share"}
SPEC = ExpertSpec("fundamental", "expert_fundamental", ("financial_facts",))
GOOD = "Ingresos FY2024: 100 millones de USD; ingresos FY2025: 130 millones de USD"
BAD = "Ingresos FY2024: 130 millones de USD; ingresos FY2025: 100 millones de USD"


def _reason(text: str, *, metric: str | None = None) -> str:
    ledger = EvidenceLedger()
    ids = tuple(
        ledger.add(expert="fundamental", tool="financial_facts",
                   source={"table": "financial_facts", "period": "FY", "date": str(year)},
                   data={"ticker": "CHAT", "values": values, "units": UNITS}).id
        for year, values in FACTS.items()
    )
    return citation_validator()(Claim(text=text, metric=metric, citations=ids), ledger, SPEC)


@pytest.mark.parametrize("text", [
    "Ingresos FY2025: 130 millones USD",
    "Los ingresos en FY2025 fueron de 130,2 millones de dólares",
    "Revenue in FY2025 was $130 million",
    "Revenue FY2025: 130,000,000 USD",
    "Ingresos FY2025: 130.000.000 USD",
    "Beneficio neto FY2024: −12 millones USD",
    "Pérdidas netas FY2024: 12 millones USD",
    "Net income FY2024: ($12 million)",
    "Gross margin in FY2024: 25%",
    "El margen bruto FY2024 cerró en el 25 por ciento",
    "El margen bruto FY2024 se situó en 25%",
    "BPA diluido FY2024: -1,05 USD por acción",
    GOOD,
    "Ingresos de 100 millones USD en FY2024 y 130 millones de USD en FY2025",
    "| Dato | FY2024 | FY2025 |\n| --- | --- | --- |\n| Ingresos | 100 millones USD | 130 millones USD |",
])
def test_valid_reported_observations_still_show(text):
    assert not _reason(text)


@pytest.mark.parametrize("text", [
    "Ingresos FY2025: 20 millones USD",
    "Ingresos FY2025: 0 USD",
    "Revenue FY2025: $20 million",
    "Ingresos FY2025: 130 millones de EUR",
    "Ingresos FY2025: 130 mil USD",
    "Revenue FY2025: $130",
    "Beneficio neto FY2024: +12 millones USD",
    "Net income FY2024: $12 million",
    "Pérdidas netas FY2025: 20 millones USD",
    "Gross margin in FY2024: 25 USD",
    "El margen bruto en FY2024 creció un 25%",
    "El margen bruto en FY2024 se redujo en 25%",
    "Gross margin in FY2024 fell by 25%",
    "Revenue in FY2024: 25%",
    "BPA diluido FY2024: +1,05 USD por acción",
    "BPA diluido FY2024: -1,05 EUR por acción",
    BAD,
    "Ingresos de 130 millones USD en FY2024 y 100 millones de USD en FY2025",
    "Los ingresos en FY2024–FY2025 fueron 130 millones de USD",
    "| Dato | FY2024 | FY2025 |\n| --- | --- | --- |\n| Ingresos | 130 millones USD | 100 millones USD |",
])
def test_does_not_borrow_amounts_between_metrics_periods_units_or_signs(text):
    assert _reason(text) == "financial_observation_mismatch"


def test_model_metric_cannot_borrow_a_different_amount_or_override_plain_words():
    assert not _reason("En FY2025 fueron 130 millones USD", metric="revenue")
    assert _reason("En FY2025 fueron 20 millones USD", metric="revenue") == "financial_observation_mismatch"
    assert _reason("Ingresos FY2025: 20 millones USD", metric="net_income") == "financial_observation_mismatch"


def test_quarter_is_not_the_annual_total_even_if_the_year_matches():
    ledger = EvidenceLedger()
    ev = ledger.add(expert="fundamental", tool="financial_facts",
                    source={"table": "financial_facts", "period": "Q1", "date": "2025"},
                    data={"values": {"revenue": 130_000_000}, "units": UNITS})
    validate = citation_validator()
    assert not validate(Claim(text="Ingresos Q1 2025: 130 millones USD", citations=(ev.id,)), ledger, SPEC)
    assert validate(Claim(text="Ingresos en 2025: 130 millones USD", citations=(ev.id,)), ledger, SPEC) == (
        "financial_observation_mismatch"
    )


class _FixtureProvider:
    name = "fixture"

    def __init__(self) -> None:
        self.tasks: list[str] = []

    async def complete(self, request):
        task = request.metadata["expert_team_task"]
        self.tasks.append(task)
        evidence = json.loads(request.messages[-1].content)["evidence"]
        if task.endswith(".fundamental"):
            ids = [row["id"] for row in evidence if row["source"]["table"] == "financial_facts"]
            body = {"summary": BAD, "stance": "neutral", "claims": [
                {"text": text, "citations": ids} for text in (
                    GOOD, BAD, "Ingresos FY2025: 20 millones USD", "Ingresos FY2025: 130 millones EUR",
                    "Net income FY2024: $12 million",
                )
            ]}
        else:
            body = {"summary": "", "stance": "neutral", "claims": [
                {"text": "Presión sobre la deuda", "citations": [row["id"]]}
                for row in evidence if row["source"]["table"] == "risk_events"
            ]}
        return LLMResponse(message=Message("assistant", json.dumps(body)), usage=Usage(),
                           model="fixture", provider="fixture")


def test_cerebro_company_question_does_not_render_misattributed_figures(db, flag_on, synthesis_calls):
    company = db.scalar(select(Company).where(Company.ticker == "CHAT"))
    db.execute(delete(FinancialFact))
    for year, values in FACTS.items():
        for metric, value in values.items():
            db.add(FinancialFact(
                tenant_id=1, company_id=company.id, metric=metric, value=Decimal(str(value)), unit=UNITS[metric],
                period=f"FY{year}", fiscal_year=year, source_type="SEC",
            ))
    db.add(RiskEvent(tenant_id=1, company_id=company.id, severity="high", event_type="debt",
                     message="Presión sobre la deuda"))
    db.commit()

    provider = _FixtureProvider()
    response = _ask(db, "¿Qué riesgo y qué ingresos tiene CHAT?", provider, ticker=None)

    assert response.model == "expert_team" and not synthesis_calls
    assert GOOD in response.answer
    assert "Presión sobre la deuda" in response.answer
    assert {source["period"] for source in response.sources if source["table"] == "financial_facts"} == {
        "FY2024", "FY2025",
    }
    assert BAD not in response.answer
    assert "20 millones USD" not in response.answer and "millones EUR" not in response.answer
    assert "Net income" not in response.answer
    assert response.llm_trace["expert_team"]["dropped"] == 4
    assert sorted(provider.tasks) == ["expert_team.fundamental", "expert_team.risk"]

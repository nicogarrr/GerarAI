"""The judge may only explain its rating with the claims it actually received."""
from __future__ import annotations

import asyncio
import json

import pytest
from sqlalchemy import select

from app.llm import LLMProvider, LLMResponse, Message, Usage
from app.models.entities import Company, RiskEvent
from app.services.chat_service import ChatService
from app.services.expert_team import ExpertSpec, ExpertTeam, RunContext, ToolOutput, ToolSpec, chat
from app.services.expert_team.citations import citation_validator
from tests.test_expert_team_chat import db as db
from tests.test_expert_team_chat import flag_on as flag_on
from tests.test_expert_team_chat import synthesis_calls as synthesis_calls

CLAIMS = {
    "fundamental": [
        ("FY2025", "Ingresos FY2025: 130 millones de USD"),
        ("FY2025", "Beneficio neto FY2025: 20 millones de USD"),
        ("FY2025", "El margen bruto se redujo un 12% en FY2025"),
    ],
    "risk": [
        ("FY2024", "Ingresos FY2024: 100 millones de USD"),
        ("FY2024", "Pérdida neta FY2024: 12 millones de USD"),
    ],
    "neutral": [("FY2025", "Beneficio neto FY2025: 130 millones de USD")],
}


def _team(rationale: str, label: str = "bullish"):
    def facts(expert: str):
        return [
            ToolOutput(source={"period": period, "table": "fixtures"},
                       data={"quote": proof})
            for period, proof in CLAIMS[expert]
        ]

    requests = []

    async def reason(_system, user, _max_tokens, task):
        requests.append((task, user))
        if task == "expert_team.judge":
            return f"VEREDICTO: {label} | {rationale}"
        name = task.rsplit(".", 1)[-1]
        evidence = json.loads(user)["evidence"]
        claims = [{"text": ev["data"]["quote"], "citations": [ev["id"]]} for ev in evidence]
        if name == "fundamental":
            # Stored for diagnosis, but NOT evidence sent to the judge.
            claims.append({"text": "El beneficio neto fue de 999", "citations": [evidence[0]["id"]]})
        return json.dumps({"summary": "", "claims": claims, "stance": {
            "fundamental": "positive", "risk": "negative", "neutral": "neutral",
        }[name]})

    tools = {name: ToolSpec(name, lambda ctx, name=name: facts(name)) for name in CLAIMS}
    specs = [ExpertSpec(name, "expert_fundamental", (name,)) for name in CLAIMS]
    result = asyncio.run(ExpertTeam(specs, tools, reason, validator=citation_validator(mode="mark")).run(
        RunContext(tenant_id=1, ticker="9876"),
    ))
    judges = [user for task, user in requests if task == "expert_team.judge"]
    assert len(requests) == 4 and len(judges) == 1
    assert "999" not in judges[0] and CLAIMS["neutral"][0][1] not in judges[0]
    assert result.verdict is not None
    return result


@pytest.mark.parametrize("text", [
    "Los ingresos FY2025 fueron de 130 millones de USD y el beneficio neto de 20 millones de USD.",
    "La pérdida neta FY2024 fue de 12 millones de USD.",
    "El margen bruto cayó un 12% en FY2025.",
    "La debilidad del margen merece atención.",
    "FY2025 revenue was 130 million USD.",
])
def test_judge_keeps_paraphrases_of_accepted_claims(text):
    result = _team(text)
    assert result.verdict == {"label": "positive", "rationale": text, "source": "judge"}
    response = chat.render(result, "es")
    assert response is not None and text in response.answer


@pytest.mark.parametrize("text", [
    "El beneficio neto FY2025 fue de 130 millones de USD.",
    "El beneficio neto FY2024 fue de +12 millones de USD.",
    "Los ingresos FY2024 fueron de 130 millones de USD.",
    "El margen bruto creció un 12% en FY2025.",
    "Los ingresos FY2025 fueron de 130 millones de EUR.",
    "El beneficio neto fue de 999.",
    "Los ingresos fueron de 9876.",
    "Net income was 130 million USD in FY2025.",
])
def test_judge_discards_only_unsupported_rationale_not_the_verdict(text):
    result = _team(text, label="bearish")
    assert result.verdict == {"label": "negative", "rationale": "", "source": "judge"}
    for language, explanation in (
        ("es", "No se pudo contrastar la justificación con las afirmaciones citadas."),
        ("en", "The rationale could not be verified against the cited claims."),
    ):
        response = chat.render(result, language)
        assert response is not None and text not in response.answer
        assert explanation in response.answer
        assert response.llm_trace["expert_team"]["judge"] == "judge"
        assert any(section.key == "conclusion" for section in response.sections)


class _Provider(LLMProvider):
    name = "fixture"

    def __init__(self) -> None:
        self.tasks: list[str] = []
        self.reason = "El beneficio neto FY2025 fue de 130 USD."

    async def complete(self, request):
        task = request.metadata["expert_team_task"]
        self.tasks.append(task)
        if task == "expert_team.judge":
            text = f"VEREDICTO: bullish | {self.reason}"
        else:
            evidence = json.loads(request.messages[-1].content)["evidence"]
            tool = "financial_facts" if task == "expert_team.fundamental" else "risk_events"
            key = next(row["id"] for row in evidence if row["source"]["table"] == tool)
            claims = (
                ["Ingresos FY2025: 130 USD", "Beneficio neto FY2025: 20 USD"] if tool == "financial_facts"
                else ["Presión sobre la deuda"]
            )
            text = json.dumps({"summary": "", "stance": "positive" if tool == "financial_facts" else "negative",
                               "claims": [{"text": claim, "citations": [key]} for claim in claims]})
        return LLMResponse(message=Message("assistant", text), usage=Usage(), model="fixture", provider="fixture")


def test_cerebro_preserves_the_verdict_and_sources_but_marks_unverified_rationale(db, flag_on, synthesis_calls):
    company = db.scalar(select(Company).where(Company.ticker == "CHAT"))
    db.add(RiskEvent(tenant_id=1, company_id=company.id, severity="high", event_type="debt",
                     message="Presión sobre la deuda"))
    db.commit()

    provider = _Provider()
    response = asyncio.run(ChatService(provider).answer(
        db, "¿Qué riesgo y qué ingresos tiene CHAT?", "portfolio", None, use_jev=False,
    ))

    assert response.model == "expert_team" and not synthesis_calls
    assert "Veredicto del juez: a favor." in response.answer
    assert provider.reason not in response.answer
    assert "No se pudo contrastar" in response.answer
    assert "Beneficio neto FY2025: 20 USD" in response.answer
    assert "Ingresos FY2025: 130 USD" in response.answer
    assert {src["table"] for src in response.sources} == {"risk_events", "financial_facts"}
    assert sorted(provider.tasks) == ["expert_team.fundamental", "expert_team.judge", "expert_team.risk"]

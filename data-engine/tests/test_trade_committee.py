"""Tests hermeticos del comité de 21 agentes que debate una operación.

Sin red: el provider LLM se sustituye por dobles en memoria.
"""

import asyncio
import json
from decimal import Decimal

from app.llm.base import LLMProvider
from app.llm.contracts import LLMRequest, LLMResponse, Message, Usage
from app.llm.routing import TaskModelRouter
from app.services.trade_committee import (
    CommitteeAgent,
    TradeFacts,
    agent_roster,
    debate_trade,
    decide,
    deterministic_vote,
    parse_votes,
    tally,
    validate_roster,
    voters,
)


class ScriptedVotesProvider(LLMProvider):
    """Devuelve un voto por agente pedido, leído del propio payload."""

    name = "scripted-committee-provider"

    def __init__(self, stance: str = "favor"):
        super().__init__(
            model_router=TaskModelRouter(default_model="test-model"),
            timeout_seconds=1,
            max_retries=0,
        )
        self.stance = stance
        self.calls = 0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        user = json.loads(request.messages[-1].content)
        if "agentes" in user:
            votes = [
                {"agente": a["agente"], "postura": self.stance, "confianza": 0.7, "razon": "Argumento del agente."}
                for a in user["agentes"]
            ]
            text = json.dumps({"votos": votes}, ensure_ascii=False)
        else:
            text = "El comité decide tomar la operación por el caso del fundamental y del riesgo."
        return LLMResponse(
            message=Message("assistant", text),
            usage=Usage(10, 10, 20),
            model="test-model",
            provider=self.name,
            request_id="test-request",
        )


class FailingProvider(LLMProvider):
    name = "failing-committee-provider"

    def __init__(self):
        super().__init__(
            model_router=TaskModelRouter(default_model="test-model"),
            timeout_seconds=1,
            max_retries=0,
        )

    async def complete(self, request: LLMRequest) -> LLMResponse:
        raise RuntimeError("LLM caido (simulado)")


def good_facts() -> TradeFacts:
    return TradeFacts(
        ticker="EXEL",
        direction="long",
        horizon="short",
        entry=Decimal("100"),
        stop=Decimal("96"),
        target=Decimal("110"),
        conviction=Decimal("0.70"),
        thesis_excerpt="Tesis vigente: el catalizador comercial sigue en pie.",
        quote=Decimal("100.4"),
        quote_age_h=2.0,
        portfolio_weight_pct=5.0,
        dca_level=3.0,
        news_materiality=1,
        analyst_gap_pct=20.0,
        earnings_in_days=30,
        beta=1.0,
        tax_pct=15.0,
        dividend_yield_pct=2.5,
        sector_rel_pct=2.0,
    )


def bad_facts() -> TradeFacts:
    return TradeFacts(
        ticker="EXEL",
        direction="long",
        horizon="short",
        entry=Decimal("100"),
        stop=Decimal("88"),
        target=Decimal("101"),
        conviction=Decimal("0.30"),
        quote=Decimal("100"),
        quote_age_h=30.0,
        portfolio_weight_pct=30.0,
        dca_level=1.0,
        news_materiality=4,
        analyst_gap_pct=-20.0,
        earnings_in_days=2,
        beta=2.0,
        tax_pct=25.0,
        sector_rel_pct=-3.0,
    )


def bare_facts() -> TradeFacts:
    return TradeFacts(
        ticker="EXEL",
        direction="long",
        horizon="short",
        entry=Decimal("100"),
        stop=Decimal("94"),
        target=Decimal("106"),
        conviction=Decimal("0.50"),
    )


def test_roster_contract():
    validate_roster()
    roster = agent_roster()
    assert len(roster) == 21
    assert len(voters()) == 20
    assert roster[-1].name == "juez"
    assert roster[-1].kind == "judge"


def test_good_trade_is_taken():
    votes = [deterministic_vote(a, good_facts()) for a in voters()]
    counts = tally(votes)
    assert counts["deciding"] >= 10
    assert decide(votes)[0] == "tomar"


def test_bad_trade_is_rejected_with_veto():
    votes = [deterministic_vote(a, bad_facts()) for a in voters()]
    decision, reason = decide(votes)
    assert decision == "no_tomar"
    assert "Veto" in reason


def test_without_data_the_committee_waits():
    votes = [deterministic_vote(a, bare_facts()) for a in voters()]
    decision, reason = decide(votes)
    assert decision == "esperar"
    assert "quórum" in reason


def test_agent_without_data_abstains_and_says_so():
    agent = next(a for a in voters() if a.name == "macro")
    vote = deterministic_vote(agent, good_facts())
    assert vote.stance == "abstencion"
    assert "Sin datos" in vote.reason


def test_parse_votes_drops_unknown_names_and_bad_stances():
    expected = [CommitteeAgent("riesgo", "Riesgo", "Risk", "m"), CommitteeAgent("tesis", "Tesis", "Thesis", "m")]
    raw = {
        "votos": [
            {"agente": "riesgo", "postura": "favor", "razon": "Stop a 4 %."},
            {"agente": "inventado", "postura": "favor", "razon": "No existe."},
            {"agente": "tesis", "postura": "quizas", "razon": "Postura rara."},
            {"agente": "tesis", "postura": "contra", "razon": "Sin tesis vigente."},
        ]
    }
    parsed = parse_votes(raw, expected)
    assert set(parsed) == {"riesgo", "tesis"}
    assert parsed["tesis"].stance == "contra"


def test_debate_uses_llm_votes_and_keeps_the_code_decision():
    provider = ScriptedVotesProvider(stance="favor")
    result = asyncio.run(debate_trade(good_facts(), provider=provider))
    assert result["agents"] == 20
    assert len(result["votes"]) == 20
    assert all(v["source"] == "llm" for v in result["votes"])
    assert result["decision"] == "tomar"
    assert result["llm_calls"] == 4  # 3 lotes de votos + juez
    assert result["degraded"] is False
    assert "tomar" in result["acta"]


def test_debate_degrades_to_deterministic_without_llm():
    provider = FailingProvider()
    result = asyncio.run(debate_trade(good_facts(), provider=provider))
    assert result["agents"] == 20
    assert len(result["votes"]) == 20
    assert all(v["source"] == "determinista" for v in result["votes"])
    assert result["degraded"] is True
    assert result["llm_calls"] == 0
    assert result["decision"] in {"tomar", "no_tomar", "esperar"}
    assert result["acta"]

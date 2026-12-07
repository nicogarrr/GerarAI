"""Una respuesta del modelo cortada por el límite de salida (finish_reason=length) no se muestra.

Medido el 7-dic-2026 con el LLM real: 5 de 6 respuestas llegaron a 500 tokens y salieron cortadas
a mitad de frase. Ahora: presupuesto mayor, UN reintento si se corta y, si sigue cortada,
respuesta determinista con motivo visible «truncated».
"""
import asyncio

import pytest

from app.llm import LLMResponse, Message, Usage
from app.services import personal_answer, user_context
from app.services.chat_service import ChatService
from tests.cerebro_seed import fake_dca_reader, seeded_session

FULL = "Tu aportación mensual es 300,00 EUR."
CUT = "Según tu plan, la aportación mensual es 300,00 EUR y la asignación"


class Scripted:
    name = "scripted"

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        text, finish = self.replies[min(len(self.requests), len(self.replies)) - 1]
        return LLMResponse(message=Message("assistant", text), usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15),
                           model="m", provider="scripted", finish_reason=finish)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(user_context, "default_dca_reader", fake_dca_reader)
    s = seeded_session()
    yield s
    s.close()


def _ask(db, provider):
    return asyncio.run(ChatService(provider=provider).answer(db, "¿dónde conviene aportar este mes?", "portfolio", None))


def test_budget_is_larger_than_the_500_that_truncated_answers():
    assert personal_answer.PERSONAL_MAX_TOKENS[0] >= 1500
    assert personal_answer.PERSONAL_MAX_TOKENS[1] > personal_answer.PERSONAL_MAX_TOKENS[0]


def test_complete_answer_is_one_call_with_the_first_budget(db):
    p = Scripted([(FULL, "stop")])
    r = _ask(db, p)
    assert len(p.requests) == 1 and p.requests[0].max_tokens == personal_answer.PERSONAL_MAX_TOKENS[0]
    assert r.llm_trace["provider_calls"] == 1 and r.llm_trace["grounding"] == "ok"


def test_cut_answer_is_retried_once_with_more_budget(db):
    p = Scripted([(CUT, "length"), (FULL, "stop")])
    r = _ask(db, p)
    assert [q.max_tokens for q in p.requests] == list(personal_answer.PERSONAL_MAX_TOKENS)
    assert r.answer.startswith("Tu aportación mensual es 300,00 EUR.")
    assert r.llm_trace["provider_calls"] == 2


def test_answer_still_cut_after_retry_is_never_shown(db):
    p = Scripted([(CUT, "length"), (CUT, "length")])
    r = _ask(db, p)
    assert len(p.requests) == 2
    assert not r.answer.startswith("Según tu plan, la aportación mensual es 300,00 EUR y la asignación")
    assert r.llm_trace["fallback_reason"] == "truncated" and r.llm_trace["provider_calls"] == 2
    assert r.model == "deterministic"


def test_no_third_call(db):
    p = Scripted([(CUT, "length")])
    _ask(db, p)
    assert len(p.requests) == 2


def test_other_finish_reasons_do_not_retry(db):
    p = Scripted([(FULL, "end_turn")])
    _ask(db, p)
    assert len(p.requests) == 1


def test_ungrounded_after_retry_counts_both_calls(db):
    p = Scripted([(CUT, "length"), ("Tu aportación es 777,77 EUR.", "stop")])
    r = _ask(db, p)
    assert r.llm_trace["fallback_reason"] == "ungrounded" and r.llm_trace["provider_calls"] == 2

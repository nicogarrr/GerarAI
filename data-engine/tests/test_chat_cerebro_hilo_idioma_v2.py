"""Regresión Cerebro 2026-12-21: hilo, idioma y fallback sin volcado.

Segunda pasada tras #10866: anáforas cortas («¿y eso?», «resúmelo»),
antecedente con cola, marcadores privados en inglés, fallback que no
vuelca el baseline interno ni fragmentos en otro idioma, riesgo de
recuperación sin códigos internos y noticias no materiales fuera.
"""
from datetime import UTC, datetime
from types import SimpleNamespace

from app.schemas import ChatResponse, ChatTurn
from app.services.chat_service import _news_headline_line
from app.services.chat_synthesis_service import (
    ChatSynthesisService,
    _history_for_prompt,
    is_followup_reference,
    is_private_portfolio_turn,
)


def test_anaforas_cortas_son_seguimiento():
    for question in ("¿Y eso?", "¿Por qué?", "Resúmelo", "Explícalo mejor",
                     "¿Qué quieres decir?", "¿Y los riesgos?", "Summarize it"):
        assert is_followup_reference(question), question
    # Pregunta larga con «eso» no es seguimiento.
    assert not is_followup_reference("¿Qué riesgos tiene eso para ASTS en 2027?")
    assert not is_followup_reference("¿Qué riesgos tiene ASTS?")


def test_antecedente_conserva_cola_con_riesgos():
    long_answer = "Inicio. " + ("relleno " * 200) + "Riesgos: concentración alta."
    history = [
        ChatTurn(role="user", content="¿Qué noticias hay?"),
        ChatTurn(role="assistant", content=long_answer),
    ]
    kept = _history_for_prompt(history)
    assert "Riesgos: concentración alta." in kept[-1]["content"]
    assert len(kept[-1]["content"]) <= 1210


def test_turno_privado_en_ingles_no_viaja_con_cifras():
    text = "Material news from your open positions: UBER, weight 12.5%."
    assert is_private_portfolio_turn(text)
    history = [ChatTurn(role="assistant", content=text)]
    assert _history_for_prompt(history) == []
    kept = _history_for_prompt(history, keep_private_topic=True)
    assert "UBER" in kept[0]["content"] and "12" not in kept[0]["content"]


def test_fallback_con_memoria_no_vuelca_baseline_interno():
    baseline = ChatResponse(
        answer="CONTEXTO\nMEMORIAS\n- Investment doctrine, not a company fact: blah",
        model="deterministic", prompt_version="t", confidence=0,
        sources=[{"type": "memory_item", "id": 1, "title": "Nota"}],
        proposed_actions=["Pregunta por un ticker"],
    )
    out = ChatSynthesisService._general_fallback(
        baseline, reason="provider_or_guard_failure",
        question="¿Qué opinas de la diversificación?",
    )
    assert "CONTEXTO" not in out.answer
    assert "Investment doctrine" not in out.answer
    assert out.sources == []


def test_fallback_doctrina_no_vuelca_fragmento_en_ingles():
    english = (
        "The riskiest thing in the investment world is the belief that there "
        "is no risk and that the market will always be there for you and for "
        "all of the people who have put their money in it over the years."
    )
    baseline = ChatResponse(
        answer="", model="deterministic", prompt_version="t", confidence=0,
        sources=[{"type": "knowledge_chunk", "id": 7, "title": "Memos",
                  "author": "Howard Marks", "text": english}],
    )
    out = ChatSynthesisService._general_fallback(
        baseline, reason="provider_or_guard_failure",
        question="¿Qué dice la carta de Howard Marks sobre el riesgo?",
    )
    assert "riskiest thing" not in out.answer
    assert out.sources == []


def test_riesgo_recuperacion_sin_codigos_internos():
    risk = ChatSynthesisService.retrieval_risk(["knowledge_rag_v2"])
    assert "knowledge_rag_v2" not in risk.detail


def test_titulares_solo_materiales_con_fecha():
    noise = SimpleNamespace(
        title="Bayport Uber driver dies in crash", date=datetime(2026, 12, 20, tzinfo=UTC),
        materiality_score=3, event_type="general_news", metadata_={},
    )
    undated = SimpleNamespace(
        title="Uber signs deal", date=None, materiality_score=9,
        event_type="contract", metadata_={},
    )
    assert _news_headline_line([noise, undated]) is None

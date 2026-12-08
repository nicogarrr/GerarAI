"""Veracidad del chat: confianza sin fuentes, destinos sin «\\» y dedup coherente (#7194)."""

import pytest
from pydantic import ValidationError

from app.schemas.api import ChatResponse, ProposedActionTarget
from app.services.chat_service import _dedupe_targets_by_label
from app.services.chat_synthesis_service import ChatSynthesisService


def _resp(sources):
    return ChatResponse(answer="x", sources=sources)


def test_baseline_confidence_is_zero_without_sources_not_an_invented_20_percent():
    assert ChatSynthesisService._baseline_confidence(_resp([])) == 0.0


def test_fallback_degradado_sin_fuentes_confianza_cero():
    """El degradado sin datos de la app no inventa un 20% de confianza (#7214)."""
    res = ChatSynthesisService._general_fallback(
        ChatResponse(answer="", sources=[]), reason="provider_down"
    )
    assert res.model == "fallback"
    assert res.sources == []
    assert res.confidence == 0.0


def test_abstain_ambito_financiero_sin_fuentes_confianza_cero():
    """La abstencion de ambito financiero (ordenes/cartera) va sin fuentes: 0.0."""
    import asyncio

    from tests.test_chat_general_es import StubProvider

    res = asyncio.run(
        ChatSynthesisService(StubProvider("texto")).synthesize_general(
            question="vendo mis acciones de ASTS",
            baseline=ChatResponse(answer="", sources=[]),
        )
    )
    assert res.model == "abstain"
    assert res.sources == []
    assert res.confidence == 0.0


def test_autor_pedido_sin_fragmento_propio_09_y_sin_fuentes():
    """Pedir "según Buffett" con doctrina de OTRO autor: no se atribuye
    (author_source_missing, 0.9, sin fuentes). Este guard es el que hace
    inalcanzable la rama mixed_portfolio sin doctrina eliminada en #7214."""
    import asyncio

    from tests.test_chat_general_es import StubProvider

    baseline = ChatResponse(answer="", sources=[{
        "type": "knowledge_chunk", "id": 7, "title": "Carta 2020",
        "author": "Numantia Patrimonio", "year": 2020, "page_number": 2,
        "text": "Fragmento de otro autor, no de Buffett.",
    }])
    res = asyncio.run(
        ChatSynthesisService(StubProvider("texto")).synthesize_general(
            question="¿qué dice Buffett del margen de seguridad?",
            baseline=baseline,
        )
    )
    assert res.model == "deterministic"
    assert res.prompt_version == "author-source-missing-v1"
    assert res.confidence == 0.9
    assert res.sources == []


def test_general_sin_fuentes_ni_doctrina_confianza_cero():
    """La ruta general con respuesta del modelo pero sin fuentes ni doctrina: 0.0."""
    import asyncio

    from tests.test_chat_general_es import StubProvider

    res = asyncio.run(
        ChatSynthesisService(StubProvider("Sin datos no afirmo cifras.")).synthesize_general(
            question="¿cómo va el mercado hoy?",
            baseline=ChatResponse(answer="", sources=[]),
        )
    )
    assert res.model == "stub-model", res.llm_trace
    assert res.sources == []
    assert res.confidence == 0.0


def test_baseline_confidence_with_sources_keeps_its_formula():
    assert ChatSynthesisService._baseline_confidence(_resp([{"type": "otra"}])) == pytest.approx(0.20)
    assert ChatSynthesisService._baseline_confidence(
        _resp([{"type": "financial_fact"}, {"type": "document_chunk"}])
    ) == pytest.approx(0.30)
    many = [{"type": "financial_fact"}] * 50
    assert ChatSynthesisService._baseline_confidence(_resp(many)) == 0.75


@pytest.mark.parametrize("href", ["/ok", "/a/b?x=1"])
def test_target_href_accepts_internal_paths(href):
    assert ProposedActionTarget(label="a", href=href).href == href


@pytest.mark.parametrize("href", ["/\\evil.com", "//evil.com", "/ x", "http://x", "x"])
def test_target_href_rejects_backslash_and_external(href):
    with pytest.raises(ValidationError):
        ProposedActionTarget(label="a", href=href)


def test_dedupe_targets_first_wins_and_keeps_order_like_the_actions():
    a1 = ProposedActionTarget(label="A", href="/1")
    b = ProposedActionTarget(label="B", href="/b")
    a2 = ProposedActionTarget(label="A", href="/2")
    out = _dedupe_targets_by_label([a1, b, a2])
    assert out == [a1, b]
    actions = list(dict.fromkeys(["A", "B", "A"]))
    assert [t.label for t in out] == actions
    assert _dedupe_targets_by_label([]) == []

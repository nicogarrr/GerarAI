"""ChatSynthesisService contracts: citation verification and honest fallback.

The LLM layer sits on top of a deterministic chat contract. The load-bearing
honesty rules: citations must point at sources that were actually retrieved,
grounded sections may not drop the citations the baseline carried, and any
failure must fall back to the deterministic answer - never to an
unverifiable LLM answer presented as grounded.
"""

import asyncio
import json

import pytest

from app.llm import LLMResponse, Message
from app.llm.contracts import Usage
from app.schemas import ChatResponse, SynthesisSection
from app.services.chat_synthesis_service import SECTION_ORDER, ChatSynthesisService


class StubProvider:
    name = "stub"

    def __init__(self, payload: dict | None = None, error: Exception | None = None):
        self.payload = payload
        self.error = error
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return LLMResponse(
            message=Message("assistant", json.dumps(self.payload)),
            usage=Usage(input_tokens=100, output_tokens=50, total_tokens=150),
            model="stub-model",
            provider="stub",
            request_id="req-1",
        )


def _baseline(with_facts: bool = True) -> ChatResponse:
    grounded = {"facts", "calculations"} if with_facts else set()
    sections = [
        SynthesisSection(
            key=key,
            body=f"baseline {key}",
            citations=["financial_fact:1"] if key in grounded else [],
        )
        for key in SECTION_ORDER
    ]
    sources = [{"type": "financial_fact", "id": 1}] if with_facts else []
    return ChatResponse(answer="baseline answer", sections=sections, sources=sources)


def _llm_payload(citations=None, drop_facts_citations: bool = False, skip_key: str | None = None):
    citations = ["financial_fact:1"] if citations is None else citations
    sections = []
    for key in SECTION_ORDER:
        if key == skip_key:
            continue
        section_citations = citations if key in {"facts", "calculations"} else []
        if drop_facts_citations and key == "facts":
            section_citations = []
        sections.append({"key": key, "body": f"llm {key}", "citations": section_citations})
    return {
        "sections": sections,
        "confidence": 0.8,
        "insufficient_data": False,
        "answer": "Respuesta natural en prosa, breve y en castellano.",
    }



def test_valid_synthesis_replaces_sections_and_records_trace():
    provider = StubProvider(payload=_llm_payload())
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker="AAA", baseline=_baseline()
    ))
    assert result.model == "stub-model"
    # A18: confianza derivada de evidencia verificada (1 hecho + 1 cita
    # distinta = 0,20+0,06+0,02), no el 0,8 declarado por el modelo.
    assert result.confidence == 0.28
    assert result.llm_trace["declared_confidence"] == 0.8
    assert result.llm_trace["confidence_source"] == "derived_from_verified_evidence"
    assert result.prompt_version
    assert result.answer == "Respuesta natural en prosa, breve y en castellano."
    assert "HECHO" not in result.answer
    assert result.llm_trace["json_validity"] is True
    assert result.llm_trace["citation_verification"] is True
    assert result.llm_trace["request_id"] == "req-1"



def test_unknown_citation_falls_back_to_deterministic():
    provider = StubProvider(payload=_llm_payload(citations=["financial_fact:999"]))
    baseline = _baseline()
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker="AAA", baseline=baseline
    ))
    assert result.model == "deterministic"
    assert result.llm_trace["fallback"] is True
    assert result.llm_trace["fallback_reason"] == "ValueError"
    assert result.llm_trace["citation_verification"] is False
    assert result.sections[0].body == "baseline facts"



def test_grounded_section_cannot_drop_baseline_citations():
    provider = StubProvider(payload=_llm_payload(drop_facts_citations=True))
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker="AAA", baseline=_baseline()
    ))
    assert result.model == "deterministic"
    assert result.llm_trace["fallback_reason"] == "ValueError"



def test_missing_contract_section_falls_back():
    provider = StubProvider(payload=_llm_payload(skip_key="contradictions"))
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker="AAA", baseline=_baseline()
    ))
    assert result.model == "deterministic"
    assert result.llm_trace["fallback"] is True



def test_no_financial_facts_caps_confidence_and_flags_insufficient():
    provider = StubProvider(payload=_llm_payload(citations=[]))
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker=None, baseline=_baseline(with_facts=False)
    ))
    assert result.model == "stub-model"
    assert result.confidence <= 0.35
    assert result.insufficient_data is True



def test_provider_error_falls_back_with_reason():
    provider = StubProvider(error=TimeoutError("slow"))
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker="AAA", baseline=_baseline()
    ))
    assert result.model == "deterministic"
    assert result.llm_trace["fallback_reason"] == "TimeoutError"
    assert result.llm_trace["cost"] is None



def test_budget_exhaustion_falls_back(monkeypatch, db_session=None):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base
    from app.services.budget import BudgetController

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        monkeypatch.setattr(BudgetController, "can_spend", lambda self, db, amount: False)
        provider = StubProvider(payload=_llm_payload())
        result = asyncio.run(ChatSynthesisService(provider).synthesize(
            question="q", ticker="AAA", baseline=_baseline(), db=session
        ))
    assert result.model == "deterministic"
    assert result.llm_trace["fallback_reason"] == "BudgetExceededError"


def _two_source_baseline() -> ChatResponse:
    per_section = {"facts": ["financial_fact:1"], "calculations": ["market_price:2"]}
    sections = [
        SynthesisSection(key=key, body=f"baseline {key}", citations=per_section.get(key, []))
        for key in SECTION_ORDER
    ]
    sources = [{"type": "financial_fact", "id": 1}, {"type": "market_price", "id": 2}]
    return ChatResponse(answer="baseline answer", sections=sections, sources=sources)


def _per_section_payload(facts: list[str], calculations: list[str]) -> dict:
    payload = _llm_payload(citations=[])
    for section in payload["sections"]:
        if section["key"] == "facts":
            section["citations"] = facts
        if section["key"] == "calculations":
            section["citations"] = calculations
    return payload


def test_globally_valid_id_in_the_wrong_section_still_falls_back():
    """The validator is NOT relaxed: market_price:2 exists, but not in the facts baseline."""
    provider = StubProvider(payload=_per_section_payload(["financial_fact:1", "market_price:2"], ["market_price:2"]))
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker="AAA", baseline=_two_source_baseline()
    ))
    assert result.model == "deterministic"
    assert result.llm_trace["fallback_reason"] == "ValueError"


def test_each_section_citing_its_own_ids_is_accepted():
    provider = StubProvider(payload=_per_section_payload(["financial_fact:1"], ["market_price:2"]))
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="q", ticker="AAA", baseline=_two_source_baseline()
    ))
    assert result.model == "stub-model"
    assert result.llm_trace["citation_verification"] is True


def test_prompt_states_the_per_section_citation_contract():
    from app.services.prompt_registry import get_prompt

    text = get_prompt("chat_source_synthesis", allow_remote=False).text
    assert "ONLY the IDs listed in that same section of deterministic_sections" in text
    # Salida compacta en el prompt base: antes solo la pedia el adaptador de
    # Go y los respaldos generaban secciones sin limite (latencia del chat).
    assert "each section `body` at most 220 characters" in text
    assert "under 700 characters" in text


def test_synthesis_output_ceiling_follows_reasoning_effort():
    # Consulta (low): techo 2600, el suelo medido completo para Go.
    provider = StubProvider(payload=_llm_payload())
    asyncio.run(ChatSynthesisService(provider).synthesize(
        question="¿Cómo va AAA?", ticker="AAA", baseline=_baseline()
    ))
    assert provider.requests[0].max_tokens == 2600
    # Analisis de cartera (high): conserva 4000, que es lo que usa medido.
    provider = StubProvider(payload=_llm_payload())
    asyncio.run(ChatSynthesisService(provider).synthesize(
        question="¿Cómo va mi cartera?", ticker=None, baseline=_baseline()
    ))
    assert provider.requests[0].max_tokens == 4000


def test_declared_confidence_cannot_inflate_derived():
    payload = _llm_payload()
    payload["confidence"] = 0.99
    result = asyncio.run(ChatSynthesisService(StubProvider(payload=payload)).synthesize(
        question="q", ticker="AAA", baseline=_baseline()
    ))
    assert result.confidence == 0.28
    assert result.llm_trace["declared_confidence"] == 0.99


def test_derived_confidence_caps_with_rich_evidence():
    baseline = _baseline()
    baseline.sources = [{"type": "financial_fact", "id": i} for i in range(30)]
    sections = [
        SynthesisSection(key=key, body="b", citations=[f"financial_fact:{i}" for i in range(10)])
        for key in SECTION_ORDER
    ]
    derived = ChatSynthesisService._derived_confidence(
        baseline, sections, insufficient=False
    )
    assert derived == 0.85
    assert ChatSynthesisService._derived_confidence(
        baseline, sections, insufficient=True
    ) == 0.35
    empty = _baseline(with_facts=False)
    assert ChatSynthesisService._derived_confidence(
        empty, sections, insufficient=False
    ) == 0.0


def test_derived_risks_from_evidence_not_model():
    """A19: risks[] tipado derivado de fuentes/suficiencia, no del modelo."""
    kinds = [r.kind for r in ChatSynthesisService._derived_risks([], insufficient=True)]
    assert kinds == ["insufficient_data", "no_sources"]
    kinds = [r.kind for r in ChatSynthesisService._derived_risks(
        [{"type": "knowledge_chunk", "id": 1}], insufficient=False
    )]
    assert kinds == ["single_source", "no_financial_facts", "doctrine_not_company_data"]
    kinds = [r.kind for r in ChatSynthesisService._derived_risks(
        [{"type": "financial_fact", "id": 1}, {"type": "document_chunk", "id": 2}],
        insufficient=False,
    )]
    assert kinds == []


def test_synthesis_response_carries_derived_risks():
    result = asyncio.run(ChatSynthesisService(StubProvider()).synthesize(
        question="q", ticker="AAA", baseline=_baseline()
    ))
    assert result.risks, "la respuesta debe llevar riesgos tipados derivados"
    assert all(r.detail for r in result.risks)


def test_derived_risks_declara_busqueda_parcial():
    """A20: pata degradada = riesgo tipado visible, no silencio."""
    risks = ChatSynthesisService._derived_risks(
        [{"type": "knowledge_chunk", "author": "Buffett", "title": "Carta 2020"}],
        insufficient=False,
        degraded=["knowledge_rag_v2"],
    )
    kinds = [r.kind for r in risks]
    assert "retrieval_degraded" in kinds
    detail = next(r.detail for r in risks if r.kind == "retrieval_degraded")
    assert "knowledge_rag_v2" in detail
    # Sin degradacion no se inventa el riesgo.
    kinds = [
        r.kind
        for r in ChatSynthesisService._derived_risks(
            [{"type": "financial_fact"}], insufficient=False
        )
    ]
    assert "retrieval_degraded" not in kinds


def test_general_fallback_conserva_degradacion_visible():
    """Ronda 11: con el proveedor caido, la busqueda parcial no se pierde.

    _general_fallback reescribia riesgos y llm_trace sin el diagnostico:
    justo en el camino de cuota agotada la respuesta parecia completa.
    """
    baseline = ChatResponse(
        answer="datos guardados",
        sources=[{"type": "financial_fact", "id": 1}],
        llm_trace={"retrieval_degraded": ["knowledge_rag_v2"],
                   "retrieval_notes": ["v2 omitido: sin margen de memoria"]},
    )
    result = ChatSynthesisService._general_fallback(
        baseline, reason="quota", question="que tal el mercado"
    )
    assert "retrieval_degraded" in [r.kind for r in result.risks]
    assert result.llm_trace["retrieval_degraded"] == ["knowledge_rag_v2"]
    assert result.llm_trace["retrieval_notes"]
    # Sin fuentes tambien se declara (no solo en trace).
    bare = ChatResponse(answer="", sources=[], llm_trace=baseline.llm_trace)
    result = ChatSynthesisService._general_fallback(
        bare, reason="quota", question="que tal el mercado"
    )
    assert "retrieval_degraded" in [r.kind for r in result.risks]
    assert result.llm_trace["retrieval_degraded"] == ["knowledge_rag_v2"]
    # Sin degradacion no se inventan riesgos en el fallback sin fuentes.
    clean = ChatSynthesisService._general_fallback(
        ChatResponse(answer="", sources=[]), reason="quota",
        question="que tal el mercado",
    )
    assert clean.risks == []
    assert "retrieval_degraded" not in (clean.llm_trace or {})


def test_autor_ausente_con_busqueda_parcial_lo_declara():
    """No hallar al autor con la pata v2 caida no es ausencia segura."""
    baseline = _baseline()
    baseline.llm_trace = {"retrieval_degraded": ["knowledge_rag_v2"]}
    service = ChatSynthesisService(provider=StubProvider(payload=_llm_payload()))
    result = asyncio.run(service.synthesize(
        question="Que diria Buffett de esta empresa?",
        ticker="TEST", baseline=baseline,
    ))
    assert "retrieval_degraded" in [r.kind for r in result.risks]
    assert result.llm_trace["retrieval_degraded"] == ["knowledge_rag_v2"]


@pytest.mark.parametrize(('answer', 'supported'), [
    ('Los ingresos fueron de 150 USD.', True),
    ('El beneficio es de 150 EUR y el crecimiento de los ingresos es del 87 %.', False),
    ('El beneficio fue de 150 USD.', False),
    ('Los ingresos fueron de 150 EUR.', False),
    ('Los ingresos crecieron un 87 %.', False),
    ('Los ingresos fueron de 150.', False),
])
def test_numeric_financial_claim_needs_same_metric_unit_and_amount_in_cited_source(answer, supported):
    baseline = _baseline()
    baseline.sections[0].body = 'Ingreso confirmado de 150 USD.'
    baseline.sources[0]['excerpt'] = 'Ingreso confirmado de 150 USD.'
    payload = _llm_payload()
    payload['answer'] = answer
    payload['sections'][0]['body'] = answer
    result = asyncio.run(ChatSynthesisService(StubProvider(payload=payload)).synthesize(
        question='¿Es cierto que los ingresos crecieron un 87 % y que el beneficio es de 150 EUR?',
        ticker='AAA', baseline=baseline,
    ))
    assert result.llm_trace['citation_verification'] is supported
    assert (result.model == 'stub-model') is supported
    if not supported:
        assert result.answer != answer


def test_unprinted_section_body_cannot_borrow_numeric_proof_from_a_different_citation():
    baseline = _two_source_baseline()
    baseline.sources[0]['excerpt'] = 'Ingreso declarado de 150 USD.'
    baseline.sources[1]['excerpt'] = 'Precio de mercado de 25 USD.'
    payload = _per_section_payload(['financial_fact:1'], ['market_price:2'])
    payload['sections'][1]['body'] = 'Los ingresos fueron de 150 USD.'
    result = asyncio.run(ChatSynthesisService(StubProvider(payload=payload)).synthesize(
        question='¿Qué se sabe?', ticker='AAA', baseline=baseline,
    ))
    assert result.llm_trace['citation_verification'] is False
    assert result.sections[1].body == 'baseline calculations'


def test_structured_financial_fact_does_not_need_free_text_and_preserves_scale():
    baseline = _baseline()
    baseline.sources[0].update(metric='revenue', value='150000000', unit='USD', fiscal_year=2025)
    payload = _llm_payload()
    payload['answer'] = 'Los ingresos de 2025 fueron de 150 millones USD.'
    payload['sections'][0]['body'] = payload['answer']
    result = asyncio.run(ChatSynthesisService(StubProvider(payload=payload)).synthesize(
        question='¿Qué se sabe?', ticker='AAA', baseline=baseline,
    ))
    assert result.model == 'stub-model', result.llm_trace
    assert result.llm_trace['citation_verification'] is True


@pytest.mark.parametrize("reason", ["ungrounded", "provider_or_guard_failure", "budget_exhausted"])
def test_official_document_request_does_not_use_generic_library_fallback(reason):
    baseline = ChatResponse(answer="", sources=[{
        "type": "knowledge_chunk", "id": 42, "title": "Synthetic other company", "text": "Unrelated excerpt.",
    }])
    result = ChatSynthesisService._general_fallback(
        baseline, reason=reason,
        question="Para MSFT: ¿cuál es el último documento oficial que tienes indexado? Cita el enlace y su fecha.",
    )
    assert result.sources == []
    assert "Unrelated excerpt" not in result.answer
    assert "N/D" in result.answer
    assert "Dime una empresa" not in result.answer

    generic = ChatSynthesisService._general_fallback(
        baseline, reason=reason, question="¿Qué enseñan las cartas de inversores sobre diversificación?",
    )
    assert generic.sources == baseline.sources
    assert "Unrelated excerpt" in generic.answer


@pytest.mark.parametrize("question", [
    "Para MSFT: ¿cuál es el último documento oficial que tienes indexado? Cita el enlace y su fecha.",
    "What is the latest official filing you indexed for MSFT? Cite its URL and date.",
    "¿Cuál es el informe oficial más reciente de MSFT?",
])
def test_latest_official_document_request_does_not_relabel_baseline_data(question):
    baseline = ChatResponse(answer="Unrelated verified market price.", sources=[{
        "type": "market_price", "id": 42, "ticker": "MSFT", "value": 500,
    }])
    result = ChatSynthesisService._general_fallback(baseline, reason="ungrounded", question=question)
    assert result.sources == []
    assert "Unrelated verified market price" not in result.answer
    assert "N/D" in result.answer
    control = ChatSynthesisService._general_fallback(
        baseline, reason="ungrounded", question="¿Cuál es el precio de Microsoft?",
    )
    assert control.sources == baseline.sources


def test_latest_quarter_is_not_latest_official_document():
    baseline = ChatResponse(answer="Verified context.", sources=[{"type": "market_price", "id": 42}])
    result = ChatSynthesisService._general_fallback(
        baseline, reason="ungrounded", question="Sobre el último trimestre, cita un documento oficial.",
    )
    assert result.sources == baseline.sources


def test_empty_facts_cannot_claim_a_source_from_calculations():
    baseline = _two_source_baseline()
    next(section for section in baseline.sections if section.key == "facts").citations = []
    provider = StubProvider(payload=_per_section_payload(["market_price:2"], ["market_price:2"]))
    result = asyncio.run(ChatSynthesisService(provider).synthesize(
        question="¿Qué hechos se saben?", ticker="AAA", baseline=baseline
    ))
    assert result.model == "deterministic"
    assert result.llm_trace["citation_verification"] is False

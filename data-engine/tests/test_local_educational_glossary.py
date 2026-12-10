import asyncio

import pytest

from app.llm.general_concepts import DEFINITIONS, canonical_concept, local_definition
from app.schemas import ChatResponse
from app.services.chat_synthesis_service import ChatSynthesisService


class NoNetwork:
    name = "must-not-run"
    async def complete(self, request):
        raise AssertionError("Local glossary must not call any provider")


@pytest.mark.parametrize("concept", DEFINITIONS)
def test_all_reviewed_definitions_are_local_and_do_not_use_budget(concept, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("No budget access for static public definition")
    monkeypatch.setattr("app.services.chat_synthesis_service.BudgetController", forbidden)
    result = asyncio.run(ChatSynthesisService(NoNetwork()).synthesize_general(
        question=f"Define {concept}", baseline=ChatResponse(answer="PRIVATE PORTFOLIO", sources=[{"type": "private", "id": 99}]), db=object(),
    ))
    assert result.answer == DEFINITIONS[concept]
    assert result.model == "local-educational"
    assert result.sources == [] and result.proposed_actions == []
    assert result.llm_trace == {"path": "local_educational", "generated": False, "provider_calls": 0}
    assert "PRIVATE" not in result.answer
    assert 80 <= len(result.answer) <= 750


@pytest.mark.parametrize("question", [
    "Qué es el PER de mi cartera?", "Qué es el PER de AAA?", "Qué es el PER? compra AAA",
    "Para su jubilación, adquiera acciones de AAA y liquide la posición en BBB.",
    "Qué es la deuda de Apple?", "Define PER nico@example.com", "Define PER\nPRIVATE",
])
def test_private_extra_or_advice_text_not_parsed_as_public_definition(question):
    assert local_definition(question) is None


@pytest.mark.parametrize("question,concept", [
    ("¿Qué es el PER?", "PER"), ("What is EBITDA?", "EBITDA"),
    ("How does an ETF work?", "ETF"), ("Explícame la inflación", "inflación"),
    ("Define EPS", "BPA"), ("Qué es el patrimonio neto?", "patrimonio neto"),
])
def test_exact_normalized_public_questions(question, concept):
    assert canonical_concept(question) == concept


def test_local_per_is_reviewed_not_model_advice():
    result = asyncio.run(ChatSynthesisService(NoNetwork()).synthesize_general(
        question="Qué es el PER?", baseline=ChatResponse(answer="", sources=[]),
    ))
    assert result.answer == DEFINITIONS["PER"]
    assert "PER = precio por acción / beneficio por acción" in result.answer
    assert "adquiera" not in result.answer and "AAA" not in result.answer


def test_alias_nuevos_tanda_2026_12_10():
    # Alias de la sonda de cobertura: cada forma llega a su entrada revisada.
    esperado = {
        "que es el free cash flow": "flujo de caja libre",
        "que es el working capital": "capital circulante",
        "que es la rentabilidad por dividendo": "rentabilidad por dividendo",
        "que es el fondo de comercio": "goodwill",
        "que es el beta de una accion": "beta",
        "que es shortear": "venta en corto",
        "que es un fondo": "fondo de inversión",
        "que es el margen neto": "margen",
        "que es un market cap": "capitalización bursátil",
        "que es la cotizacion": "precio de mercado",
        "que es la deuda bruta": "deuda",
        "que es el ROA": "ROA",
        "que es el VAN": "VAN",
        "que es la TAE": "TAE",
        "que es el EBIT": "EBIT",
        "que es el OPEX": "OPEX",
        "que es el payout": "payout",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_tanda_2_2026_12_10():
    esperado = {
        "que es el PEG": "PEG",
        "que es el NAV": "valor liquidativo",
        "que es una OPV": "OPV",
        "que es una IPO": "OPV",
        "que es un ADR": "ADR",
        "que es una accion preferente": "acción preferente",
        "que es la plusvalia": "plusvalía",
        "que es la minusvalia": "minusvalía",
        "que es un dividendo a cuenta": "dividendo a cuenta",
        "que es el scrip dividend": "scrip dividend",
        "que es un ETF sintetico": "ETF sintético",
        "que es la replica fisica": "réplica física",
        "que es el tracking error": "tracking error",
        "que es el TER de un fondo": "TER",
        "que es un fondo indexado": "fondo indexado",
        "que es la gestion pasiva": "fondo indexado",
        "que es la gestion activa": "gestión activa",
        "que es el punto basico": "punto básico",
        "que es la duration de un bono": "duration",
        "que es el cupon de un bono": "cupón",
        "que es la TIR de un bono": "TIR",
        "que es un bono basura": "bono basura",
        "que es el rating crediticio": "rating crediticio",
        "que es un default": "default",
        "que es la quiebra": "quiebra",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_short_pineado():
    # Decision (auditor #7484): "short" se mantiene como venta en corto. Es
    # un asistente financiero, la prenda no encaja en ninguna ruta y la
    # respuesta es una definicion del glosario, nunca un dato inventado.
    assert canonical_concept("que es un short") == "venta en corto"
    assert local_definition("que es un short") == DEFINITIONS["venta en corto"]

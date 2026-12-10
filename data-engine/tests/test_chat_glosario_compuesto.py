"""Glosario local: conceptos nuevos y preguntas compuestas «diferencia entre X e Y».

Medido 2026-12-10 sobre main (e780eb7): «qué es la TIR», «diferencia entre
acción y bono» y similares salían del glosario revisado y llamaban al LLM.
Ahora se responden local, en español, sin modelo y sin inventar comparaciones.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.llm import LLMResponse, Message, Usage
from app.llm.general_concepts import DEFINITIONS, compound_definition, local_definition
from app.models.entities import Base
from app.services.chat_service import ChatService


class _StubProvider:
    name = "stub"

    def __init__(self):
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        return LLMResponse(
            message=Message("assistant", "Respuesta natural."),
            usage=Usage(input_tokens=10, output_tokens=5, total_tokens=15),
            model="stub-model", provider="stub", request_id="req-1",
        )


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = "tenant-test"
    return session


def test_conceptos_nuevos_son_locales():
    for question, key in (
        ("que es la TIR", "TIR"),
        ("que es la prima de riesgo", "prima de riesgo"),
        ("que es una recompra de acciones", "recompra de acciones"),
        ("que es el buyback", "recompra de acciones"),
        ("que es el interes simple", "interés simple"),
        ("que es el coste de oportunidad", "coste de oportunidad"),
    ):
        assert local_definition(question) == DEFINITIONS[key], question


def test_diferencia_entre_dos_conceptos_es_local():
    answer = compound_definition("diferencia entre accion y bono")
    assert answer == f"{DEFINITIONS['acción']}\n\n{DEFINITIONS['bono']}"
    assert compound_definition("diferencias entre el PER y el BPA") == (
        f"{DEFINITIONS['PER']}\n\n{DEFINITIONS['BPA']}"
    )


def test_diferencia_con_un_concepto_desconocido_no_es_local():
    # Si una mitad no está revisada, la pregunta sigue su ruta original.
    assert compound_definition("diferencia entre accion y criptomoneda") is None
    assert compound_definition("diferencia entre algo y bono") is None


def test_chat_compuesto_sin_llm():
    provider = _StubProvider()
    response = asyncio.run(
        ChatService(provider).answer(
            _db(), "diferencia entre accion y bono", "portfolio", None, use_jev=False
        )
    )
    assert response.model == "local-educational"
    assert response.prompt_version == "local-glossary-v1"
    assert response.answer.startswith(DEFINITIONS["acción"][:40])
    assert provider.requests == [], "el glosario local NO debe llamar al LLM"


def test_compuestos_con_las_entradas_nuevas():
    # Sonda 2026-12-10: estos compuestos caian al LLM por alias o concepto
    # ausente; ahora son las dos definiciones revisadas, sin texto puente.
    par = compound_definition("diferencia entre deuda neta y deuda bruta")
    assert par == f"{DEFINITIONS['deuda neta']}\n\n{DEFINITIONS['deuda']}"
    par = compound_definition("diferencia entre EBIT y EBITDA")
    assert par == f"{DEFINITIONS['EBIT']}\n\n{DEFINITIONS['EBITDA']}"
    par = compound_definition("diferencia entre ETF y fondo")
    assert par == f"{DEFINITIONS['ETF']}\n\n{DEFINITIONS['fondo de inversión']}"


def test_compuestos_oleada_3_2026_12_10():
    # Oleada 3: operativa y derivados; las dos mitades tienen entrada revisada.
    par = compound_definition("diferencia entre call y put")
    assert par == f"{DEFINITIONS['opción call']}\n\n{DEFINITIONS['opción put']}"
    par = compound_definition("diferencia entre orden limitada y orden de mercado")
    assert par == f"{DEFINITIONS['orden limitada']}\n\n{DEFINITIONS['orden de mercado']}"
    par = compound_definition("diferencia entre split y ampliacion de capital")
    assert par == f"{DEFINITIONS['split']}\n\n{DEFINITIONS['ampliación de capital']}"
def test_compuestos_oleada_4_2026_12_10():
    # Oleada 4: estructura de mercado y deuda; las dos mitades revisadas.
    par = compound_definition("diferencia entre mercado primario y secundario")
    assert par == f"{DEFINITIONS['mercado primario']}\n\n{DEFINITIONS['mercado secundario']}"
    par = compound_definition("diferencia entre deuda senior y subordinada")
    assert par == f"{DEFINITIONS['deuda senior']}\n\n{DEFINITIONS['deuda subordinada']}"
    par = compound_definition("diferencia entre bono cupon cero y bono con cupon")
    assert par == f"{DEFINITIONS['bono cupón cero']}\n\n{DEFINITIONS['bono']}"


def test_compuestos_oleada_5_2026_12_10():
    par = compound_definition("diferencia entre renta fija y renta variable")
    assert par == f"{DEFINITIONS['renta fija']}\n\n{DEFINITIONS['renta variable']}"


def test_compuestos_oleada_6_2026_12_10():
    par = compound_definition("diferencia entre riesgo sistematico y especifico")
    assert par == f"{DEFINITIONS['riesgo sistemático']}\n\n{DEFINITIONS['riesgo específico']}"

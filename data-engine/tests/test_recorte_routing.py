"""«¿Dónde debería recortar posición?» llega a los datos de cartera (riesgo y zona de recorte).

Medido con el LLM real el 7-dic-2026: caía en la ruta general sin contexto y daba un N/D aunque la
cartera y los niveles DCA existen. Sigue sin ser una orden ni una recomendación: se responde con lo guardado.
"""
import pytest

from app.services.personal_answer import detect_personal_intent


@pytest.mark.parametrize("q", [
    "¿dónde debería recortar posición?",
    "¿qué posición debería recortar?",
    "¿dónde recortar en mi cartera?",
    "¿tengo alguna acción en zona de recorte?",
    "¿qué posiciones están en zona de recorte?",
    "¿hay algo en zona de recorte?",
])
def test_trim_questions_route_to_risk(q):
    intent = detect_personal_intent(q)
    assert intent is not None and intent.kind == "riesgo"
    assert "cartera" in intent.sections


@pytest.mark.parametrize("q", [
    "¿cómo puedo recortar gastos en la compra de casa?",
    "¿qué es una zona de recorte?",
    "recorta la frase anterior",
    "vende todo",
    "¿cuándo cierra el mercado?",
])
def test_non_portfolio_trim_words_do_not_route(q):
    intent = detect_personal_intent(q)
    assert intent is None or intent.kind != "riesgo"


def test_existing_routes_unchanged():
    assert detect_personal_intent("¿qué riesgos tiene mi cartera?").kind == "riesgo"
    assert detect_personal_intent("¿qué está barato de mi watchlist?").kind == "barato"
    assert detect_personal_intent("¿dónde conviene aportar este mes?").kind == "plan"


def test_end_to_end_the_model_receives_the_portfolio(monkeypatch):
    import asyncio
    import json

    from app.llm import LLMResponse, Message, Usage
    from app.services import user_context
    from app.services.chat_service import ChatService
    from tests.cerebro_seed import fake_dca_reader, seeded_session

    seen = []

    class P:
        name = "p"

        async def complete(self, request):
            seen.append(json.loads(request.messages[-1].content))
            return LLMResponse(message=Message("assistant", "Tu mayor posición es ASTS."),
                               usage=Usage(input_tokens=1, output_tokens=1, total_tokens=2),
                               model="m", provider="p", finish_reason="stop")

    monkeypatch.setattr(user_context, "default_dca_reader", fake_dca_reader)
    r = asyncio.run(ChatService(provider=P()).answer(
        seeded_session(), "¿dónde debería recortar posición?", "portfolio", None))
    assert r.llm_trace["path"] == "personal_context"
    assert seen and "ASTS" in seen[0]["user_data"]


@pytest.mark.parametrize("q", [
    "¿cómo recortar posiciones en una foto?",
    "¿cómo recorto la posición de una imagen?",
    "¿puedes recortar esta posición del texto?",
    "¿qué posición recorto en el documento?",
    "¿me ayudas a recortar posiciones en Photoshop?",
    "recorta la frase anterior",
    "¿qué posición debería recortar en Photoshop?",
    "¿qué posición debería recortar de la imagen?",
])
def test_image_and_text_cropping_never_loads_the_portfolio(q):
    assert detect_personal_intent(q) is None


@pytest.mark.parametrize("q", [
    "¿qué posición debería recortar en mi cartera?",
    "¿cuánto debería recortar de mis acciones?",
    "¿qué posiciones toca recortar?",
    "¿conviene recortar alguna posición?",
    "¿recorto mi posición en ASTS?",
    "¿qué acciones recorto?",
    "¿recorto alguna acción?",
    "¿recorto la posición un 20 %?",
    "¿recorto la posición de 500 €?",
])
def test_financial_variants_still_route(q):
    intent = detect_personal_intent(q)
    assert intent is not None and intent.kind == "riesgo"


def test_exclusion_beats_a_financial_anchor():
    assert detect_personal_intent("¿cuánto debería recortar la foto un 20 %?") is None

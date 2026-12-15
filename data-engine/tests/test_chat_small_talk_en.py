"""Small talk con locale EN: la cortesía fija sale en inglés, no en español.

Medido 2026-12-10 sobre main (e780eb7): con I18N_GENERATION_ENABLED=true y
scope EN, 9 de 12 respuestas fijas del small talk llegaban en español
(«De nada.», «Hasta luego.», la presentación del Cerebro) a una UI en inglés.
Con el flag apagado todo sigue en español, byte a byte como antes.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import i18n
from app.core.config import get_settings
from app.llm import LLMResponse, Message, Usage
from app.models.entities import Base
from app.services.brain_service import small_talk_answer
from app.services.chat_service import ChatService


@pytest.fixture(autouse=True)
def _flag(monkeypatch):
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "false")  # apagado explicito: encendido por defecto desde 2026-12-15
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _on(monkeypatch):
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "true")
    get_settings.cache_clear()


class _StubProvider:
    name = "stub"

    def __init__(self):
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        return LLMResponse(
            message=Message("assistant", "Natural answer."),
            usage=Usage(input_tokens=1, output_tokens=1, total_tokens=2),
            model="stub-model", provider="stub", request_id="req-1",
        )


def _db(language: str | None = None):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = "tenant-test"
    if language is not None:
        # Como get_db en la petición real: el idioma llega por la cabecera
        # firmada y answer() fija el scope del hilo worker desde db.info.
        session.info["language"] = language
    return session


def test_flag_apagado_siempre_espanol():
    # Regla de oro i18n: sin flag, byte a byte como antes, aunque el scope diga EN.
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("gracias") == "De nada."
        assert small_talk_answer("adios") == "Hasta luego."
        assert small_talk_answer("hola").startswith("¡Hola! Soy el Cerebro de GerarAI.")
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_cortesias_en_ingles(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("gracias") == "You're welcome."
        assert small_talk_answer("thanks") == "You're welcome."
        assert small_talk_answer("adios") == "See you later."
        assert small_talk_answer("bye") == "See you later."
        assert small_talk_answer("ok") == "Got it."
        intro = small_talk_answer("hola")
        assert intro.startswith("Hi! I'm GerarAI's Brain.")
        assert "¡" not in intro and "¿" not in intro
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_chat_completo_sin_llm(monkeypatch):
    _on(monkeypatch)
    provider = _StubProvider()
    token = i18n.set_language_scope("en")
    try:
        response = asyncio.run(
            ChatService(provider).answer(_db("en"), "gracias", "portfolio", None)
        )
        assert response.model == "small-talk"
        assert response.answer == "You're welcome."
    finally:
        i18n.reset_language_scope(token)
    assert provider.requests == [], "el small talk NO debe llamar al LLM"


def test_locale_en_mensaje_vacio_en_ingles(monkeypatch):
    # Sin letras ni cifras ("", "??"): respuesta fija, pero en el idioma de
    # la peticion. Tras el merge de #7351 el texto era siempre castellano.
    _on(monkeypatch)
    provider = _StubProvider()
    for question in ("", "??"):
        response = asyncio.run(
            ChatService(provider).answer(_db("en"), question, "portfolio", None)
        )
        assert response.model == "small-talk"
        assert response.answer.startswith("How can I help you?"), question
        assert "¿" not in response.answer
    assert provider.requests == []


def test_locale_es_mensaje_vacio_en_espanol(monkeypatch):
    _on(monkeypatch)
    provider = _StubProvider()
    response = asyncio.run(
        ChatService(provider).answer(_db("es"), "", "portfolio", None)
    )
    assert response.answer.startswith("¿En qué te puedo ayudar?")
    assert provider.requests == []


def test_locale_en_emoji_negativo_en_ingles(monkeypatch):
    # Auditor (#7371 residual): la rama de emoji negativo no tenia
    # condicional de idioma; con flag ON + scope EN llegaba "Lo siento...".
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("😢") == "Sorry. What happened?"
        assert small_talk_answer("😡") == "Sorry. What happened?"
        assert small_talk_answer("👎") == "Sorry. What happened?"
        assert small_talk_answer("👍") == "👍"
    finally:
        i18n.reset_language_scope(token)


def test_flag_apagado_emoji_negativo_en_espanol():
    # Regla de oro i18n: sin flag, byte a byte como antes, aunque el scope diga EN.
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("😢") == "Lo siento. ¿Qué ha pasado?"
    finally:
        i18n.reset_language_scope(token)


async def _boom(self, *args, **kwargs):
    raise TimeoutError()


def test_locale_en_timeout_en_ingles(monkeypatch):
    # La negativa por TimeoutError tambien respeta el idioma (mismo patron
    # que el mensaje vacio): con flag ON + scope EN no llega en castellano.
    _on(monkeypatch)
    monkeypatch.setattr(ChatService, "_answer_impl", _boom)
    response = asyncio.run(
        ChatService(_StubProvider()).answer(_db("en"), "hola", "portfolio", None)
    )
    assert response.answer == "The answer took too long; please try again in a moment."
    assert response.llm_trace["fallback_reason"] == "chat_total_deadline"


def test_flag_apagado_timeout_en_espanol(monkeypatch):
    # Regla de oro i18n: sin flag, byte a byte como antes, aunque el scope diga EN.
    monkeypatch.setattr(ChatService, "_answer_impl", _boom)
    response = asyncio.run(
        ChatService(_StubProvider()).answer(_db("en"), "hola", "portfolio", None)
    )
    assert response.answer == "La respuesta tardó demasiado; vuelve a intentarlo en un momento."


def test_locale_en_buenos_deseos_en_ingles(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("buen provecho") == "Thanks, you too!"
        assert small_talk_answer("igualmente") == "Thanks, you too!"
        assert small_talk_answer("te lo agradezco") == "You're welcome."
        assert small_talk_answer("un saludo") == "See you later."
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_disculpas_y_muletillas(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("lo siento") == "No worries."
        assert small_talk_answer("perdona") == "No worries."
        assert small_talk_answer("bueno") == "Got it."
        assert small_talk_answer("xd") == "😄"
        assert small_talk_answer("pues gracias") == "You're welcome."
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_tercera_oleada(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("lo siento mucho") == "No worries."
        assert small_talk_answer("pues nada") == "Got it."
        assert small_talk_answer("oka") == "Got it."
        assert small_talk_answer("pues nada gracias") == "You're welcome."
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_cuarta_oleada(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("gracias crack") == "You're welcome."
        assert small_talk_answer("buen trabajo") == "Thanks!"
        assert small_talk_answer("eres un crack") == "Thanks!"
        assert small_talk_answer("un abrazo") == "See you later."
        assert small_talk_answer("cuidate") == "Thanks, you too!"
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_quinta_oleada(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("eso es todo") == "Got it."
        assert small_talk_answer("gracias por todo") == "You're welcome."
        assert small_talk_answer("hasta la proxima") == "See you later."
        assert small_talk_answer("un placer") == "Thanks, you too!"
        assert small_talk_answer("perdona la tardanza") == "No worries."
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_sexta_oleada(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en")
    try:
        assert small_talk_answer("muy bien") == "Got it."
        assert small_talk_answer("gracias de corazon") == "You're welcome."
        assert small_talk_answer("que descanses") == "Thanks, you too!"
        assert small_talk_answer("nos hablamos") == "See you later."
    finally:
        i18n.reset_language_scope(token)

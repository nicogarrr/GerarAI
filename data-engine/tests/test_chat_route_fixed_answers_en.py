"""Respuestas fijas de la ruta de chat (ocupado/plazo) en el idioma activo.

Eran el pendiente conocido de data-engine/docs/i18n-generation.md: con locale
EN la UI inglesa recibia «El asistente esta ocupado...» en espanol. Con el
flag apagado todo sigue en espanol, byte a byte como antes.
"""

from __future__ import annotations

import pytest

from app.api.routes.chat import busy_answer, timeout_answer
from app.core import i18n
from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _flag(monkeypatch):
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "false")  # apagado explicito: encendido por defecto desde 2026-12-15
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_flag_apagado_espanol_historico():
    token = i18n.set_language_scope("en")
    try:
        assert busy_answer() == "El asistente está ocupado con otras consultas; vuelve a intentarlo en un momento."
        assert timeout_answer() == "La respuesta tardó demasiado; vuelve a intentarlo en un momento."
    finally:
        i18n.reset_language_scope(token)


def test_locale_en_respuestas_en_ingles(monkeypatch):
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "true")
    get_settings.cache_clear()
    token = i18n.set_language_scope("en")
    try:
        assert busy_answer() == "The assistant is busy with other questions; please try again in a moment."
        assert timeout_answer() == "The answer took too long; please try again in a moment."
    finally:
        i18n.reset_language_scope(token)


def test_locale_es_respuestas_en_espanol(monkeypatch):
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "true")
    get_settings.cache_clear()
    token = i18n.set_language_scope("es")
    try:
        assert busy_answer().startswith("El asistente está ocupado")
        assert timeout_answer().startswith("La respuesta tardó demasiado")
    finally:
        i18n.reset_language_scope(token)

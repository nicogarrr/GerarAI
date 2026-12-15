"""Cobertura de app/core/i18n.py: flag apagado/encendido, scopes, sesion y tenant."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from starlette.requests import Request

from app.core import i18n
from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _flag(monkeypatch):
    # Encendido por defecto desde 2026-12-15: el estado apagado se pide
    # explicito para probar que con =false todo vuelve a espanol.
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _on(monkeypatch):
    monkeypatch.setenv("I18N_GENERATION_ENABLED", "true")
    get_settings.cache_clear()


def _req(value):
    headers = [] if value is None else [(i18n.LANGUAGE_HEADER.encode(), value.encode())]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers})


def test_resolve_y_flag(monkeypatch):
    assert i18n.resolve_language(" EN_us ") == "en"
    assert i18n.resolve_language("fr") == "es"
    assert i18n.resolve_language(None) == "es"
    assert i18n.language_enabled() is False
    monkeypatch.delenv("I18N_GENERATION_ENABLED", raising=False)
    get_settings.cache_clear()
    assert i18n.language_enabled() is True  # defecto desde 2026-12-15


def test_flag_apagado_todo_es_espanol():
    token = i18n.set_language_scope("en")
    try:
        assert i18n.current_language() == "es"
        assert i18n.generation_language(SimpleNamespace(info={"language": "en"})) == "es"
        assert i18n.language_from_db(SimpleNamespace(info={"language": "en"})) == "es"
        assert i18n.current_language_is_english() is False
    finally:
        i18n.reset_language_scope(token)


def test_flag_encendido_scope_y_sesion(monkeypatch):
    _on(monkeypatch)
    token = i18n.set_language_scope("en-GB")
    try:
        assert i18n.current_language() == "en"
        assert i18n.current_language_is_english() is True
        assert i18n.generation_language() == "en"
    finally:
        i18n.reset_language_scope(token)
    assert i18n.generation_language() == "es"
    assert i18n.language_from_db(SimpleNamespace(info={"language": "en"})) == "en"
    assert i18n.language_from_db(SimpleNamespace(info=None)) == "es"
    assert i18n.generation_language(SimpleNamespace(info={"language": "en"})) == "en"


def test_extract_tenant_language():
    assert i18n.extract_tenant_language(None) is None
    assert i18n.extract_tenant_language(SimpleNamespace(metadata_=None)) is None
    assert i18n.extract_tenant_language(SimpleNamespace(metadata_={"language": ""})) is None
    assert i18n.extract_tenant_language(SimpleNamespace(metadata_={"language": "en"})) == "en"


class _DB:
    def __init__(self, info, tenant=None, boom=False):
        self.info = info
        self._tenant = tenant
        self._boom = boom

    def scalar(self, _stmt):
        if self._boom:
            raise RuntimeError("sin bd")
        return self._tenant


def test_tenant_stored_language():
    assert i18n.tenant_stored_language(SimpleNamespace(info={})) is None
    assert i18n.tenant_stored_language(_DB({"tenant_id": 1}, boom=True)) is None
    tenant = SimpleNamespace(metadata_={"language": "en"})
    assert i18n.tenant_stored_language(_DB({"tenant_id": 1}, tenant)) == "en"


def test_generation_language_cae_al_tenant_y_al_defecto(monkeypatch):
    _on(monkeypatch)
    tenant = SimpleNamespace(metadata_={"language": "en"})
    assert i18n.generation_language(_DB({"tenant_id": 1}, tenant)) == "en"
    assert i18n.generation_language(_DB({"tenant_id": 1}, None)) == "es"


def test_bind_request_language(monkeypatch):
    import asyncio

    async def run():
        gen = i18n.bind_request_language(_req("en"))
        await gen.__anext__()
        off = i18n._request_language.get()
        await gen.aclose()
        return off

    assert asyncio.run(run()) == "es"  # flag apagado: no lee cabecera
    _on(monkeypatch)

    async def run_on():
        gen = i18n.bind_request_language(_req("en"))
        await gen.__anext__()
        on = i18n._request_language.get()
        await gen.aclose()
        return on, i18n._request_language.get()

    assert asyncio.run(run_on()) == ("en", "es")

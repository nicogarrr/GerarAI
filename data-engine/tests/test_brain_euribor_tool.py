"""Herramienta de euríbor del Cerebro.

Se verifica el enrutado (pregunta genérica = ambos plazos, plazo pedido =
solo ese, exclusiones de producto del usuario y de previsión), la
respuesta en vivo como media mensual declarada con su mes y fuente
citadas, el formato ES con coma (EN con punto), el fetch (ok / vacío /
caído) y el fail-closed con aviso en LIVE_FAILURES.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.core import i18n
from app.services import brain_euribor_tool
from app.services.brain_euribor_tool import answer_euribor_question
from app.services.brain_live_tools import LIVE_FAILURES

_FAKE = [
    ("1M", "2026-11", 2.4712381),
    ("3M", "2026-11", 2.7874762),
    ("6M", "2026-11", 3.032619),
    ("12M", "2026-11", 3.3139048),
]


async def _fake_fetch():
    return list(_FAKE)


async def _down():
    return None


@pytest.fixture
def live_ok(monkeypatch):
    monkeypatch.setattr(brain_euribor_tool, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(brain_euribor_tool, "_fetch_euribor", _fake_fetch)


# --- Enrutado ---------------------------------------------------------------


def test_generica_responde_los_cuatro_plazos(live_ok):
    answer = asyncio.run(answer_euribor_question("¿a cuánto está el euríbor?"))
    assert answer is not None
    assert answer.model == "deterministic"
    assert answer.prompt_version == "brain-euribor-v1"
    assert answer.llm_trace == {"path": "euribor_live", "provider_calls": 0, "generated": False}
    # Media mensual declarada, con coma decimal ES y su mes.
    assert "euríbor a 1 mes 2,47% (media mensual de noviembre de 2026)" in answer.answer
    assert "euríbor a 3 meses 2,79% (media mensual de noviembre de 2026)" in answer.answer
    assert "euríbor a 6 meses 3,03% (media mensual de noviembre de 2026)" in answer.answer
    assert "euríbor a 12 meses 3,31% (media mensual de noviembre de 2026)" in answer.answer
    urls = {s["url"] for s in answer.sources}
    assert len(urls) == 4 and all("data.ecb.europa.eu" in u for u in urls)


def test_plazo_12m_solo(live_ok):
    answer = asyncio.run(answer_euribor_question("¿a cuánto está el euríbor a 12 meses?"))
    assert answer is not None
    assert "12 meses 3,31%" in answer.answer
    assert "3 meses" not in answer.answer and "6 meses" not in answer.answer
    assert "a 1 mes" not in answer.answer
    assert len(answer.sources) == 1 and "EURIBOR1YD_" in answer.sources[0]["url"]


def test_plazo_3m_solo(live_ok):
    answer = asyncio.run(answer_euribor_question("¿a cuánto está el euríbor a 3 meses?"))
    assert answer is not None
    assert "3 meses 2,79%" in answer.answer
    assert "12 meses" not in answer.answer
    assert len(answer.sources) == 1 and "EURIBOR3MD_" in answer.sources[0]["url"]


def test_plazo_1m_solo(live_ok):
    answer = asyncio.run(answer_euribor_question("¿a cuánto está el euríbor a 1 mes?"))
    assert answer is not None
    assert "euríbor a 1 mes 2,47% (media mensual de noviembre de 2026)" in answer.answer
    assert "3 meses" not in answer.answer and "12 meses" not in answer.answer
    assert "6 meses" not in answer.answer
    assert len(answer.sources) == 1 and "EURIBOR1MD_" in answer.sources[0]["url"]


def test_plazo_6m_solo(live_ok):
    answer = asyncio.run(answer_euribor_question("¿a cuánto está el euríbor a 6 meses?"))
    assert answer is not None
    assert "6 meses 3,03%" in answer.answer
    assert "3 meses" not in answer.answer and "12 meses" not in answer.answer
    assert len(answer.sources) == 1 and "EURIBOR6MD_" in answer.sources[0]["url"]


def test_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_euribor_question("what is the current euribor?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "1-month Euribor 2.47% (monthly average for November 2026)" in answer.answer
    assert "3-month Euribor 2.79% (monthly average for November 2026)" in answer.answer
    assert "6-month Euribor 3.03% (monthly average for November 2026)" in answer.answer
    assert "12-month Euribor 3.31% (monthly average for November 2026)" in answer.answer


def test_hipoteca_del_usuario_excluida(live_ok):
    assert asyncio.run(answer_euribor_question("¿a cuánto está el euríbor de mi hipoteca?")) is None
    assert asyncio.run(answer_euribor_question("euribor on my mortgage?")) is None


def test_prevision_excluida(live_ok):
    assert asyncio.run(answer_euribor_question("¿a cuánto estará el euríbor en 2027?")) is None
    assert asyncio.run(answer_euribor_question("euribor forecast for next year?")) is None


def test_sin_euribor_no_enruta(live_ok):
    assert asyncio.run(answer_euribor_question("¿a cuánto está el oro?")) is None
    assert asyncio.run(answer_euribor_question("")) is None


# --- Degradación y fail-closed ----------------------------------------------


def test_fuente_caida_fail_closed(monkeypatch, live_ok):
    monkeypatch.setattr(brain_euribor_tool, "_fetch_euribor", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_euribor_question("¿a cuánto está el euríbor?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["el euríbor oficial"]


def test_sin_llamadas_en_vivo_no_enruta(monkeypatch):
    monkeypatch.setattr(brain_euribor_tool, "_live_calls_allowed", lambda: False)
    assert asyncio.run(answer_euribor_question("¿a cuánto está el euríbor?")) is None


# --- Fetch ------------------------------------------------------------------


def _csv(key: str, period: str = "2026-11", value: str = "2.7874762") -> str:
    return f"KEY,FREQ,TIME_PERIOD,OBS_VALUE,OBS_STATUS\n{key},M,{period},{value},A\n"


class _Resp:
    status_code = 200

    def __init__(self, text: str):
        self.text = text

    def raise_for_status(self):
        return None


class _HTTP:
    def __init__(self, por_url: dict[str, str]):
        self._por_url = por_url

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, params=None, headers=None):
        for fragmento, text in self._por_url.items():
            if fragmento in url:
                return _Resp(text)
        return _Resp("")


def _http_ok():
    return _HTTP(
        {
            "EURIBOR1MD_": _csv("FM.M.U2.EUR.RT.MM.EURIBOR1MD_.HSTA", value="2.4712381"),
            "EURIBOR3MD_": _csv("FM.M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA", value="2.7874762"),
            "EURIBOR6MD_": _csv("FM.M.U2.EUR.RT.MM.EURIBOR6MD_.HSTA", value="3.032619"),
            "EURIBOR1YD_": _csv("FM.M.U2.EUR.RT.MM.EURIBOR1YD_.HSTA", value="3.3139048"),
        }
    )


def test_fetch_ok(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _http_ok())
    assert asyncio.run(brain_euribor_tool._fetch_euribor()) == [
        ("1M", "2026-11", 2.4712381),
        ("3M", "2026-11", 2.7874762),
        ("6M", "2026-11", 3.032619),
        ("12M", "2026-11", 3.3139048),
    ]


def test_fetch_vacio_o_malo(monkeypatch):
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _HTTP({"FM": ""}))
    assert asyncio.run(brain_euribor_tool._fetch_euribor()) is None
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _HTTP({"EURIBOR": _csv("FM.OTRA.SERIE")}),
    )
    assert asyncio.run(brain_euribor_tool._fetch_euribor()) is None

    # Filas sin valor (el BCE las omite): series vacías, no se inventa el dato.
    def _vacia(key: str) -> str:
        return f"KEY,FREQ,TIME_PERIOD,OBS_VALUE,OBS_STATUS\n{key},M,2026-11,,A\n"

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _HTTP(
            {
                "EURIBOR1MD_": _vacia("FM.M.U2.EUR.RT.MM.EURIBOR1MD_.HSTA"),
                "EURIBOR3MD_": _vacia("FM.M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA"),
                "EURIBOR6MD_": _vacia("FM.M.U2.EUR.RT.MM.EURIBOR6MD_.HSTA"),
                "EURIBOR1YD_": _vacia("FM.M.U2.EUR.RT.MM.EURIBOR1YD_.HSTA"),
            }
        ),
    )
    assert asyncio.run(brain_euribor_tool._fetch_euribor()) is None

    # UNA serie vacía y las demás bien: fail-closed igual, no se responde
    # a medias declarando una cifra sin la compañera pedida.
    def _ok(key: str) -> str:
        return _csv(key)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: _HTTP(
            {
                "EURIBOR1MD_": _ok("FM.M.U2.EUR.RT.MM.EURIBOR1MD_.HSTA"),
                "EURIBOR3MD_": _ok("FM.M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA"),
                "EURIBOR6MD_": _vacia("FM.M.U2.EUR.RT.MM.EURIBOR6MD_.HSTA"),
                "EURIBOR1YD_": _ok("FM.M.U2.EUR.RT.MM.EURIBOR1YD_.HSTA"),
            }
        ),
    )
    assert asyncio.run(brain_euribor_tool._fetch_euribor()) is None


def test_fetch_fuente_caida(monkeypatch):
    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_euribor_tool._fetch_euribor()) is None


# --- Pregunta conceptual pura: la responde el glosario ------------------------


def test_concepto_es_none(live_ok):
    for pregunta in (
        "qué es el euríbor",
        "qué significa euríbor",
        "qué es el euríbor a 12 meses",
        "definition of euribor",
        "what does euribor mean",
    ):
        assert asyncio.run(answer_euribor_question(pregunta)) is None, pregunta


def test_what_is_a_secas_sigue_en_vivo(monkeypatch, live_ok):
    # «what is» a secas es ambiguo en inglés y está pineado como pregunta
    # de CIFRA (invariante del repo): la guarda no puede interceptarla.
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_euribor_question("what is the current euribor?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "3-month Euribor 2.79%" in answer.answer

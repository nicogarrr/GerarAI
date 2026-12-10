"""Herramienta de tipos oficiales de bancos centrales del Cerebro.

Se verifica el enrutado (pregunta genérica = ambos bancos, banco nombrado =
solo ese, exclusiones de cambio/producto/mercado/calendario), la respuesta
en vivo con fecha y fuente citadas, el aviso cuando una fuente falta y el
fail-closed cuando ninguna responde (con aviso en LIVE_FAILURES).
"""

from __future__ import annotations

import asyncio

import pytest

from app.core import i18n
from app.services import brain_policy_rates_tool
from app.services.brain_live_tools import LIVE_FAILURES
from app.services.brain_policy_rates_tool import answer_policy_rates_question

_ECB_FAKE = [("MRR", "2026-10-30", 2.15), ("DFR", "2026-10-30", 2.00)]
_FED_FAKE = ("2026-12-08", 3.75, 4.00, 3.89)


async def _fake_ecb():
    return list(_ECB_FAKE)


async def _fake_fed():
    return _FED_FAKE


async def _down():
    return None


async def _fake_boe():
    return ("08 Dec 2026", 4.0)


async def _fake_boj():
    return ("2026-09-24", 1.5)


async def _fake_boc():
    return ("2026-12-08", 2.5)


async def _fake_rba():
    return ("2026-11-04", 4.85)


async def _fake_pboc():
    return ("2026-11-20", 3.0, 3.5)


@pytest.fixture
def live_ok(monkeypatch):
    monkeypatch.setattr(brain_policy_rates_tool, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_ecb", _fake_ecb)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_fed", _fake_fed)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boe", _fake_boe)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boj", _fake_boj)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boc", _fake_boc)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_rba", _fake_rba)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_pboc", _fake_pboc)


# --- Enrutado ---------------------------------------------------------------


def test_pregunta_sin_tipos_no_enruta(live_ok):
    assert asyncio.run(answer_policy_rates_question("¿cómo está el mercado hoy?")) is None


def test_cambio_es_ruta_fx(live_ok):
    assert asyncio.run(answer_policy_rates_question("¿a cómo está el tipo de cambio del euro?")) is None


def test_hipoteca_es_producto_no_oficial(live_ok):
    assert asyncio.run(answer_policy_rates_question("¿cuál es el tipo de interés de mi hipoteca?")) is None


def test_bonos_son_mercado(live_ok):
    assert asyncio.run(answer_policy_rates_question("¿qué rentabilidad dan los bonos a diez años?")) is None


def test_reunion_es_calendario(live_ok):
    assert (
        asyncio.run(
            answer_policy_rates_question("¿cuándo es la próxima reunión del BCE sobre tipos de interés?")
        )
        is None
    )


def test_subidas_futuras_no_son_nivel_vigente(live_ok):
    assert asyncio.run(answer_policy_rates_question("¿va a subir los tipos de interés la Fed?")) is None


# --- Respuesta en vivo -------------------------------------------------------


def test_generica_responde_los_dos_bancos(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?"))
    assert answer is not None
    assert answer.model == "deterministic"
    assert answer.prompt_version == "brain-policy-rates-v1"
    assert answer.llm_trace == {"path": "policy_rates_live", "provider_calls": 0, "generated": False}
    # BCE: MRR y DFR con su fecha de vigencia; Fed: rango y EFFR con fecha.
    assert "2,15%" in answer.answer and "2026-10-30" in answer.answer
    assert (
        "facilidad de depósito 2% desde 2026-10-30" in answer.answer
    )  # 2.00 se muestra «2%», sin ceros de relleno
    assert "3,75-4%" in answer.answer and "3,89%" in answer.answer and "2026-12-08" in answer.answer
    # BoE: Bank Rate con su fecha.
    assert "Bank Rate oficial 4% al 08 Dec 2026" in answer.answer
    # BoJ: tipo básico de descuento con su fecha de vigencia.
    assert "tipo básico de descuento oficial 1,5% en vigor desde 2026-09-24" in answer.answer
    # BoC: tipo objetivo a un día con su fecha.
    assert "tipo objetivo a un día 2,5% al 2026-12-08" in answer.answer
    # RBA: cash rate objetivo con su fecha de anuncio.
    assert "cash rate objetivo 4,85% anunciado el 2026-11-04" in answer.answer
    # PBoC: LPR 1 y 5 años con su fecha de fijación.
    assert "LPR) 3% a 1 año y 3,5% a 5 años, fijación del 2026-11-20" in answer.answer
    # Fuentes citadas con URL pública.
    urls = {s["url"] for s in answer.sources}
    assert any("ecb.europa.eu" in u for u in urls)
    assert any("newyorkfed.org" in u for u in urls)
    assert any("bankofengland.co.uk" in u for u in urls)
    assert any("boj.or.jp" in u for u in urls)
    assert any("bankofcanada.ca" in u for u in urls)
    assert any("rba.gov.au" in u for u in urls)
    assert any("chinamoney.com.cn" in u for u in urls)


def test_bce_nombrado_responde_solo_bce(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿cuál es el tipo de interés del BCE?"))
    assert answer is not None
    assert "BCE" in answer.answer
    assert "Fed" not in answer.answer
    assert len(answer.sources) == 1 and "ecb.europa.eu" in answer.sources[0]["url"]


def test_fed_nombrada_en_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_policy_rates_question("what is the Fed interest rate?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "Fed" in answer.answer
    assert "ECB" not in answer.answer
    # Texto realmente en inglés: sin set_language_scope la respuesta era ES
    # y este assert pasaba igual con texto idéntico (hallazgo del auditor).
    assert "federal funds target range 3.75-4%" in answer.answer and "2026-12-08" in answer.answer
    assert "newyorkfed.org" in answer.sources[0]["url"]


# --- Degradación declarada y fail-closed -------------------------------------


def test_fuente_caida_se_declara_y_se_responde_la_otra(monkeypatch, live_ok):
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_ecb", _down)
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?"))
    assert answer is not None
    assert "Fed" in answer.answer
    assert "BCE**:" not in answer.answer
    assert "el BCE no responde" in answer.answer


def test_boe_nombrado_responde_solo_boe(live_ok):
    answer = asyncio.run(
        answer_policy_rates_question("¿a cuánto está el tipo de interés del Banco de Inglaterra?")
    )
    assert answer is not None
    assert "Banco de Inglaterra" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer
    assert "bankofengland.co.uk" in answer.sources[0]["url"]


def test_boj_nombrado_responde_solo_boj(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto está el tipo del Banco de Japón?"))
    assert answer is not None
    assert "tipo básico de descuento oficial 1,5% en vigor desde 2026-09-24" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer
    assert "Banco de Inglaterra" not in answer.answer
    assert "aún no tiene fuente" not in answer.answer
    assert "boj.or.jp" in answer.sources[0]["url"]
    # Pineado a nivel de regex: el BoJ YA está cubierto, no puede volver
    # a la lista de bancos sin fuente.
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("Banco de Japón")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("BOJ")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("Banco de Canadá")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("Bank of Canada")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("Banco de Australia")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("Reserve Bank of Australia")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("RBA")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("Banco de China")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("People's Bank of China")
    assert not brain_policy_rates_tool._UNCOVERED_BANK_RE.search("PBoC")
    assert brain_policy_rates_tool._UNCOVERED_BANK_RE.search("Banxico")


def test_japon_a_secas_enruta_a_boj(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿cuál es el tipo de Japón?"))
    assert answer is not None
    assert "Banco de Japón" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer


def test_abreviatura_boj_sola_enruta_a_boj(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto está el tipo del BOJ?"))
    assert answer is not None
    assert "Banco de Japón" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer


def test_boj_en_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_policy_rates_question("what is the Bank of Japan rate?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "official Basic Discount Rate 1.5% in force since 2026-09-24" in answer.answer
    assert "boj.or.jp" in answer.sources[0]["url"]


def test_boj_caido_se_declara(monkeypatch, live_ok):
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boj", _down)
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?"))
    assert answer is not None
    assert "BCE" in answer.answer and "Fed" in answer.answer
    assert "Banco de Japón**:" not in answer.answer
    assert "el Banco de Japón no responde" in answer.answer


def test_boc_nombrado_responde_solo_boc(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto está el tipo del Banco de Canadá?"))
    assert answer is not None
    assert "tipo objetivo a un día 2,5% al 2026-12-08" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer
    assert "Banco de Japón" not in answer.answer
    assert "aún no tiene fuente" not in answer.answer
    assert "bankofcanada.ca" in answer.sources[0]["url"]


def test_canada_a_secas_enruta_a_boc(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿cuál es el tipo de Canadá?"))
    assert answer is not None
    assert "Banco de Canadá" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer


def test_boc_en_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_policy_rates_question("what is the Bank of Canada rate?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "target overnight rate 2.5% as of 2026-12-08" in answer.answer
    assert "bankofcanada.ca" in answer.sources[0]["url"]


def test_boc_caido_se_declara(monkeypatch, live_ok):
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boc", _down)
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?"))
    assert answer is not None
    assert "BCE" in answer.answer and "Fed" in answer.answer
    assert "Banco de Canadá**:" not in answer.answer
    assert "el Banco de Canadá no responde" in answer.answer


def test_rba_nombrado_responde_solo_rba(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto está el tipo del Banco de Australia?"))
    assert answer is not None
    assert "cash rate objetivo 4,85% anunciado el 2026-11-04" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer
    assert "Banco de Canadá" not in answer.answer
    assert "aún no tiene fuente" not in answer.answer
    assert "rba.gov.au" in answer.sources[0]["url"]


def test_australia_a_secas_enruta_a_rba(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿cuál es el tipo de Australia?"))
    assert answer is not None
    assert "Reserva de Australia" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer


def test_rba_en_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_policy_rates_question("what is the Reserve Bank of Australia rate?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "cash rate target 4.85% announced 2026-11-04" in answer.answer
    assert "rba.gov.au" in answer.sources[0]["url"]


def test_rba_caido_se_declara(monkeypatch, live_ok):
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_rba", _down)
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?"))
    assert answer is not None
    assert "BCE" in answer.answer and "Fed" in answer.answer
    assert "Reserva de Australia**:" not in answer.answer
    assert "el Banco de la Reserva de Australia no responde" in answer.answer


def test_pboc_nombrado_responde_solo_pboc(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto está el tipo del Banco de China?"))
    assert answer is not None
    assert "LPR) 3% a 1 año y 3,5% a 5 años, fijación del 2026-11-20" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer
    assert "Banco de Canadá" not in answer.answer
    assert "aún no tiene fuente" not in answer.answer
    assert "chinamoney.com.cn" in answer.sources[0]["url"]


def test_china_a_secas_enruta_a_pboc(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿cuál es el tipo de China?"))
    assert answer is not None
    assert "Banco Popular de China" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer


def test_pboc_en_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_policy_rates_question("what is the People's Bank of China rate?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "loan prime rate (LPR) 3% 1-year and 3.5% 5-year, fixing of 2026-11-20" in answer.answer
    assert "chinamoney.com.cn" in answer.sources[0]["url"]


def test_pboc_caido_se_declara(monkeypatch, live_ok):
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_pboc", _down)
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?"))
    assert answer is not None
    assert "BCE" in answer.answer and "Fed" in answer.answer
    assert "Banco Popular de China**:" not in answer.answer
    assert "el Banco Popular de China no responde" in answer.answer


def test_boe_caido_se_declara(monkeypatch, live_ok):
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boe", _down)
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?"))
    assert answer is not None
    assert "BCE" in answer.answer and "Fed" in answer.answer
    assert "Banco de Inglaterra**:" not in answer.answer
    assert "el Banco de Inglaterra no responde" in answer.answer


def test_todas_caidas_fail_closed(monkeypatch, live_ok):
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_ecb", _down)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_fed", _down)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boe", _down)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boj", _down)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_boc", _down)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_rba", _down)
    monkeypatch.setattr(brain_policy_rates_tool, "_fetch_pboc", _down)
    sink: list[str] = []
    token = LIVE_FAILURES.set(sink)
    try:
        assert asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert sink == ["los tipos oficiales de los bancos centrales"]


def test_sin_llamadas_en_vivo_no_enruta(monkeypatch):
    monkeypatch.setattr(brain_policy_rates_tool, "_live_calls_allowed", lambda: False)
    assert asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de interés?")) is None


def test_cableado_en_chat_service():
    import inspect

    from app.services import chat_service

    assert "answer_policy_rates_question" in inspect.getsource(chat_service)


# --- Fetchers en vivo (transporte simulado) ----------------------------------


class _FakeResp:
    def __init__(self, payload, text=""):
        self._payload = payload
        self.text = text

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload

    @property
    def content(self):
        return self.text.encode("cp932", errors="ignore")


class _FakeHTTP:
    def __init__(self, payload, text=""):
        self._payload = payload
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, params=None):
        return _FakeResp(self._payload, self._text)


def test_fetch_fed_ok(monkeypatch):
    payload = {
        "refRates": [
            {"effectiveDate": "2026-12-08", "targetRateFrom": 3.75, "targetRateTo": 4.0, "percentRate": 3.89}
        ]
    }
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP(payload))
    assert asyncio.run(brain_policy_rates_tool._fetch_fed()) == ("2026-12-08", 3.75, 4.0, 3.89)


def test_fetch_fed_payload_vacio_o_malo(monkeypatch):
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({"refRates": []})
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_fed()) is None
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTP({"refRates": [{"effectiveDate": "x"}]}),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_fed()) is None


def test_fetch_fed_fuente_caida(monkeypatch):
    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_policy_rates_tool._fetch_fed()) is None


class _FakeEcbData:
    async def last(self, flow, series_key, n=1):
        from app.services.connectors.ecb_data import EcbObservation

        assert flow == "FM"
        value = 2.15 if "MRR" in series_key else 2.00
        return [EcbObservation(key=f"FM.{series_key}", period="2026-10-30", value=value, status=None)]


def test_fetch_ecb_ok(monkeypatch):
    monkeypatch.setattr(brain_policy_rates_tool, "EcbDataClient", _FakeEcbData)
    assert asyncio.run(brain_policy_rates_tool._fetch_ecb()) == [
        ("MRR", "2026-10-30", 2.15),
        ("DFR", "2026-10-30", 2.00),
    ]


def test_fetch_ecb_fuente_caida(monkeypatch):
    class _Down:
        async def last(self, flow, series_key, n=1):
            raise RuntimeError("BCE caído en el test")

    monkeypatch.setattr(brain_policy_rates_tool, "EcbDataClient", _Down)
    assert asyncio.run(brain_policy_rates_tool._fetch_ecb()) is None


def test_fetch_ecb_serie_vacia(monkeypatch):
    class _Empty:
        async def last(self, flow, series_key, n=1):
            return []

    monkeypatch.setattr(brain_policy_rates_tool, "EcbDataClient", _Empty)
    assert asyncio.run(brain_policy_rates_tool._fetch_ecb()) is None


# --- Pins del NO-FAV de #7459 (2026-12-10) ------------------------------------


def test_ejemplos_del_docstring_enrutan(monkeypatch, live_ok):
    # El docstring promete estas dos preguntas: la regex debe casarlas.
    answer = asyncio.run(answer_policy_rates_question("¿cuál es el tipo del BCE?"))
    assert answer is not None
    assert "BCE" in answer.answer and "Fed" not in answer.answer
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    answer = asyncio.run(answer_policy_rates_question("what is the Fed rate?"))
    assert answer is not None
    assert "Fed" in answer.answer and "ECB" not in answer.answer


def test_producto_del_usuario_excluido_por_alternativa(live_ok):
    # Cada alternativa de producto pineada: sin ella la pregunta enrutaría
    # y respondería los tipos oficiales a una pregunta del producto.
    assert asyncio.run(answer_policy_rates_question("¿cuál es el tipo de interés de mi préstamo?")) is None
    assert asyncio.run(answer_policy_rates_question("¿cuál es el tipo de interés de mi crédito?")) is None
    assert asyncio.run(answer_policy_rates_question("what is the interest rate on my loan?")) is None


def test_banco_no_cubierto_declara_la_cobertura(live_ok):
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto están los tipos de Banxico?"))
    assert answer is not None
    assert "BCE" in answer.answer and "Fed" in answer.answer
    assert (
        "cubro el BCE, la Fed, el Banco de Inglaterra, el Banco de Japón, el Banco de Canadá, "
        "el Banco de la Reserva de Australia y el Banco Popular de China" in answer.answer
    )
    assert "Banxico" in answer.answer


def test_banco_no_cubierto_declara_la_cobertura_en_ingles(monkeypatch, live_ok):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_policy_rates_question("what is the Banxico rate?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert (
        "I cover the ECB, the Fed, the Bank of England, the Bank of Japan, the Bank of Canada, "
        "the Reserve Bank of Australia and the People's Bank of China" in answer.answer
    )
    assert "Banxico" in answer.answer


def test_fetch_boe_ok(monkeypatch):
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTP({}, "01 Dec 2026,4\n08 Dec 2026,4"),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_boe()) == ("08 Dec 2026", 4.0)


def test_fetch_boe_vacio_o_malo(monkeypatch):
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({}, ""))
    assert asyncio.run(brain_policy_rates_tool._fetch_boe()) is None
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({}, "08 Dec 2026,no-es-numero")
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_boe()) is None


def test_fetch_boj_ok(monkeypatch):
    csv = "基準割引率および基準貸付利率\nEffective Date\n2026.06.17,1.25\n2026.09.24,1.5\n2026,9.9\n"
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({}, csv))
    assert asyncio.run(brain_policy_rates_tool._fetch_boj()) == ("2026-09-24", 1.5)


def test_fetch_boj_vacio_o_malo(monkeypatch):
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({}, ""))
    assert asyncio.run(brain_policy_rates_tool._fetch_boj()) is None
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({}, "2026.09.24,no-es-numero")
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_boj()) is None


def test_fetch_boj_fuente_caida(monkeypatch):
    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_policy_rates_tool._fetch_boj()) is None


def test_fetch_boc_ok(monkeypatch):
    payload = {
        "observations": [
            {"d": "2026-12-08", "V39079": {"v": "2.50"}},
            {"d": "2026-12-07", "V39079": {"v": "2.50"}},
        ]
    }
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP(payload))
    assert asyncio.run(brain_policy_rates_tool._fetch_boc()) == ("2026-12-08", 2.5)


def test_fetch_boc_vacio_o_malo(monkeypatch):
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({"observations": []})
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_boc()) is None
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTP({"observations": [{"d": "2026-12-08"}]}),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_boc()) is None
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTP({"observations": [{"d": "2026-12-08", "V39079": {"v": "no-es-numero"}}]}),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_boc()) is None


def test_fetch_boc_fuente_caida(monkeypatch):
    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_policy_rates_tool._fetch_boc()) is None


def test_abreviatura_boe_sola_enruta_a_boe(live_ok):
    # Residual de #7483: «BOE» a secas caía en la genérica con los tres.
    answer = asyncio.run(answer_policy_rates_question("¿a cuánto está el tipo del BOE?"))
    assert answer is not None
    assert "Banco de Inglaterra" in answer.answer
    assert "BCE" not in answer.answer and "Fed" not in answer.answer


def _xlsx_bytes(rows):
    import io

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Data"
    sheet.append(["A2 RESERVE BANK OF AUSTRALIA", None, None])
    sheet.append(["Title", "Change in Cash Rate Target", "New Cash Rate Target"])
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class _FakeHTTPBytes:
    def __init__(self, content):
        self._content = content

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, params=None):
        content = self._content

        class _Resp:
            def raise_for_status(self):
                return None

            @property
            def content(self):
                return content

        return _Resp()


def test_fetch_rba_ok(monkeypatch):
    import datetime as dt

    payload = _xlsx_bytes(
        [
            (dt.datetime(2026, 9, 30), 0.25, 4.6),
            (dt.datetime(2026, 11, 4), 0.25, 4.85),
        ]
    )
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTPBytes(payload))
    assert asyncio.run(brain_policy_rates_tool._fetch_rba()) == ("2026-11-04", 4.85)


def test_fetch_rba_vacio_o_malo(monkeypatch):
    import datetime as dt

    # Sin filas con fecha: la guarda de vacío devuelve None.
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTPBytes(_xlsx_bytes([("texto sin fecha", None, None)])),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_rba()) is None
    # Fila con fecha pero sin columna de objetivo: no se inventa cifra.
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTPBytes(_xlsx_bytes([(dt.datetime(2026, 11, 4), 0.25, None)])),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_rba()) is None
    # Bytes corruptos: parseo fail-closed.
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTPBytes(b"esto no es un xlsx"),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_rba()) is None
    # Objetivo no numérico: None.
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTPBytes(_xlsx_bytes([(dt.datetime(2026, 11, 4), 0.25, "no-es-numero")])),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_rba()) is None


def test_fetch_rba_salta_fila_sin_objetivo(monkeypatch):
    import datetime as dt

    # Última fila con fecha pero SIN objetivo: se toma la anterior válida,
    # no se devuelve None habiendo dato (pineado: la guarda row[2] es de
    # comportamiento, no redundante).
    payload = _xlsx_bytes(
        [
            (dt.datetime(2026, 9, 30), 0.25, 4.6),
            (dt.datetime(2026, 11, 4), 0.25, None),
        ]
    )
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTPBytes(payload))
    assert asyncio.run(brain_policy_rates_tool._fetch_rba()) == ("2026-09-30", 4.6)


def test_fetch_rba_fuente_caida(monkeypatch):
    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_policy_rates_tool._fetch_rba()) is None


def test_fetch_pboc_ok(monkeypatch):
    payload = {
        "records": [
            {"showDateCN": "2026-11-20", "1Y": "3.00", "5Y": "3.50"},
            {"showDateCN": "2026-10-20", "1Y": "3.00", "5Y": "3.50"},
        ]
    }
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP(payload))
    assert asyncio.run(brain_policy_rates_tool._fetch_pboc()) == ("2026-11-20", 3.0, 3.5)


def test_fetch_pboc_pide_ventana_de_45_dias(monkeypatch):
    # La API exige startDate/endDate; con una ventana de 0 días (mutante)
    # un cambio de LPR a mitad de mes quedaría fuera: pineada la ventana.
    import datetime as dt

    captured = {}

    class _SpyHTTP:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None):
            captured["params"] = params
            return _FakeResp({"records": [{"showDateCN": "2026-11-20", "1Y": "3.00", "5Y": "3.50"}]})

    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", _SpyHTTP)
    assert asyncio.run(brain_policy_rates_tool._fetch_pboc()) == ("2026-11-20", 3.0, 3.5)
    start = dt.date.fromisoformat(captured["params"]["startDate"])
    end = dt.date.fromisoformat(captured["params"]["endDate"])
    assert (end - start).days == 45
    assert end == dt.date.today()


def test_fetch_pboc_vacio_o_malo(monkeypatch):
    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", lambda **kw: _FakeHTTP({"records": []}))
    assert asyncio.run(brain_policy_rates_tool._fetch_pboc()) is None
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTP({"records": [{"showDateCN": "2026-11-20"}]}),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_pboc()) is None
    monkeypatch.setattr(
        brain_policy_rates_tool.httpx,
        "AsyncClient",
        lambda **kw: _FakeHTTP(
            {"records": [{"showDateCN": "2026-11-20", "1Y": "no-es-numero", "5Y": "3.5"}]}
        ),
    )
    assert asyncio.run(brain_policy_rates_tool._fetch_pboc()) is None


def test_fetch_pboc_fuente_caida(monkeypatch):
    class _Down:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            raise RuntimeError("red caída en el test")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(brain_policy_rates_tool.httpx, "AsyncClient", _Down)
    assert asyncio.run(brain_policy_rates_tool._fetch_pboc()) is None


# --- Pregunta conceptual pura: la responde el glosario ------------------------


def test_concepto_es_none(live_ok):
    for pregunta in (
        "qué es el riesgo de tipo de interés",
        "qué es el tipo oficial",
        "qué son los tipos de interés",
        "qué significa policy rate",
        "definition of bank rate",
        "what does policy rate mean",
    ):
        assert asyncio.run(answer_policy_rates_question(pregunta)) is None, pregunta

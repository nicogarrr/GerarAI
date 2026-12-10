"""Herramienta macro del Cerebro: en vivo, determinista y fail-closed.

Los tests nunca salen a red: la guarda de entorno se activa y las fuentes
registradas se sustituyen por dobles. Se verifica el enrutado por pregunta,
la cita fuente+periodo por cifra, la propagación de avisos degradados y el
fail-closed (todas caídas => None y aviso LIVE_FAILURES; una caída => se
declara en la respuesta).
"""

import asyncio

import pytest

from app.services import brain_macro_tools
from app.services.brain_live_tools import LIVE_FAILURES
from app.services.brain_macro_tools import answer_macro_question

EUROSTAT_OK = {
    "status": "ok",
    "indicators": [
        {
            "id": "paro_area_euro",
            "nombre": "Tasa de paro, área euro",
            "unidad": "% de la población activa",
            "fuente": "Eurostat",
            "fuente_url": "https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table",
            "valor": 6.4,
            "periodo": "2026-09",
            "periodo_texto": "septiembre de 2026",
            "estado": "ok",
            "aviso": None,
        }
    ],
}

ECB_OK = {
    "status": "ok",
    "indicators": [
        {
            "id": "tipo_bce_mro",
            "nombre": "Tipo de las operaciones principales de financiación",
            "unidad": "%",
            "fuente": "BCE",
            "fuente_url": "https://data.ecb.europa.eu/data/datasets/FM",
            "valor": 2.15,
            "periodo": "2026-12-05",
            "estado": "ok",
            "aviso": None,
        }
    ],
}


@pytest.fixture(autouse=True)
def _allow_live(monkeypatch):
    monkeypatch.setattr(brain_macro_tools, "_live_calls_allowed", lambda: True)


TREASURY_OK = {
    "status": "ok",
    "indicators": [
        {
            "id": "treasury_10y",
            "nombre": "Bono del Tesoro de EE. UU. a 10 años",
            "unidad": "% anual (tipo nominal)",
            "fuente": "US Department of the Treasury",
            "fuente_url": "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve",
            "valor": 4.21,
            "periodo": "2026-12-09",
            "estado": "ok",
            "aviso": None,
        }
    ],
}

BLS_OK = {
    "status": "ok",
    "indicators": [
        {
            "id": "bls_paro",
            "nombre": "Tasa de paro, EE. UU.",
            "unidad": "% de la población activa",
            "fuente": "Bureau of Labor Statistics",
            "fuente_url": "https://www.bls.gov",
            "valor": 4.4,
            "periodo": "2026-11",
            "estado": "ok",
            "aviso": None,
        }
    ],
}


# Relleno mínimo para el resto de fuentes del panorama general.
def _one_indicator(source_id: str, nombre: str) -> dict:
    return {
        "status": "ok",
        "indicators": [
            {
                "id": f"{source_id}_1",
                "nombre": nombre,
                "unidad": "%",
                "fuente": nombre,
                "fuente_url": "https://example.test/source",
                "valor": 1.0,
                "periodo": "2026-11",
                "estado": "ok",
                "aviso": None,
            }
        ],
    }


@pytest.fixture
def fake_fetchers(monkeypatch):
    """Dobles por fuente; un test puede sustituir uno por una excepción."""
    payloads = {
        "eurostat": EUROSTAT_OK,
        "ecb": ECB_OK,
        "treasury": TREASURY_OK,
        "bls": BLS_OK,
        "nyfed": _one_indicator("nyfed", "SOFR"),
        "bea": _one_indicator("bea", "BEA"),
        "oecd": _one_indicator("oecd", "OCDE"),
    }

    def resolve(spec):
        async def fetch():
            payload = payloads[spec.id]
            if isinstance(payload, Exception):
                raise payload
            return payload

        return fetch

    monkeypatch.setattr(brain_macro_tools, "resolve_fetcher", resolve)
    return payloads


def test_bce_question_cites_figure_period_and_source(fake_fetchers):
    response = asyncio.run(answer_macro_question("¿A cuánto está el tipo del BCE?"))
    assert response is not None
    assert "2.15" in response.answer
    assert "2026-12-05" in response.answer
    assert "BCE" in response.answer
    assert response.llm_trace["path"] == "macro_live"
    assert response.llm_trace["provider_calls"] == 0
    assert response.sources[0]["url"].startswith("https://data.ecb.europa.eu/")
    # Una pregunta del BCE no arrastra Eurostat.
    assert "paro" not in response.answer


def test_eurostat_question_uses_eurostat_only(fake_fetchers):
    response = asyncio.run(answer_macro_question("¿Cuál es el paro del área euro?"))
    assert "6.4" in response.answer
    assert "septiembre de 2026" in response.answer
    assert "Eurostat" in response.answer
    assert "BCE" not in response.answer


def test_eu_panorama_question_uses_only_european_sources(fake_fetchers):
    response = asyncio.run(answer_macro_question("Dame el contexto macro europeo"))
    assert "BCE" in response.answer
    assert "Eurostat" in response.answer
    assert "Treasury" not in response.answer


def test_general_panorama_question_uses_every_panorama_source(fake_fetchers):
    response = asyncio.run(answer_macro_question("Dame el contexto macro"))
    assert "BCE" in response.answer
    assert "Eurostat" in response.answer
    assert "Treasury" in response.answer
    assert "Bureau of Labor Statistics" in response.answer


def test_treasury_question_cites_figure_period_source_and_url(fake_fetchers):
    response = asyncio.run(answer_macro_question("¿A cómo está el bono del Tesoro de EE. UU. a 10 años?"))
    assert response is not None
    assert "4.21" in response.answer
    assert "2026-12-09" in response.answer
    assert "US Department of the Treasury" in response.answer
    assert response.sources[0]["url"].startswith("https://home.treasury.gov/")
    assert response.llm_trace["path"] == "macro_live"
    assert response.llm_trace["provider_calls"] == 0
    # Una pregunta del Tesoro no arrastra al BCE.
    assert "BCE" not in response.answer


def test_us_unemployment_question_uses_bls_only(fake_fetchers):
    response = asyncio.run(answer_macro_question("¿Cómo está el paro en Estados Unidos?"))
    assert response is not None
    assert "4.4" in response.answer
    assert "Bureau of Labor Statistics" in response.answer
    assert "Eurostat" not in response.answer


def test_stale_figure_keeps_warning_visible(fake_fetchers):
    fake_fetchers["ecb"] = {
        "status": "partial",
        "indicators": [
            {
                **ECB_OK["indicators"][0],
                "estado": "desfasado",
                "aviso": "Dato desfasado: el último periodo publicado es 2026-12-05.",
            }
        ],
    }
    response = asyncio.run(answer_macro_question("¿tipo del BCE?"))
    assert "2.15" in response.answer
    assert "Dato desfasado" in response.answer


def test_source_down_is_declared_never_invented(fake_fetchers):
    fake_fetchers["ecb"] = {
        "status": "unavailable",
        "indicators": [
            {
                "id": "tipo_bce_mro",
                "nombre": "Tipo de las operaciones principales de financiación",
                "unidad": "%",
                "fuente": "BCE",
                "fuente_url": "https://data.ecb.europa.eu/data/datasets/FM",
                "valor": None,
                "periodo": None,
                "estado": "no_disponible",
                "aviso": "El BCE no responde ahora mismo. No se muestra ninguna cifra.",
            }
        ],
    }
    response = asyncio.run(answer_macro_question("¿tipo del BCE?"))
    assert response is not None
    assert "El BCE no responde ahora mismo" in response.answer
    assert "None" not in response.answer


def test_all_sources_down_fails_closed_to_saved_route(fake_fetchers):
    fake_fetchers["ecb"] = RuntimeError("boom")
    sink = []
    token = LIVE_FAILURES.set(sink)
    try:
        response = asyncio.run(answer_macro_question("¿tipo del BCE?"))
    finally:
        LIVE_FAILURES.reset(token)
    assert response is None
    assert sink == ["las fuentes macro oficiales"]


def test_one_source_down_is_declared_in_mixed_answer(fake_fetchers):
    fake_fetchers["ecb"] = RuntimeError("boom")
    response = asyncio.run(answer_macro_question("Dame el contexto macro europeo"))
    assert response is not None
    assert "Eurostat" in response.answer
    assert "BCE no responde ahora mismo" in response.answer


def test_non_macro_question_is_none(fake_fetchers):
    assert asyncio.run(answer_macro_question("precio de AAPL")) is None
    # El tipo oficial de la Fed no tiene fuente registrada: ruta normal.
    assert asyncio.run(answer_macro_question("¿qué hará la Fed?")) is None
    # «cotización» NO es el informe COT (frontera de palabra pineada).
    assert asyncio.run(answer_macro_question("¿cuál es la cotización de ASTS?")) is None


def test_guard_off_is_none(monkeypatch, fake_fetchers):
    monkeypatch.setattr(brain_macro_tools, "_live_calls_allowed", lambda: False)
    assert asyncio.run(answer_macro_question("¿tipo del BCE?")) is None


def test_chat_service_routes_macro_questions(monkeypatch, fake_fetchers):
    # Cableado: /api/chat (ChatService._answer_impl) intenta la herramienta
    # macro tras las herramientas en vivo y antes del resto de rutas.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base
    from app.services.chat_service import ChatService

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        response = asyncio.run(ChatService().answer(db, "¿A cuánto está el tipo del BCE?", "portfolio", None))
    assert "2.15" in response.answer
    assert response.llm_trace["path"] == "macro_live"


def test_chat_service_routes_us_treasury_question_to_live_source(monkeypatch, fake_fetchers):
    # Cableado de una fuente USA nueva: la pregunta llega al chat y vuelve
    # con cifra, periodo y fuente oficial, sin LLM.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base
    from app.services.chat_service import ChatService

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        response = asyncio.run(
            ChatService().answer(
                db, "¿A cómo está el bono del Tesoro de EE. UU. a 10 años?", "portfolio", None
            )
        )
    assert "4.21" in response.answer
    assert "US Department of the Treasury" in response.answer
    assert response.llm_trace["path"] == "macro_live"

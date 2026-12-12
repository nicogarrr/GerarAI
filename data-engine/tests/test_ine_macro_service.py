"""INE al Cerebro: contrato macro sobre Tempus, flag apagado, sin red."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from app.core.local_date import local_today
from app.services.connectors.ine import IneClient
from app.services.ine_macro_service import SERIES, get_ine_indicators
from app.services.macro_source_registry import sources_for_question


def _payload(code: str, days_ago: int, value: float | None) -> bytes:
    fecha = datetime.combine(local_today() - timedelta(days=days_ago), datetime.min.time(), tzinfo=UTC)
    return json.dumps(
        [{"COD": code, "Nombre": f"Serie {code}", "Data": [{"Fecha": int(fecha.timestamp() * 1000), "Valor": value}]}]
    ).encode()


def _client(values: dict[str, tuple[int, float | None]]) -> IneClient:
    def opener(url: str) -> bytes:
        code = url.rsplit("/", 1)[-1].split("?")[0]
        days_ago, value = values[code]
        return _payload(code, days_ago, value)

    return IneClient(opener=opener)


def test_flag_apagado_no_toca_red_y_se_abstiene(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GERARAI_INE_MACRO_ENABLED", raising=False)

    def opener(url: str) -> bytes:  # pragma: no cover - no debe llamarse
        raise AssertionError("no debe tocar la red con el flag apagado")

    out = asyncio.run(get_ine_indicators(IneClient(opener=opener)))
    assert out["status"] == "unavailable"
    assert [i["id"] for i in out["indicators"]] == [s.id for s in SERIES]
    for indicator in out["indicators"]:
        assert indicator["valor"] is None
        assert indicator["estado"] == "no_disponible"
        assert "GERARAI_INE_MACRO_ENABLED" in indicator["aviso"]
        assert indicator["fuente"] == "INE"
        assert indicator["atribucion"] == "Fuente: INE"


def test_encendido_cumple_contrato_con_procedencia_y_fecha(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GERARAI_INE_MACRO_ENABLED", "1")
    client = _client({"IPC290750": (40, 3.1), "EPA452434": (80, 10.2), "CNTR6654": (80, 2.7)})
    out = asyncio.run(get_ine_indicators(client))
    assert out["status"] == "ok"
    by_id = {i["id"]: i for i in out["indicators"]}
    assert by_id["ine_ipc_anual"]["valor"] == 3.1
    assert by_id["ine_paro_epa"]["valor"] == 10.2
    assert by_id["ine_pib_anual"]["valor"] == 2.7
    for indicator in out["indicators"]:
        assert indicator["estado"] == "ok"
        assert indicator["periodo"] and indicator["periodo_texto"]
        assert indicator["serie"] in indicator["fuente_url"]
        assert indicator["licencia"] == "CC BY 4.0"


def test_ultimo_periodo_nulo_es_sin_datos_sin_rellenar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GERARAI_INE_MACRO_ENABLED", "1")
    client = _client({"IPC290750": (40, None), "EPA452434": (80, 10.2), "CNTR6654": (80, 2.7)})
    out = asyncio.run(get_ine_indicators(client))
    assert out["status"] == "partial"
    ipc = out["indicators"][0]
    assert ipc["estado"] == "sin_datos" and ipc["valor"] is None
    assert "sin valor" in ipc["aviso"]


def test_serie_congelada_se_declara_desfasada(monkeypatch: pytest.MonkeyPatch) -> None:
    # Cambio de base: la serie vieja deja de publicar; la cifra se muestra
    # fechada y con aviso, nunca como dato actual.
    monkeypatch.setenv("GERARAI_INE_MACRO_ENABLED", "1")
    client = _client({"IPC290750": (400, 2.9), "EPA452434": (80, 10.2), "CNTR6654": (80, 2.7)})
    out = asyncio.run(get_ine_indicators(client))
    ipc = out["indicators"][0]
    assert ipc["estado"] == "desfasado" and ipc["valor"] == 2.9
    assert "no lo tomes por el dato actual" in ipc["aviso"]


def test_una_serie_caida_degrada_solo_su_indicador(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GERARAI_INE_MACRO_ENABLED", "1")

    def opener(url: str) -> bytes:
        if "EPA452434" in url:
            raise OSError("sin red")
        code = url.rsplit("/", 1)[-1].split("?")[0]
        return _payload(code, 40, 1.5)

    out = asyncio.run(get_ine_indicators(IneClient(opener=opener)))
    assert out["status"] == "partial"
    paro = next(i for i in out["indicators"] if i["id"] == "ine_paro_epa")
    assert paro["estado"] == "no_disponible" and paro["valor"] is None


def test_routing_macro_espana_llega_al_ine() -> None:
    assert "ine" in [s.id for s in sources_for_question("¿Cuál es el IPC de España?")]
    assert "ine" in [s.id for s in sources_for_question("¿Cómo va el paro de España?")]
    assert "ine" in [s.id for s in sources_for_question("¿Y el PIB de España?")]
    assert "ine" in [s.id for s in sources_for_question("What is Spain's unemployment rate?")]
    # Sin geografía española no se roba la pregunta a otras fuentes.
    assert "ine" not in [s.id for s in sources_for_question("¿Cómo va el paro del área euro?")]

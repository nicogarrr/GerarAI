"""Conector INE: flag apagado por defecto y parseo fail-closed (sin red)."""

from __future__ import annotations

import json

import pytest

from app.services.connectors.ine import (
    IneClient,
    IneDisabled,
    IneError,
    ine_enabled,
    parse_datos_serie,
)

PAYLOAD = [
    {
        "COD": "IPC251856",
        "Nombre": "IPC general",
        "Data": [
            {"Fecha": 1735689600000, "Valor": 2.9},  # 2025-01-01 UTC
            {"Fecha": 1733011200000, "Valor": None},  # 2024-12-01 UTC, hueco
        ],
    }
]


def test_flag_apagado_por_defecto() -> None:
    assert ine_enabled({}) is False
    assert ine_enabled({"GERARAI_INE_MACRO_ENABLED": "0"}) is False
    assert ine_enabled({"GERARAI_INE_MACRO_ENABLED": "1"}) is True


def test_cliente_apagado_no_toca_red(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GERARAI_INE_MACRO_ENABLED", raising=False)

    def opener(url: str) -> bytes:  # pragma: no cover - no debe llamarse
        raise AssertionError("no debe tocar la red con el flag apagado")

    with pytest.raises(IneDisabled):
        IneClient(opener=opener).series("IPC251856")


def test_parseo_con_procedencia_y_hueco_visible() -> None:
    series = parse_datos_serie(PAYLOAD, code="IPC251856")
    assert series.attribution == "Fuente: INE"
    assert series.license == "CC BY 4.0"
    assert [(p.period, p.value) for p in series.points] == [
        ("2024-12-01", None),
        ("2025-01-01", 2.9),
    ]


def test_cod_distinto_o_vacio_falla() -> None:
    with pytest.raises(IneError):
        parse_datos_serie(PAYLOAD, code="OTRO123")
    with pytest.raises(IneError):
        parse_datos_serie([{"COD": "IPC251856", "Data": []}], code="IPC251856")


def test_duplicado_y_valor_no_numerico_fallan() -> None:
    dup = [{"COD": "X1", "Data": [{"Fecha": 1735689600000, "Valor": 1},
                                  {"Fecha": 1735689600000, "Valor": 2}]}]
    with pytest.raises(IneError):
        parse_datos_serie(dup, code="X1")
    bad = [{"COD": "X1", "Data": [{"Fecha": 1735689600000, "Valor": True}]}]
    with pytest.raises(IneError):
        parse_datos_serie(bad, code="X1")


def test_cliente_encendido_usa_opener(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GERARAI_INE_MACRO_ENABLED", "1")
    seen: list[str] = []

    def opener(url: str) -> bytes:
        seen.append(url)
        return json.dumps(PAYLOAD).encode()

    series = IneClient(opener=opener).series("IPC251856", nult=5)
    assert series.points[-1].value == 2.9
    assert seen == ["https://servicios.ine.es/wstempus/js/ES/DATOS_SERIE/IPC251856?nult=5"]

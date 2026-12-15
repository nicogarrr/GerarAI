"""Fronteras de alertas combinadas y cruce de medias."""

from __future__ import annotations

import pytest

from app.services.alertas_combinadas import (
    Condicion,
    cruce_medias,
    enabled,
    evaluar_combinada,
    media_movil,
)


def test_flag_encendido_por_defecto(monkeypatch):
    monkeypatch.delenv("ALERTAS_COMBINADAS_ENABLED", raising=False)
    assert enabled() is True
    monkeypatch.setenv("ALERTAS_COMBINADAS_ENABLED", "false")
    assert enabled() is False


def test_media_movil_sin_datos():
    assert media_movil([1.0, 2.0], 3) is None
    assert media_movil([1.0, 2.0, 3.0], 3) == 2.0
    with pytest.raises(ValueError):
        media_movil([1.0], 0)


def test_cruce_alcista_y_bajista_en_la_ultima_sesion():
    # Larga=3, corta=2: ayer corta<=larga, hoy corta>larga.
    assert cruce_medias([10, 10, 10, 20], corta=2, larga=3) == "alcista"
    assert cruce_medias([20, 20, 20, 10], corta=2, larga=3) == "bajista"


def test_sin_cruce_ni_datos_suficientes():
    assert cruce_medias([10, 11, 12, 13], corta=2, larga=3) is None
    assert cruce_medias([10, 10, 10], corta=2, larga=3) is None  # falta un cierre
    assert cruce_medias([10, 10, 10, 10], corta=2, larga=3) is None  # igualdad no cruza


def test_cruce_rechaza_series_imposibles():
    with pytest.raises(ValueError):
        cruce_medias([10, float("inf"), 10, 10], corta=2, larga=3)
    with pytest.raises(ValueError):
        cruce_medias([10, 0, 10, 10], corta=2, larga=3)
    with pytest.raises(ValueError):
        cruce_medias([10, 10], corta=3, larga=3)


def test_combinada_todas_exige_todo_con_dato():
    condiciones = [Condicion("rsi", "<", 30), Condicion("precio", ">", 100)]
    assert evaluar_combinada(condiciones, {"rsi": 25, "precio": 101})["dispara"] is True
    assert evaluar_combinada(condiciones, {"rsi": 25, "precio": 99})["dispara"] is False
    sin_dato = evaluar_combinada(condiciones, {"rsi": 25})
    assert sin_dato["dispara"] is False
    assert sin_dato["detalle"][1]["estado"] == "sin_dato"


def test_combinada_alguna_y_vacia():
    condiciones = [Condicion("rsi", "<", 30), Condicion("precio", ">", 100)]
    assert evaluar_combinada(condiciones, {"rsi": 25}, modo="alguna")["dispara"] is True
    assert evaluar_combinada([], {"rsi": 25})["dispara"] is False
    assert evaluar_combinada(condiciones, {"rsi": float("nan")}, modo="alguna")["dispara"] is False


def test_condicion_invalida():
    with pytest.raises(ValueError):
        Condicion("rsi", "~", 30)
    with pytest.raises(ValueError):
        Condicion("rsi", "<", float("inf"))
    with pytest.raises(ValueError):
        evaluar_combinada([], {}, modo="mayoria")

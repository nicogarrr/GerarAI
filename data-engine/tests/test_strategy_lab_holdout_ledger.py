"""Libro del holdout: una evaluacion por huella, contaminacion desde la segunda candidata."""
from __future__ import annotations

import pytest

from app.services import strategy_lab_holdout_ledger as h
from app.services import strategy_lab_lote as l

N = 2000
FECHAS = list(range(N))
PRECIOS = {"S0": [100.0 * (1.0005 ** t) for t in range(N)]}


def f_const(fechas, precios, tipos, a, b):
    return [0.001 * (1 if t % 2 == 0 else 2) for t in range(a, b)]


def cand(nombre="a"):
    return l.Candidata(nombre, f_const)


class TestLedger:
    def test_primera_evaluacion_limpia(self):
        led = h.HoldoutLedger()
        out = led.evaluar(cand(), "h1", FECHAS, PRECIOS)
        assert out["estado"] == "ok" and out["orden_holdout"] == 1 and out["contaminado"] is False
        assert h.AVISO_CONTAMINADO not in out["avisos"]
        assert led.evaluaciones() == 1 and led.usado("h1")

    def test_repetir_huella_lanza(self):
        led = h.HoldoutLedger()
        led.evaluar(cand(), "h1", FECHAS, PRECIOS)
        with pytest.raises(h.HoldoutYaUsado):
            led.evaluar(cand(), "h1", FECHAS, PRECIOS)
        assert led.evaluaciones() == 1

    def test_segunda_candidata_contamina(self):
        led = h.HoldoutLedger()
        led.evaluar(cand("a"), "h1", FECHAS, PRECIOS)
        out = led.evaluar(cand("b"), "h2", FECHAS, PRECIOS)
        assert out["contaminado"] is True and out["orden_holdout"] == 2
        assert h.AVISO_CONTAMINADO in out["avisos"]

    def test_fallo_consume_la_evaluacion(self):
        led = h.HoldoutLedger()
        out = led.evaluar(cand(), "h1", FECHAS, PRECIOS, holdout=10)
        assert out["estado"] == "muestra_insuficiente"
        with pytest.raises(h.HoldoutYaUsado):
            led.evaluar(cand(), "h1", FECHAS, PRECIOS)

    def test_excepcion_interna_consume_la_evaluacion(self):
        led = h.HoldoutLedger()
        with pytest.raises(Exception):
            led.evaluar(l.Candidata("mala", f_const), "h1", [], PRECIOS)
        assert led.usado("h1")

    @pytest.mark.parametrize("huella", ["", None, 3])
    def test_huella_invalida(self, huella):
        with pytest.raises(ValueError):
            h.HoldoutLedger().evaluar(cand(), huella, FECHAS, PRECIOS)

    def test_no_muta_el_resultado_base(self):
        led = h.HoldoutLedger()
        led.evaluar(cand("a"), "h1", FECHAS, PRECIOS)
        out = led.evaluar(cand("b"), "h2", FECHAS, PRECIOS)
        base = l.evaluar_holdout(cand("b"), FECHAS, PRECIOS)
        assert h.AVISO_CONTAMINADO not in base["avisos"] and out["metricas"] == base["metricas"]


class TestSerializacion:
    def test_ida_y_vuelta(self):
        led = h.HoldoutLedger()
        led.evaluar(cand("a"), "h1", FECHAS, PRECIOS)
        led.evaluar(cand("b"), "h2", FECHAS, PRECIOS)
        otro = h.HoldoutLedger.from_dict(led.to_dict())
        assert otro.to_dict() == led.to_dict() and otro.usado("h2")
        with pytest.raises(h.HoldoutYaUsado):
            otro.evaluar(cand("a"), "h1", FECHAS, PRECIOS)

    @pytest.mark.parametrize("data", [
        {"version": 2, "entradas": []},
        {"version": 1, "entradas": [{"huella": "x", "orden": 1}, {"huella": "x", "orden": 2}]},
        {"version": 1, "entradas": [{"huella": "x", "orden": 2}]},
    ])
    def test_rechaza_inconsistente(self, data):
        with pytest.raises(ValueError):
            h.HoldoutLedger.from_dict(data)

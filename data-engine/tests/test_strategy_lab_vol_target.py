"""Vol targeting: apalancamiento causal, coste de prestamo y rotacion, y comparacion de Sharpe.

Series sinteticas con varianza exacta (alternancia), sin BD ni datos reales.
"""
from __future__ import annotations

import math

import pytest

from app.services import strategy_lab_vol_target as v

TR = 252


def pat(a, b, n):
    """Alterna a,b: media (a+b)/2 y pstdev |a-b|/2 exactos."""
    return [a if i % 2 == 0 else b for i in range(n)]


class TestLeveragePath:
    def test_sin_historia_todo_none(self):
        assert v.leverage_path([0.01] * 10, window=20) == [None] * 10

    def test_valor_exacto(self):
        path = v.leverage_path(pat(0.01, -0.01, 30), target_vol=0.10, window=20)
        esperado = 0.10 / (0.01 * math.sqrt(TR))
        assert path[:20] == [None] * 20
        assert all(x == pytest.approx(esperado) for x in path[20:])

    def test_tope(self):
        assert v.leverage_path(pat(0.001, -0.001, 25), window=20, max_leverage=2.0)[-1] == 2.0

    def test_varianza_nula_da_none(self):
        r = pat(0.01, -0.01, 20) + [0.005] * 25 + pat(0.01, -0.01, 20)
        path = v.leverage_path(r, window=20)
        assert path[20] is not None
        assert path[40] is None and path[44] is None
        assert path[46] is not None

    def test_causal_el_futuro_no_cambia_el_pasado(self):
        r1 = pat(0.01, -0.01, 60)
        r2 = r1[:]
        r2[50] = -0.05
        p1, p2 = v.leverage_path(r1, window=20), v.leverage_path(r2, window=20)
        assert p1[:51] == p2[:51]
        assert p1[59] != p2[59]


class TestNetSeries:
    def test_valores_exactos(self):
        out, loan, rot = v._net_series([0.01, -0.01, 0.02], [2.0, 2.0, 0.5], 0, 0.04, 0.001)
        diario = 0.04 / TR
        esperado = [2 * 0.01 - diario - 0.001, -2 * 0.01 - diario, 0.5 * 0.02 - 0.0015]
        assert out == pytest.approx(esperado)
        assert loan == pytest.approx(2 * diario)
        assert rot == pytest.approx(0.0025)

    def test_start_respeta_offset(self):
        out, _, _ = v._net_series([9.9, 0.01, 0.02], [1.0, 1.0], 1, 0.0, 0.0)
        assert out == pytest.approx([0.01, 0.02])


class TestVolTarget:
    def test_muestra_insuficiente(self):
        out = v.vol_target(pat(0.01, -0.01, 30), window=20)
        assert out["estado"] == "muestra_insuficiente"
        assert out["n_sesiones"] == 0 and out["base"] is None and out["vol_target"] is None

    def test_todo_sin_varianza(self):
        assert v.vol_target([0.001] * 50, window=20)["estado"] == "muestra_insuficiente"

    def test_exacto_bajo_1x_sin_prestamo(self):
        out = v.vol_target(pat(0.03, -0.01, 320), window=20)
        lev = 0.10 / (0.02 * math.sqrt(TR))
        n = 300
        assert out["estado"] == "ok" and out["n_sesiones"] == n
        apa = out["apalancamiento"]
        for clave in ("media", "max", "min"):
            assert apa[clave] == pytest.approx(lev)
        assert apa["pct_sesiones_sobre_1x"] == 0.0
        assert out["costes_anuales"]["prestamo"] == 0.0
        assert out["costes_anuales"]["rotacion"] == pytest.approx(0.001 * (1 - lev) / (n / TR))
        assert out["base"]["sharpe"] == pytest.approx(0.01 / 0.02 * math.sqrt(TR))
        assert out["base"]["vol_anual"] == pytest.approx(0.02 * math.sqrt(TR))
        # la vol realizada cae al objetivo y el Sharpe neto empeora levemente por la rotacion del primer dia
        assert out["vol_target"]["vol_anual"] == pytest.approx(0.10, abs=1e-3)
        assert out["delta_sharpe_neto"] < 0
        assert out["delta_sharpe_neto"] == pytest.approx(
            out["vol_target"]["sharpe_neto"] - out["base"]["sharpe"])
        # por debajo de 1x el prestamo no muerde: todas las sensibilidades coinciden
        assert len({s["sharpe_neto"] for s in out["sensibilidad_prestamo"]}) == 1

    def test_sobre_1x_prestamo_y_sensibilidad(self):
        out = v.vol_target(pat(0.006, -0.004, 320), window=20, borrow_annual=0.04)
        lev = 0.10 / (0.005 * math.sqrt(TR))
        assert out["apalancamiento"]["media"] == pytest.approx(lev)
        assert out["apalancamiento"]["pct_sesiones_sobre_1x"] == 1.0
        assert out["costes_anuales"]["prestamo"] == pytest.approx((lev - 1) * 0.04)
        assert out["vol_target"]["sharpe_neto"] < out["vol_target"]["sharpe_bruto"]
        sens = [s["sharpe_neto"] for s in out["sensibilidad_prestamo"]]
        assert sens[0] > sens[1] > sens[2] > sens[3]
        assert sens[2] == pytest.approx(out["vol_target"]["sharpe_neto"])

    def test_hueco_de_varianza_nula_se_rellena_y_avisa(self):
        r = pat(0.03, -0.01, 60) + [0.005] * 25 + pat(0.03, -0.01, 60)
        out = v.vol_target(r, window=20)
        assert out["estado"] == "ok" and out["n_sesiones"] == 125
        assert any(a.startswith("6 sesiones") for a in out["avisos"])

    def test_hueco_se_rellena_con_el_ultimo_apalancamiento(self):
        r = pat(0.03, -0.01, 60) + [0.005] * 25 + pat(0.03, -0.01, 60)
        out = v.vol_target(r, window=20)
        # el ultimo apalancamiento definido antes del hueco es > 1 (ventana casi sin varianza);
        # si el relleno fuera 1.0 la media bajaria ~0,04
        levers = v.leverage_path(r, window=20)
        filled, last = [], 1.0
        for x in levers[20:]:
            if x is not None:
                last = x
            filled.append(last)
        assert filled[79 - 20] != pytest.approx(1.0)  # el valor justo antes del hueco no es 1.0
        apa = out["apalancamiento"]
        assert apa["media"] == pytest.approx(sum(filled) / len(filled))
        assert apa["max"] == pytest.approx(max(filled))
        assert apa["min"] == pytest.approx(min(filled))

    def test_defaults_ventana_60_tope_3x(self):
        r = pat(0.001, -0.001, 320)
        path = v.leverage_path(r)
        assert path[:60] == [None] * 60
        assert path[60] == 3.0
        out = v.vol_target(r)
        assert out["n_sesiones"] == 260
        assert out["supuestos"]["ventana"] == 60
        assert out["supuestos"]["apalancamiento_max"] == 3.0
        assert out["apalancamiento"]["max"] == 3.0
        assert out["apalancamiento"]["pct_sesiones_sobre_1x"] == 1.0

    def test_base_sin_varianza_da_sharpe_none(self):
        out = v.vol_target(pat(0.01, -0.01, 20) + [0.005] * 200, window=20)
        assert out["estado"] == "ok"
        assert out["base"]["sharpe"] is None
        assert out["delta_sharpe_neto"] is None

    def test_estructura_y_avisos(self):
        out = v.vol_target(pat(0.03, -0.01, 320), window=20)
        assert out["metodo"] == "vol_targeting_v1"
        assert out["supuestos"]["etiqueta"] == "supuesto editable, no dato de mercado"
        assert out["supuestos"]["prestamo_anual"] == 0.04
        assert len(out["avisos"]) == 5
        assert set(out["costes_anuales"]) == {"prestamo", "rotacion"}

    @pytest.mark.parametrize("kwargs,msg", [
        ({"target_vol": 0.0}, "target_vol"), ({"target_vol": -0.1}, "target_vol"),
        ({"target_vol": 1.5}, "target_vol"), ({"target_vol": True}, "target_vol"),
        ({"target_vol": math.nan}, "target_vol"),
        ({"max_leverage": 0.5}, "max_leverage"), ({"max_leverage": 11.0}, "max_leverage"),
        ({"borrow_annual": -0.01}, "borrow_annual"), ({"borrow_annual": 1.5}, "borrow_annual"),
        ({"rotation_cost": -0.001}, "rotation_cost"), ({"rotation_cost": 0.2}, "rotation_cost"),
        ({"sensitivity": (-0.1,)}, "sensibilidad"), ({"sensitivity": (0.02, math.inf)}, "sensibilidad"),
        ({"sensitivity": (1.5,)}, "sensibilidad"),
    ])
    def test_validacion(self, kwargs, msg):
        with pytest.raises(ValueError, match=f"^{msg} fuera de rango$"):
            v.vol_target(pat(0.01, -0.01, 100), **kwargs)

    @pytest.mark.parametrize("window", [19, 20.5, True])
    def test_validacion_window(self, window):
        with pytest.raises(ValueError, match="^window debe ser un entero >= 20$"):
            v.vol_target(pat(0.01, -0.01, 100), window=window)

    def test_retornos_no_finitos(self):
        with pytest.raises(ValueError, match="^Los retornos deben ser finitos$"):
            v.vol_target([0.01] * 30 + [math.inf])

    def test_limites_aceptados(self):
        out = v.vol_target(pat(0.01, -0.01, 100), target_vol=1.0, max_leverage=10.0,
                           borrow_annual=1.0, rotation_cost=0.1, sensitivity=(1.0,))
        assert out["estado"] == "ok"
        assert v.vol_target(pat(0.01, -0.01, 100), max_leverage=1.0)["estado"] == "ok"

    def test_objetivo_no_por_defecto(self):
        out = v.vol_target(pat(0.03, -0.01, 320), window=20, target_vol=0.05)
        assert out["apalancamiento"]["media"] == pytest.approx(0.05 / (0.02 * math.sqrt(TR)))

    def test_tope_no_por_defecto_y_pct_exacto(self):
        r = pat(0.003, -0.003, 320)  # L sin tope = 2.1
        out = v.vol_target(r, window=20, max_leverage=1.5)
        assert out["apalancamiento"]["max"] == 1.5
        assert out["apalancamiento"]["pct_sesiones_sobre_1x"] == 1.0
        out1 = v.vol_target(r, window=20, max_leverage=1.0)
        assert out1["apalancamiento"]["max"] == 1.0
        assert out1["apalancamiento"]["pct_sesiones_sobre_1x"] == 0.0

    def test_minimo_exacto_de_sesiones(self):
        out = v.vol_target(pat(0.01, -0.01, 40), window=20)
        assert out["estado"] == "ok" and out["n_sesiones"] == 20

    def test_claves_exactas(self):
        out = v.vol_target(pat(0.03, -0.01, 320), window=20)
        assert set(out) == {"metodo", "estado", "supuestos", "n_sesiones", "base", "vol_target",
                            "apalancamiento", "costes_anuales", "delta_sharpe_neto",
                            "sensibilidad_prestamo", "avisos"}
        assert set(out["supuestos"]) == {"vol_objetivo", "ventana", "apalancamiento_max",
                                         "prestamo_anual", "coste_rotacion", "etiqueta"}
        assert set(out["base"]) == {"sharpe", "retorno_anual_aritmetico", "vol_anual"}
        assert set(out["vol_target"]) == {"sharpe_bruto", "sharpe_neto", "retorno_anual_aritmetico",
                                          "vol_anual"}
        assert set(out["apalancamiento"]) == {"media", "max", "min", "pct_sesiones_sobre_1x"}
        assert [s["prestamo_anual"] for s in out["sensibilidad_prestamo"]] == [0.0, 0.02, 0.04, 0.06]
        assert all(set(s) == {"prestamo_anual", "sharpe_neto"} for s in out["sensibilidad_prestamo"])

    def test_retorno_anual_exacto(self):
        out = v.vol_target(pat(0.03, -0.01, 320), window=20)
        lev = 0.10 / (0.02 * math.sqrt(TR))
        n = 300
        assert out["base"]["retorno_anual_aritmetico"] == pytest.approx(0.01 * TR)
        esperado_net = (lev * 0.01 - 0.001 * (1 - lev) / n) * TR
        assert out["vol_target"]["retorno_anual_aritmetico"] == pytest.approx(esperado_net)

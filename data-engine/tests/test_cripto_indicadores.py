"""Indicadores cripto: casos calculables a mano y bordes pineados (sin numeros inventados)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.services import cripto_indicadores as ind
from app.services.connectors import cripto_derivados as der
from app.services.connectors import cripto_spot as spot

FX = Path(__file__).parent / "fixtures" / "cripto_derivados_2026_12_10"
COINS = {c.simbolo: c for c in spot.UNIVERSE}


def test_periodos_declarados_pineados():
    assert (ind.RSI_PERIODOS, ind.MEDIA_CORTA, ind.MEDIA_LARGA) == (14, 20, 50)
    assert (ind.VENTANA_VOLUMEN_HORAS, ind.VENTANA_VOLUMEN_REFERENCIA_HORAS) == (24, 168)


def test_sma_exacta_y_borde():
    assert ind.sma([1, 2, 3, 4], 4) == 2.5
    assert ind.sma([1, 2, 3, 4], 2) == 3.5  # solo los ultimos 2
    assert ind.sma([1, 2, 3], 4) is None  # no llegan los datos
    assert ind.sma([], 1) is None and ind.sma([1, 2], 0) is None


def test_rsi_bucle_suavizado_wilder_pineado():
    """M1: el bucle posterior a la semilla cambia el resultado y debe quedar pineado.

    [0,3,1,5], periodos=2: semilla gan=1,5 per=1; bucle con diff=4 ->
    gan=2,75 per=0,5; RS=5,5 -> 100-100/6,5 = 84,6154. Un mutante que ignora
    los diffs posteriores a la semilla daria 60,0."""
    assert ind.rsi([0, 3, 1, 5], periodos=2) == pytest.approx(100 - 100 / 6.5)


def test_ema_semilla_sma_y_un_paso_exacto():
    # n=2, valores 2 y 4: semilla SMA = 3; un valor mas (8): EMA = 8*(2/3) + 3*(1/3) = 6.333...
    assert ind.ema([2, 4, 8], 2) == pytest.approx(8 * (2 / 3) + 3 * (1 / 3))
    assert ind.ema([2, 4], 2) == 3.0  # con exactamente n valores, la EMA es la semilla
    assert ind.ema([1], 2) is None


def test_rsi_todo_subidas_es_100_todo_bajadas_es_0():
    subiendo = list(range(1, 30))  # 29 subidas seguidas
    bajando = list(range(30, 1, -1))
    assert ind.rsi(subiendo) == 100.0
    assert ind.rsi(bajando) == pytest.approx(0.0, abs=1e-12)
    assert ind.rsi(list(range(1, 15))) is None  # 14 cierres = 13 diffs < periodo+1


def test_rsi_serie_calculable_a_mano():
    # n=1: RSI = 100*gan/(gan+per) sobre UNA diferencia. [1, 4] -> +3 -> 100; [4, 1] -> 0.
    assert ind.rsi([1, 4], periodos=1) == 100.0
    assert ind.rsi([4, 1], periodos=1) == pytest.approx(0.0, abs=1e-12)
    # [0, 3, 1]: gan=3, per=2 -> rs=1.5 -> 100 - 100/2.5 = 60
    assert ind.rsi([0, 3, 1], periodos=2) == pytest.approx(60.0)


def test_rsi_plano_es_100_por_definicion():
    # Sin perdidas y sin ganancias: per == 0 -> 100 por definicion (no hay division posible).
    assert ind.rsi([7] * 20) == 100.0


def test_volumen_relativo_exacto_y_bordes():
    # 168 velas de 1 y 24 velas de 2: referencia = 24; reciente = 48 -> ratio 2.0
    volumenes = [1] * 168 + [2] * 24
    assert ind.volumen_relativo(volumenes) == 2.0
    assert ind.volumen_relativo([1] * 191) is None  # una vela menos de las 192 necesarias
    assert ind.volumen_relativo([0] * 168 + [2] * 24) is None  # referencia 0: sin ratio


def test_indicadores_con_fixture_real_no_inventan_dato():
    # El fixture real trae 3 velas: ni RSI(14) ni medias 20/50 pueden calcularse -> None.
    velas = der.parse_kraken_ohlc(
        json.loads((FX / "kraken_ohlc.json").read_text())["BTC"], COINS["BTC"],
        now=datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
    )
    cierres = [v.cierre for v in velas]
    assert len(velas) == 3
    assert ind.rsi(cierres) is None
    assert ind.sma(cierres, ind.MEDIA_CORTA) is None and ind.ema(cierres, ind.MEDIA_LARGA) is None
    assert ind.sma(cierres, 3) == pytest.approx(sum(float(v.cierre) for v in velas) / 3)


def test_acepta_decimal_de_la_base_de_datos():
    from decimal import Decimal

    assert ind.sma([Decimal("1.5"), Decimal("2.5")], 2) == 2.0
    assert ind.rsi([Decimal(str(x)) for x in range(1, 16)]) == 100.0

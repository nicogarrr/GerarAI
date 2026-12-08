"""Indicadores técnicos: vectores calculados a mano, mínimos declarados, sin relleno."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services.technical_indicators import (
    MACD_MIN_SESSIONS_LINE,
    MACD_MIN_SESSIONS_SIGNAL,
    RANGE_52W_SESSIONS,
    RETURN_WINDOWS,
    RSI_MIN_SESSIONS,
    SMA_PERIODS,
    PricePoint,
    build_snapshot,
    closing_range,
    ema,
    macd,
    period_return,
    rsi,
    sma,
    volume_average,
)


def _series(values: list[float], *, volume: int | None = 1000) -> list[PricePoint]:
    """Serie diaria ascendente sin ajuste, de hoy hacia atrás."""
    last = date(2026, 12, 8)
    count = len(values)
    return [
        PricePoint(day=last - timedelta(days=count - 1 - index), close=value, volume=volume)
        for index, value in enumerate(values)
    ]


# --- SMA --------------------------------------------------------------------


def test_sma_ultimas_n_sesiones():
    # 1..10: las últimas 5 suman 6+7+8+9+10 = 40 -> 8.0; las 10 -> 5.5.
    values = [float(v) for v in range(1, 11)]
    assert sma(values, 5) == 8.0
    assert sma(values, 10) == 5.5


def test_sma_none_si_no_llegan_las_sesiones():
    assert sma([1.0, 2.0, 3.0], 5) is None
    assert sma([], 1) is None


def test_sma_period_invalido():
    with pytest.raises(ValueError):
        sma([1.0], 0)


# --- EMA --------------------------------------------------------------------


def test_ema_semilla_sma_y_paso_manual():
    # period 2: semilla = media(1, 2) = 1.5; luego k = 2/3:
    # 4 * 2/3 + 1.5 * 1/3 = 2.6667 + 0.5 = 3.1667.
    assert ema([1.0, 2.0], 2) == pytest.approx(1.5)
    assert ema([1.0, 2.0, 4.0], 2) == pytest.approx(3.1666667, rel=1e-6)


def test_ema_serie_constante_es_la_constante():
    assert ema([7.0] * 30, 12) == pytest.approx(7.0)


def test_ema_none_sin_semilla():
    assert ema([1.0] * 11, 12) is None


# --- RSI --------------------------------------------------------------------


def test_rsi_vector_mixto_calculado_a_mano():
    # Cambios: +1,-1,+1,+1,-1,+1,+1,-1,+1,+1,-1,+1,+1,-1 -> 9 ganancias, 5 pérdidas.
    # RS = (9/14) / (5/14) = 1.8 -> RSI = 100 - 100/2.8 = 64.2857.
    closes = [10, 11, 10, 11, 12, 11, 12, 13, 12, 13, 14, 13, 14, 15, 14]
    assert rsi([float(c) for c in closes]) == pytest.approx(64.2857143, rel=1e-6)


def test_rsi_suavizado_wilder_un_paso_mas():
    # Un cierre más en 16 (cambio +2): avg_gain = (9/14*13 + 2)/14 = 145/196,
    # avg_loss = (5/14*13)/14 = 65/196 -> RS = 145/65 -> RSI = 100 - 100/(1+145/65).
    closes = [10, 11, 10, 11, 12, 11, 12, 13, 12, 13, 14, 13, 14, 15, 14, 16]
    assert rsi([float(c) for c in closes]) == pytest.approx(69.0476190, rel=1e-6)


def test_rsi_extremos_honestos():
    assert rsi([float(v) for v in range(1, 16)]) == 100.0  # todo subidas
    assert rsi([float(v) for v in range(15, 0, -1)]) == 0.0  # todo bajadas
    assert rsi([5.0] * 15) is None  # plana: ni ganancias ni pérdidas


def test_rsi_minimo_declarado():
    assert RSI_MIN_SESSIONS == 15
    assert rsi([1.0] * 14) is None  # 14 cambios serían 13: no llega
    assert rsi([float(v) for v in range(1, 16)]) is not None


# --- MACD -------------------------------------------------------------------


def test_macd_vector_calculado_a_mano():
    # fast=2, slow=3, signal=2 sobre [1,2,4,8,16,32].
    # EMA2: 1.5; 3.1667; 6.3889; 12.7963; 25.5988.
    # EMA3: semilla 2.3333; 5.1667; 10.5833; 21.2917.
    # Línea: 0.8333; 1.2222; 2.2130; 4.3071.
    # Señal (EMA2 de la línea): semilla 1.0278; 1.8179; 3.4774.
    result = macd([1.0, 2.0, 4.0, 8.0, 16.0, 32.0], fast=2, slow=3, signal=2)
    assert result.line == pytest.approx(4.3070988, rel=1e-6)
    assert result.signal == pytest.approx(3.4773663, rel=1e-6)
    assert result.histogram == pytest.approx(0.8297325, rel=1e-6)


def test_macd_serie_constante_es_cero():
    result = macd([7.0] * MACD_MIN_SESSIONS_SIGNAL)
    assert result.line == pytest.approx(0.0)
    assert result.signal == pytest.approx(0.0)
    assert result.histogram == pytest.approx(0.0)


def test_macd_minimos_por_pieza():
    # Línea sin señal es un resultado honesto a medias: 26 cierres dan línea
    # pero la señal exige 34.
    short = [float(v) for v in range(1, MACD_MIN_SESSIONS_LINE)]
    assert macd(short).line is None
    line_only = [float(v) for v in range(1, MACD_MIN_SESSIONS_LINE + 1)]
    result = macd(line_only)
    assert result.line is not None
    assert result.signal is None
    assert result.histogram is None
    full = [float(v) for v in range(1, MACD_MIN_SESSIONS_SIGNAL + 1)]
    assert macd(full).signal is not None
    assert MACD_MIN_SESSIONS_SIGNAL == 34


def test_macd_periodos_invalidos():
    with pytest.raises(ValueError):
        macd([1.0] * 40, fast=26, slow=12)
    with pytest.raises(ValueError):
        macd([1.0] * 40, fast=12, slow=26, signal=0)


# --- Rango de cierres --------------------------------------------------------


def test_closing_range_ventana_y_sesiones_declaradas():
    result = closing_range([1.0, 5.0, 3.0, 9.0, 2.0], sessions=3)
    assert result is not None
    assert result.high == 9.0
    assert result.low == 2.0
    assert result.sessions == 3  # entraron 3, no las 5 de la serie


def test_closing_range_ventana_mayor_que_la_serie():
    result = closing_range([4.0, 8.0], sessions=RANGE_52W_SESSIONS)
    assert result is not None
    assert result.sessions == 2  # declara que no es un rango anual


def test_closing_range_serie_vacia():
    assert closing_range([], sessions=252) is None


# --- Retornos ---------------------------------------------------------------


def test_period_return_calculo():
    assert period_return([100.0, 110.0], 1) == pytest.approx(0.1)
    assert period_return([50.0, 100.0, 150.0], 2) == pytest.approx(2.0)


def test_period_return_none_sin_base_honesta():
    assert period_return([100.0, 110.0], 2) is None  # faltan sesiones
    assert period_return([0.0, 100.0], 1) is None  # base 0: el ratio no existe
    assert period_return([], 1) is None


# --- Volumen ----------------------------------------------------------------


def test_volume_average_solo_sesiones_con_dato():
    # 19 sesiones con dato + 1 NULL en la ventana de 20: media de las 19.
    volumes = [1000] * 19 + [None]
    assert volume_average(volumes) == pytest.approx(1000.0)
    # Un NULL nunca es un 0: si lo fuera, la media bajaría a 950.
    assert volume_average([1000] * 19 + [None]) != 950.0


def test_volume_average_none_sin_minimo_de_datos():
    assert volume_average([None] * 18 + [100, 200]) is None  # solo 2 con dato
    assert volume_average([]) is None


def test_volume_average_ventana_corta():
    # sessions=3: solo entran las últimas 3; con 3 datos llega al mínimo de 5?
    # No: el mínimo son 5 sesiones con dato, así que None aunque la ventana esté llena.
    assert volume_average([100, 200, 300], sessions=3) is None
    assert volume_average([100, 200, 300, 400, 500], sessions=5) == pytest.approx(300.0)


# --- build_snapshot ----------------------------------------------------------


def test_snapshot_serie_vacia_o_cierre_no_positivo():
    assert build_snapshot([]) is None
    assert build_snapshot(_series([10.0, 0.0])) is None
    assert build_snapshot(_series([10.0, -3.0])) is None
    # Serie ajustada con último ajustado <= 0 aunque el close real sea
    # positivo: la escala de los indicadores está rota, None en bloque.
    base = date(2026, 12, 8)
    adj_zero = [PricePoint(day=base - timedelta(days=2 - i), close=10.0, adj_close=9.5) for i in range(2)]
    adj_zero.append(PricePoint(day=base, close=10.0, adj_close=0.0))
    assert build_snapshot(adj_zero) is None


def test_snapshot_corta_declara_piezas_y_huecos():
    # 30 sesiones: SMA20 y RSI sí; SMA50/200 no; línea MACD sí (>= 26) sin señal;
    # retorno 21 sesiones sí, 63+ no; rango con 30 sesiones declaradas.
    points = _series([float(100 + v) for v in range(30)])
    snap = build_snapshot(points)
    assert snap is not None
    assert snap.sessions == 30
    assert snap.price_field == "close"
    assert set(snap.sma) == set(SMA_PERIODS) == {20, 50, 200}
    assert snap.sma[20] == pytest.approx(sum(float(100 + v) for v in range(10, 30)) / 20)
    assert snap.sma[50] is None
    assert snap.sma[200] is None
    assert snap.rsi is not None
    assert snap.macd.line is not None
    assert snap.macd.signal is None
    assert set(snap.returns) == set(RETURN_WINDOWS) == {21, 63, 126, 252}
    assert snap.returns[21] is not None
    assert snap.returns[63] is None
    assert snap.range_52w is not None
    assert snap.range_52w.sessions == 30


def test_snapshot_price_field_declarado():
    base = date(2026, 12, 8)
    adjusted = [PricePoint(day=base - timedelta(days=2 - i), close=10.0, adj_close=9.5) for i in range(3)]
    snap = build_snapshot(adjusted)
    assert snap is not None
    assert snap.price_field == "adj_close"
    # last_close es el cierre REAL (lo que cotizó); el valor de la serie va aparte.
    assert snap.last_close == 10.0
    assert snap.last_series_value == 9.5


def test_snapshot_ajuste_parcial_usa_close_en_toda_la_serie():
    # Mitad de la ventana con adj_close y mitad sin: mezclar escalas dentro
    # de la serie contaminaría RSI/retornos/MACD; se usa close para TODA.
    base = date(2026, 12, 8)
    points = [PricePoint(day=base - timedelta(days=3 - i), close=10.0, adj_close=9.5) for i in range(2)]
    points += [PricePoint(day=base - timedelta(days=1 - i), close=11.0) for i in range(2)]
    snap = build_snapshot(points)
    assert snap is not None
    assert snap.price_field == "close"
    assert snap.last_close == 11.0
    assert snap.last_series_value == 11.0
    # La serie usa closes reales: el salto artificial de escala (11 vs 9.5
    # ajustados) no existe. 30 puntos (15 a 10 con ajuste + 15 a 11 sin) para
    # que el retorno de 21 sesiones cruce la frontera ajustada/sin ajustar.
    base2 = date(2026, 12, 8)
    grown_points = [
        PricePoint(day=base2 - timedelta(days=29 - i), close=10.0, adj_close=9.5) for i in range(15)
    ] + [PricePoint(day=base2 - timedelta(days=14 - i), close=11.0) for i in range(15)]
    grown = build_snapshot(grown_points)
    assert grown is not None
    assert grown.price_field == "close"
    # 11/10 - 1 con closes; con la mezcla prohibida sería 11/9.5 - 1 = 0.158.
    assert grown.returns[21] == pytest.approx(11.0 / 10.0 - 1.0)


def test_snapshot_valores_no_finitos_dan_none():
    # NaN/inf contaminaría medias y suavizados en cadena: None en bloque.
    assert build_snapshot(_series([10.0, float("nan"), 11.0])) is None
    assert build_snapshot(_series([10.0, float("inf"), 11.0])) is None
    base = date(2026, 12, 8)
    adj_nan = [
        PricePoint(day=base - timedelta(days=1 - i), close=10.0, adj_close=float("nan")) for i in range(2)
    ]
    assert build_snapshot(adj_nan) is None


def test_snapshot_serie_plana_sin_rsi_pero_con_resto():
    snap = build_snapshot(_series([42.0] * 40))
    assert snap is not None
    assert snap.rsi is None  # plana: ni 50 fabricado
    assert snap.sma[20] == pytest.approx(42.0)
    assert snap.returns[21] == pytest.approx(0.0)


def test_snapshot_volumen_ausente_es_none_no_cero():
    points = _series([10.0 + v for v in range(25)], volume=None)
    snap = build_snapshot(points)
    assert snap is not None
    assert snap.volume_avg is None
    assert snap.last_volume is None

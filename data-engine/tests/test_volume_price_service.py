"""Volumen relativo sobre sesiones cerradas del propio emisor. Puro, sin red ni base de datos."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services.volume_price_service import (
    MAX_STALE_DAYS,
    MIN_RATIOS_FOR_P90,
    MIN_SESSIONS,
    PERCENTILE,
    WINDOW,
    Row,
    relative_volume,
)

TODAY = date(2026, 12, 7)


def _rows(volumes, *, closes=None, end=date(2026, 12, 4)):
    """Una fila por dia natural hacia atras desde ``end`` (fines de semana incluidos: da igual)."""
    n = len(volumes)
    closes = closes or [100.0] * n
    return [Row(end - timedelta(days=n - 1 - i), closes[i], volumes[i]) for i in range(n)]


def test_constantes_del_contrato():
    assert (WINDOW, MIN_SESSIONS, PERCENTILE, MIN_RATIOS_FOR_P90) == (20, 10, 90, 60)


def test_ratio_es_ultimo_entre_mediana_de_las_20_previas():
    vols = [100] * 19 + [300] + [200]  # 21 sesiones: previas 20 (mediana 100), ultima 200
    out = relative_volume(_rows(vols), today=TODAY)
    assert out.status == "ok" and out.ratio == 2.0
    assert out.volume == 200 and out.median_prior_volume == 100
    assert out.sessions_used == 20 and out.last_date == date(2026, 12, 4)
    assert out.window_end == date(2026, 12, 3) and out.window_start == date(2026, 11, 14)


def test_usa_mediana_no_media():
    vols = [100] * 19 + [1_000_000] + [200]
    assert relative_volume(_rows(vols), today=TODAY).median_prior_volume == 100


def test_solo_ventana_de_20_previas():
    vols = [1] * 10 + [100] * 20 + [200]  # las 10 primeras quedan fuera de la ventana
    out = relative_volume(_rows(vols), today=TODAY)
    assert out.median_prior_volume == 100 and out.sessions_used == 20


def test_excluye_hoy_y_fechas_futuras():
    rows = _rows([100] * 15 + [200]) + [Row(TODAY, 100.0, 5), Row(TODAY + timedelta(days=1), 100.0, 5)]
    out = relative_volume(rows, today=TODAY)
    assert out.last_date == date(2026, 12, 4) and out.volume == 200


def test_hoy_parcial_no_baja_el_ratio():
    rows = _rows([100] * 15 + [200])
    with_today = relative_volume([*rows, Row(TODAY, 100.0, 1)], today=TODAY)
    assert with_today == relative_volume(rows, today=TODAY)


def test_menos_de_10_previas_es_nd_con_motivo():
    out = relative_volume(_rows([100] * MIN_SESSIONS), today=TODAY)  # 9 previas + ultima
    assert out.status == "nd" and out.reason == "pocas_sesiones" and out.ratio is None
    ok = relative_volume(_rows([100] * (MIN_SESSIONS + 1)), today=TODAY)
    assert ok.status == "ok" and ok.sessions_used == 10


def test_volumen_cero_nulo_o_nan_no_cuenta_como_sesion():
    vols = [100] * 12 + [0, None, float("nan"), 150]
    out = relative_volume(_rows(vols), today=TODAY)
    assert out.sessions_used == 12 and out.ratio == 1.5


def test_ultima_fecha_contradictoria_es_nd_no_se_usa_la_anterior():
    rows = _rows([100] * 15 + [200])
    rows.append(Row(rows[-1].day, 100.0, 999))  # misma fecha, otro volumen
    out = relative_volume(rows, today=TODAY)
    assert out.status == "nd" and out.reason == "ultima_fecha_contradictoria" and out.ratio is None


def test_fecha_intermedia_contradictoria_se_descarta_sin_afectar():
    rows = _rows([100] * 15 + [200])
    rows.append(Row(rows[3].day, 100.0, 999))
    out = relative_volume(rows, today=TODAY)
    assert out.status == "ok" and out.volume == 200 and out.sessions_used == 14


@pytest.mark.parametrize("last", [0, None, float("nan"), -5])
def test_ultimo_volumen_cero_o_ausente_es_nd_no_ratio_cero(last):
    out = relative_volume(_rows([100] * 15 + [last]), today=TODAY)
    assert out.status == "nd" and out.reason == "ultimo_volumen_cero_o_ausente" and out.ratio is None


def test_ultima_sesion_antigua_es_nd_con_su_fecha():
    end = TODAY - timedelta(days=8)
    out = relative_volume(_rows([100] * 16, end=end), today=TODAY)
    assert out.status == "nd" and out.reason == "ultima_sesion_antigua" and out.last_date == end


def test_siete_dias_naturales_todavia_es_vigente():
    out = relative_volume(_rows([100] * 16, end=TODAY - timedelta(days=7)), today=TODAY)
    assert out.status == "ok" and MAX_STALE_DAYS == 7


def test_sin_filas_o_solo_hoy_es_nd():
    assert relative_volume([], today=TODAY).reason == "pocas_sesiones"
    assert relative_volume([Row(TODAY, 1.0, 5)], today=TODAY).reason == "pocas_sesiones"


def test_mediana_cero_es_nd(monkeypatch):
    from app.services import volume_price_service as svc

    monkeypatch.setattr(svc, "median", lambda values: 0)
    out = svc.relative_volume(_rows([100] * 16), today=TODAY)
    assert out.status == "nd" and out.reason == "mediana_cero"


def test_fila_duplicada_identica_no_es_contradiccion():
    rows = _rows([100] * 15 + [200])
    out = relative_volume([*rows, rows[-1]], today=TODAY)
    assert out.volume == 200


def test_cambio_porcentual_contra_la_sesion_anterior():
    closes = [100.0] * 15 + [110.0]
    out = relative_volume(_rows([100] * 16, closes=closes), today=TODAY)
    assert out.change_pct == pytest.approx(10.0)


def test_sin_cierre_valido_no_hay_cambio_pero_si_ratio():
    closes = [100.0] * 15 + [None]
    out = relative_volume(_rows([100] * 16, closes=closes), today=TODAY)
    assert out.change_pct is None and out.ratio == 1.0


def test_dollar_volume_es_mediana_de_cierre_por_volumen():
    closes = [10.0] * 15 + [10.0]
    out = relative_volume(_rows([100] * 16, closes=closes), today=TODAY)
    assert out.median_dollar_volume == 1000.0


def test_sin_cierres_completos_no_hay_dollar_volume():
    closes = [10.0] * 14 + [None, 10.0]
    out = relative_volume(_rows([100] * 16, closes=closes), today=TODAY)
    assert out.median_dollar_volume is None


def _history(n, *, last_volume, last_close):
    """n sesiones previas de volumen 100 con vaivenes de precio +-1 % y una ultima a medida."""
    vols = [100] * n + [last_volume]
    closes = []
    price = 100.0
    for i in range(n):
        price *= 1.01 if i % 2 == 0 else 1 / 1.01
        closes.append(price)
    closes.append(last_close if last_close is not None else closes[-1])
    return _rows(vols, closes=closes)


def test_sin_historial_suficiente_no_hay_umbral_ni_clasificacion():
    out = relative_volume(
        _history(WINDOW + MIN_RATIOS_FOR_P90 - 2, last_volume=500, last_close=None), today=TODAY
    )
    assert out.ratio_p90 is None and out.high_volume is None and out.kind is None


def test_umbral_p90_propio_y_clasificacion():
    n = WINDOW + MIN_RATIOS_FOR_P90 + 10
    rows = _history(n, last_volume=500, last_close=None)
    base = rows[-2].close
    rows[-1] = Row(rows[-1].day, base * 1.10, 500)  # +10 % con 5x el volumen habitual
    out = relative_volume(rows, today=TODAY)
    assert out.ratio_p90 == 1.0 and out.high_volume is True
    assert out.abs_change_p90 is not None and out.change_pct == pytest.approx(10.0)
    assert out.kind == "movimiento_con_volumen"


def test_movimiento_grande_sin_volumen():
    n = WINDOW + MIN_RATIOS_FOR_P90 + 10
    rows = _history(n, last_volume=50, last_close=None)
    rows[-1] = Row(rows[-1].day, rows[-2].close * 1.10, 50)
    out = relative_volume(rows, today=TODAY)
    assert out.high_volume is False and out.kind == "movimiento_sin_volumen"


def test_movimiento_pequeno_es_normal():
    n = WINDOW + MIN_RATIOS_FOR_P90 + 10
    rows = _history(n, last_volume=500, last_close=None)
    rows[-1] = Row(rows[-1].day, rows[-2].close * 1.0001, 500)
    out = relative_volume(rows, today=TODAY)
    assert out.kind == "normal"


def test_percentil_por_rango_mas_cercano():
    from app.services.volume_price_service import _percentile

    assert _percentile([float(i) for i in range(1, 11)], 90) == 9.0
    assert _percentile([float(i) for i in range(1, 12)], 90) == 10.0
    assert _percentile([5.0], 90) == 5.0


def test_historia_acotada_a_250_sesiones():
    rows = _history(400, last_volume=100, last_close=None)
    out = relative_volume(rows, today=TODAY)
    assert out.status == "ok" and out.ratio_p90 == 1.0


def test_ratio_igual_al_umbral_cuenta_como_alto():
    out = relative_volume(
        _history(WINDOW + MIN_RATIOS_FOR_P90 + 5, last_volume=100, last_close=None), today=TODAY
    )
    assert out.ratio == 1.0 and out.ratio_p90 == 1.0 and out.high_volume is True


def test_la_historia_cuenta_hasta_250_sesiones():
    # Picos en el tramo entre 100 y 250 sesiones atras: cuentan para el p90.
    inside = [100] * 50 + [100, 400] * 75 + [100] * 100 + [100]
    assert relative_volume(_rows(inside), today=TODAY).ratio_p90 == 1.6
    # Picos mas viejos que 250 sesiones: no cuentan.
    outside = [100, 400] * 50 + [100] * 300 + [100]
    assert relative_volume(_rows(outside), today=TODAY).ratio_p90 == 1.0

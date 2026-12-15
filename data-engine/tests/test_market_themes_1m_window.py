"""Ventana 1M de Temas: una sola sesion, fechas declaradas, sin mezcla.

Antes un valor cuyo ultimo cierre iba hasta 7 dias por detras de la sesion
contaba con una ventana de ~23 dias y la base podia ir 7 dias antes de la
fecha objetivo (ventana de hasta 37 dias): la media mezclaba ventanas de
distinta longitud bajo la etiqueta «1M» y el payload no declaraba la fecha
base. Estos tests fijan la ventana correcta y honesta.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from app.services import market_themes as mt

SESSION = date(2026, 10, 12)  # lunes; hace un mes: 2026-09-12 (sabado)


def _ts(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 21, tzinfo=UTC).timestamp())


def _candles(points: dict[date, float]) -> dict:
    days = sorted(points)
    return {"s": "ok", "t": [_ts(d) for d in days], "c": [points[d] for d in days]}


def _daily(last: date, end: float, base_1m_day: date, base_1m: float = 100.0) -> dict:
    pts: dict[date, float] = {}
    d = date(2025, 12, 10)
    while d <= last:
        if d.weekday() < 5:
            pts[d] = 100.0
        d += timedelta(days=1)
    pts[date(2025, 12, 31)] = 100.0
    # Sin cierres entre la base elegida y la sesion salvo la propia base:
    # asi la base 1M es exactamente base_1m_day.
    pts = {k: v for k, v in pts.items() if k <= base_1m_day or k == last}
    pts[base_1m_day] = base_1m
    pts[last] = end
    return _candles(pts)


def test_valor_de_la_sesion_anterior_no_cuenta_ni_para_1m_ni_para_ytd():
    # Ultimo cierre el viernes anterior (3 dias antes de la sesion del lunes):
    # antes contaba con una ventana mas corta que un mes.
    viernes = date(2026, 10, 9)
    r = mt.symbol_returns(_daily(viernes, 150.0, date(2026, 9, 11)), SESSION)
    assert r["last_date"] == viernes
    assert r["m1"] is None and r["ytd"] is None


def test_base_1m_como_mucho_4_dias_antes_de_la_fecha_objetivo():
    # Objetivo 2026-09-12 (sabado): base del martes 2026-09-08 (4 dias antes,
    # fin de semana largo) cuenta; la del lunes 2026-09-07 (5 dias) ya es una
    # ventana de mas de un mes y no cuenta.
    ok = mt.symbol_returns(_daily(SESSION, 120.0, date(2026, 9, 8)), SESSION)
    assert round(ok["m1"], 6) == 20.0
    lejos = mt.symbol_returns(_daily(SESSION, 120.0, date(2026, 9, 7)), SESSION)
    assert lejos["m1"] is None
    assert round(lejos["ytd"], 6) == 20.0  # YTD no depende de la base 1M


def test_payload_declara_la_ventana_1m_con_fechas():
    candles = {t: _daily(SESSION, 120.0, date(2026, 9, 11)) for t in ("A", "B", "C")}
    out = mt.compute_themes(candles, [{"id": "t", "name": "T", "tickers": ["A", "B", "C"]}])
    assert out["as_of"] == "2026-10-12"
    # La fecha declarada es la del cierre base real (viernes 11), no la
    # objetivo del calendario (sabado 12, sin cierre): pintar el sabado
    # como inicio de la ventana fechaba mal el 1M.
    assert out["m1_from"] == "2026-09-11" and out["m1_to"] == "2026-10-12"
    assert out["m1_from_earliest"] == out["m1_from_latest"] == "2026-09-11"
    assert out["themes"][0]["m1"] == {"pct": 20.0, "n": 3}
    assert out["status"] == "ok"


def test_actualizacion_parcial_no_mezcla_sesiones():
    # 3 valores ya en la sesion del lunes y 3 aun en la del viernes: la sesion
    # de referencia es la del viernes (mediana) y todos cuentan con esa misma
    # ventana; antes la sesion era el lunes y se promediaban cierres del
    # viernes con cierres del lunes.
    def serie_completa(end: float) -> dict:
        pts: dict[date, float] = {}
        d = date(2025, 12, 10)
        while d <= SESSION:
            if d.weekday() < 5:
                pts[d] = 100.0
            d += timedelta(days=1)
        pts[date(2025, 12, 31)] = 100.0
        pts[SESSION] = end
        return _candles(pts)

    lunes = {t: serie_completa(200.0) for t in ("A", "B", "C")}
    viernes = {t: _daily(date(2026, 10, 9), 120.0, date(2026, 9, 9)) for t in ("D", "E", "F")}
    # Los del lunes tambien tienen cierre del viernes (serie diaria): a 100.
    out = mt.compute_themes(
        {**lunes, **viernes},
        [{"id": "t", "name": "T", "tickers": ["A", "B", "C", "D", "E", "F"]}],
    )
    assert out["as_of"] == "2026-10-09"
    assert out["m1_to"] == "2026-10-09" and out["m1_from"] == "2026-09-09"
    assert out["m1_from_earliest"] == out["m1_from_latest"] == "2026-09-09"
    theme = out["themes"][0]
    assert theme["m1"]["n"] == 6  # nadie queda fuera por la mezcla
    # Media de tres 0 % (cierre del viernes de A/B/C) y tres +20 % (D/E/F).
    assert theme["m1"]["pct"] == 10.0


def test_sin_1m_publicable_el_estado_es_parcial_no_ok():
    # YTD completo pero ningun valor con base de hace un mes.
    candles = {}
    for t in ("A", "B", "C"):
        candles[t] = _candles({date(2025, 12, 31): 100.0, SESSION: 120.0})
    out = mt.compute_themes(candles, [{"id": "t", "name": "T", "tickers": ["A", "B", "C"]}])
    assert out["themes"][0]["ytd"]["pct"] == 20.0
    assert out["themes"][0]["m1"] == {"pct": None, "n": 0}
    assert out["themes"][0]["rank_1m"] is None
    assert out["status"] == "parcial"
    # Sin base 1M en ningun valor no se declara ventana: antes el pie
    # pintaba fechas 1M aunque la vista 1M estuviera vacia.
    assert out["m1_from"] is None and out["m1_to"] is None
    assert out["m1_from_earliest"] is None and out["m1_from_latest"] is None


def test_sin_datos_no_declara_ventana():
    out = mt.compute_themes({}, [{"id": "t", "name": "T", "tickers": ["A"]}])
    assert out["m1_from"] is None and out["m1_to"] is None and out["as_of"] is None


def test_bases_1m_distintas_por_festivo_declaran_rango_y_moda():
    # Dos valores con base el viernes 11 y uno con base el jueves 10 (festivo
    # el viernes en su mercado): la fecha declarada es la mas frecuente y el
    # rango earliest/latest deja ver el desplazamiento.
    candles = {
        "A": _daily(SESSION, 120.0, date(2026, 9, 11)),
        "B": _daily(SESSION, 120.0, date(2026, 9, 11)),
        "C": _daily(SESSION, 120.0, date(2026, 9, 10)),
    }
    out = mt.compute_themes(candles, [{"id": "t", "name": "T", "tickers": ["A", "B", "C"]}])
    assert out["m1_from"] == "2026-09-11"
    assert out["m1_from_earliest"] == "2026-09-10"
    assert out["m1_from_latest"] == "2026-09-11"
    assert out["m1_to"] == "2026-10-12"
    r = mt.symbol_returns(candles["C"], SESSION)
    assert r["m1_base_date"] == date(2026, 9, 10)

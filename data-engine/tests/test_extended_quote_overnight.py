"""Etiqueta overnight solo con barras reales (23/5). Fixtures: Yahoo desde prod, dom 6-dic-2026 21:41 ET."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.services.brain_live_tools import _quote_line
from app.services.dca_watch_card import usable_current_price
from app.services.extended_quote_service import parse_extended_chart

FIXTURES = Path(__file__).parent / "fixtures" / "yahoo_overnight_2026_12_06"
ET = ZoneInfo("America/New_York")
NOW = int(datetime(2026, 12, 6, 21, 41, tzinfo=ET).timestamp())  # dom 21:41 ET


def _node(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())["chart"]["result"][0]


def _with_bar(node: dict, ts: int, close: float) -> dict:
    out = deepcopy(node)
    out["timestamp"].append(ts)
    quote = out["indicators"]["quote"][0]
    for key in quote:
        quote[key].append(close)
    return out


def _et(day: int, hour: int, minute: int = 0, month: int = 12) -> int:
    return int(datetime(2026, month, day, hour, minute, tzinfo=ET).timestamp())


def test_prod_sin_barras_overnight_no_se_etiqueta_overnight():
    # Medido en prod: 0 velas 21:00-04:00 ET, sin marketState ni clave overnight.
    quote = parse_extended_chart("AAPL", _node("AAPL"), NOW)
    assert quote.session == "cerrado"
    assert quote.price_session == "post"
    assert quote.price is not None and quote.timestamp <= _et(4, 20)


def test_con_una_barra_real_overnight_se_etiqueta_con_su_hora():
    node = _with_bar(_node("AAPL"), _et(6, 21, 30), 346.5)
    quote = parse_extended_chart("AAPL", node, NOW)
    assert quote.session == "cerrado"
    assert quote.price_session == "overnight"
    assert quote.price == 346.5 and quote.timestamp == _et(6, 21, 30)
    assert quote.change is None and quote.change_percent is None  # No verified Sunday regular close.


def test_barra_overnight_futura_respecto_a_now_se_ignora():
    node = _with_bar(_node("AAPL"), NOW + 600, 350.0)
    quote = parse_extended_chart("AAPL", node, NOW)
    assert quote.price_session == "post" and quote.price != 350.0


def test_viernes_post_mercado_hasta_las_20_00_et():
    ts = _et(4, 19, 59)
    node = _with_bar(_node("AAPL"), ts, 340.0)
    quote = parse_extended_chart("AAPL", node, NOW)
    assert quote.timestamp == ts and quote.price_session == "post"


# Heuristica de union sin evidencia de sede: la sesion nocturna de Nasdaq es
# 21:00-03:55 ET (ETA2026-72) y la de NYSE Arca 21:00-04:00 ET. El feed no identifica
# la sede de ejecucion de cada barra ni hay calendario de festivos/horarios, asi que
# la ventana 21:00-04:00 ET de domingo a viernes no coincide exactamente con ninguna
# sede; la pausa 20:00-21:00 ET entre semana queda fuera (sin negociacion).
@pytest.mark.parametrize(
    ("ts", "now"),
    [
        (_et(4, 20, 0), NOW),  # viernes 20:00 ET: el post acaba ahi, NO empieza overnight
        (_et(4, 21, 30), NOW),  # viernes noche: no hay sesion 23/5
        (_et(5, 3, 59), NOW),  # sabado de madrugada: no hay sesion
        (_et(5, 21, 30), NOW),  # sabado noche: no hay sesion
        (_et(6, 20, 59), NOW),  # domingo 20:59 ET: pausa de mantenimiento
    ],
)
def test_fuera_del_horario_23_5_nunca_es_overnight(ts, now):
    node = _with_bar(_node("AAPL"), ts, 340.0)
    quote = parse_extended_chart("AAPL", node, now)
    assert quote.price_session != "overnight" and quote.timestamp != ts


@pytest.mark.parametrize(
    ("ts", "now"),
    [
        (_et(6, 21, 0), NOW),  # domingo 21:00 ET: abre la semana 23/5
        (_et(6, 21, 30), NOW),  # domingo noche
        (_et(7, 3, 59), _et(7, 10, 0)),  # lunes de madrugada: cola de la noche del domingo
        (_et(8, 21, 30), _et(8, 23, 0)),  # lunes noche
        (_et(11, 3, 59), _et(11, 10, 0)),  # viernes de madrugada: cola de la noche del jueves
    ],
)
def test_dentro_del_horario_23_5_la_barra_real_es_overnight(ts, now):
    node = _with_bar(_node("AAPL"), ts, 340.0)
    quote = parse_extended_chart("AAPL", node, now)
    assert quote.timestamp == ts and quote.price_session == "overnight"


def test_barra_a_las_04_00_et_es_premercado_no_overnight():
    node = _with_bar(_node("AAPL"), _et(7, 4, 0), 340.0)
    quote = parse_extended_chart("AAPL", node, _et(7, 3, 0) + 7 * 3600)
    assert quote.price_session != "overnight"


def test_otro_mercado_nunca_es_overnight():
    # Mismas barras y limites, pero el mercado no es el de Nueva York: nunca overnight.
    node = _with_bar(_node("AAPL"), _et(6, 21, 30), 346.5)
    node["meta"]["exchangeTimezoneName"] = "Europe/Madrid"
    quote = parse_extended_chart("AAPL", node, NOW)
    assert quote.price_session != "overnight"


def test_dca_no_usa_precio_overnight_como_precio_en_vivo():
    node = _with_bar(_node("AAPL"), _et(6, 21, 30), 346.5)
    quote = parse_extended_chart("AAPL", node, NOW)
    price, reason = usable_current_price(
        status=quote.status,
        session=quote.session,
        price_session=quote.price_session,
        price=quote.price,
        timestamp=quote.timestamp,
        quote_currency=quote.currency,
        history_currency="USD",
        last_settled_close=345.87,
        today=datetime.fromtimestamp(NOW, UTC).astimezone(ET).date(),
    )
    assert price is None and reason == "closed"


class _Company:
    ticker, name, currency = "AAPL", "Apple", "USD"


def test_el_texto_dice_negociacion_nocturna_y_la_hora_no_mercado_cerrado_a_secas():
    node = _with_bar(_node("AAPL"), _et(6, 21, 30), 346.5)
    quote = parse_extended_chart("AAPL", node, NOW)
    es = _quote_line(_Company(), quote, False)
    en = _quote_line(_Company(), quote, True)
    assert "última cotización de negociación nocturna (23/5)" in es and "03:30" in es
    assert "last overnight trading (23/5) quote" in en

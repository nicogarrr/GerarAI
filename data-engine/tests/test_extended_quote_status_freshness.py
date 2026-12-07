"""status 'retrasado' solo con el mercado abierto. Fixture real de prod (AAPL, dom 6-dic-2026 21:41 ET).

Medido 2026-12-07: con el ultimo dato del viernes 16:00-19:55 ET, el fin de semana y el lunes
03:00 ET el mercado esta cerrado y el estado es 'available' (edad real = ahora - timestamp,
que el frontend muestra con la fecha); con pre/regular/post abiertos y sin barra nueva es
'retrasado'. Un dato viejo con el mercado cerrado NO es retraso.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.services.extended_quote_service import parse_extended_chart

ET = ZoneInfo("America/New_York")
NODE = json.loads(
    (Path(__file__).parent / "fixtures" / "yahoo_overnight_2026_12_06" / "AAPL.json").read_text()
)["chart"]["result"][0]
FRIDAY_LAST = max(t for t in NODE["timestamp"] if t < int(datetime(2026, 12, 5, tzinfo=ET).timestamp()))


def _et(day: int, hour: int, minute: int = 0) -> int:
    return int(datetime(2026, 12, day, hour, minute, tzinfo=ET).timestamp())


def _monday_node() -> dict:
    """Como lo sirve Yahoo el lunes: currentTradingPeriod de LUNES, el viernes en tradingPeriods."""
    node = deepcopy(NODE)

    def per(start: tuple, end: tuple) -> dict:
        return {"timezone": "EST", "start": _et(7, *start), "end": _et(7, *end), "gmtoffset": -18000}

    node["meta"]["currentTradingPeriod"] = {
        "pre": per((4,), (9, 30)),
        "regular": per((9, 30), (16,)),
        "post": per((16,), (20,)),
    }
    return node


@pytest.mark.parametrize(
    ("label", "now"),
    [
        ("sabado 12:00 ET", _et(5, 12)),
        ("domingo 21:41 ET", _et(6, 21, 41)),
    ],
)
def test_fin_de_semana_dato_del_viernes_no_es_retraso(label, now):
    q = parse_extended_chart("AAPL", NODE, now)
    assert q.session == "cerrado" and q.status == "available", label
    assert q.timestamp == FRIDAY_LAST and now - q.timestamp > 12 * 3600  # edad real, no ocultada


@pytest.mark.parametrize("now", [_et(7, 3), _et(7, 21)])
def test_lunes_mercado_cerrado_dato_viejo_no_es_retraso(now):
    q = parse_extended_chart("AAPL", _monday_node(), now)
    assert q.session == "cerrado" and q.status == "available"
    assert q.timestamp == FRIDAY_LAST and q.price is not None


@pytest.mark.parametrize("now", [_et(7, 9, 35), _et(7, 10, 30)])
def test_regular_sin_barra_nueva_si_es_retrasado(now):
    q = parse_extended_chart("AAPL", _monday_node(), now)
    assert q.session == "regular" and q.status == "retrasado"
    assert q.timestamp == FRIDAY_LAST  # nunca se promueve a precio en vivo ni se cambia su hora


@pytest.mark.parametrize(
    ("session", "now"), [("pre", _et(7, 4, 5)), ("pre", _et(7, 8)), ("post", _et(7, 16, 30))]
)
def test_pre_post_sin_barra_nueva_no_se_marca_retrasado_por_edad(session, now):
    # Medido en prod: valores poco liquidos pasan >20 min sin operar con el feed al dia.
    q = parse_extended_chart("AAPL", _monday_node(), now)
    assert q.session == session and q.status == "available"
    assert q.timestamp == FRIDAY_LAST and now - q.timestamp > 20 * 60  # la edad real sigue visible


def test_pre_con_barra_de_hace_una_hora_misma_sesion_available_y_hora_real():
    node = _monday_node()
    node["timestamp"].append(_et(7, 5, 0))
    for key in node["indicators"]["quote"][0]:
        node["indicators"]["quote"][0][key].append(301.0)
    q = parse_extended_chart("AAPL", node, _et(7, 6, 0))
    assert q.session == "pre" and q.price_session == "pre" and q.price == 301.0
    assert q.timestamp == _et(7, 5, 0) and q.status == "available"


def test_post_con_retraso_declarado_si_marca_retrasado():
    node = _monday_node()
    node["meta"]["exchangeDataDelayedBy"] = 900
    q = parse_extended_chart("AAPL", node, _et(7, 16, 30))
    assert q.session == "post" and q.status == "retrasado"


def test_retraso_declarado_por_el_exchange_con_mercado_cerrado_no_marca_retrasado():
    node = deepcopy(NODE)
    node["meta"]["exchangeDataDelayedBy"] = 900
    q = parse_extended_chart("AAPL", node, _et(6, 21, 41))
    assert q.session == "cerrado" and q.status == "available"


def test_retraso_declarado_por_el_exchange_con_mercado_abierto_si_marca_retrasado():
    node = _monday_node()
    node["meta"]["exchangeDataDelayedBy"] = 900
    node["timestamp"].append(_et(7, 10, 29))
    for key in node["indicators"]["quote"][0]:
        node["indicators"]["quote"][0][key].append(300.0)
    q = parse_extended_chart("AAPL", node, _et(7, 10, 30))
    assert q.session == "regular" and q.timestamp == _et(7, 10, 29) and q.status == "retrasado"


def test_barra_reciente_con_mercado_abierto_es_available():
    node = _monday_node()
    node["timestamp"].append(_et(7, 10, 29))
    for key in node["indicators"]["quote"][0]:
        node["indicators"]["quote"][0][key].append(300.0)
    q = parse_extended_chart("AAPL", node, _et(7, 10, 30))
    assert q.status == "available" and q.price == 300.0


def _regular_node_with_bar_at_1000() -> dict:
    node = _monday_node()
    node["timestamp"].append(_et(7, 10, 0))
    for key in node["indicators"]["quote"][0]:
        node["indicators"]["quote"][0][key].append(300.0)
    return node


@pytest.mark.parametrize(
    ("age", "expected"),
    [(0, "available"), (1199, "available"), (1200, "available"), (1201, "retrasado"), (3600, "retrasado")],
)
def test_frontera_de_edad_en_sesion_regular(age, expected):
    q = parse_extended_chart("AAPL", _regular_node_with_bar_at_1000(), _et(7, 10, 0) + age)
    assert q.session == "regular" and q.timestamp == _et(7, 10, 0)
    assert q.status == expected


@pytest.mark.parametrize("age", [0, 1199, 1200, 1201])
def test_retraso_del_exchange_en_regular_marca_retrasado_con_cualquier_edad(age):
    node = _regular_node_with_bar_at_1000()
    node["meta"]["exchangeDataDelayedBy"] = 900
    q = parse_extended_chart("AAPL", node, _et(7, 10, 0) + age)
    assert q.status == "retrasado"

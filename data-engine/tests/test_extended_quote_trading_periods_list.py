"""tradingPeriods como lista (mercados sin pre/post, p. ej. BME): no rompe la cotizacion extendida."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.extended_quote_service import parse_extended_chart

FIXTURE = Path(__file__).parent / "fixtures" / "yahoo_overnight_2026_12_06" / "SAN.MC.json"


def _node() -> dict:
    return json.loads(FIXTURE.read_text())["chart"]["result"][0]


def test_fixture_de_prod_trae_tradingperiods_como_lista():
    assert isinstance(_node()["meta"]["tradingPeriods"], list)


def test_san_mc_con_lista_clasifica_la_sesion_regular_del_dia_anterior_y_da_precio():
    node = _node()
    listed_start = node["meta"]["tradingPeriods"][0][0]["start"]
    quote = parse_extended_chart("SAN.MC", node, listed_start + 3600)
    assert quote.session == "regular"
    assert quote.status != "unavailable" and quote.price is not None and quote.currency == "EUR"


def test_tras_el_cierre_sin_cierre_verificado_no_inventa_precio_ni_lanza():
    # La ultima barra (17:30 CET) cae en el instante final de la sesion y la meta
    # no trae un cierre fechado: el resultado honesto es "no disponible", no un error.
    node = _node()
    quote = parse_extended_chart("SAN.MC", node, node["timestamp"][-1] + 60)
    assert quote.session == "cerrado" and quote.price is None


@pytest.mark.parametrize("bad", ["x", 5, None, [None]])
def test_tradingperiods_ilegible_no_lanza(bad):
    node = _node()
    node["meta"]["tradingPeriods"] = bad
    quote = parse_extended_chart("SAN.MC", node, node["timestamp"][-1] + 60)
    assert quote.ticker == "SAN.MC"


@pytest.mark.parametrize(
    "bad", [{"regular": 5}, {"regular": [None]}, {"regular": [[None, "x", 3]]}, {"pre": "x"}]
)
def test_tradingperiods_dict_con_basura_no_lanza_y_no_cuenta(bad):
    node = _node()
    node["meta"]["tradingPeriods"] = bad
    quote = parse_extended_chart("SAN.MC", node, node["timestamp"][-1] + 60)
    assert quote.ticker == "SAN.MC"

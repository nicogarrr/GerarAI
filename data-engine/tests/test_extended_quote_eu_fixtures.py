"""Yahoo EU reales (piloto, lun 7-dic-2026 09:39 CET, mercado abierto): sin marketState, pre/post vacios
(start == end) y meta.tradingPeriods como lista de listas. El parser no rompe ni marca retrasado de mas."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.extended_quote_service import parse_extended_chart

DIR = Path(__file__).parent / "fixtures" / "yahoo_eu_2026_12_07"
FETCH_NOW = 1796632779  # 2026-12-07T08:39:39Z = 09:39:39 CET
TICKERS = ["ASML.AS", "BBVA.MC", "SAP.DE"]


def _node(ticker: str) -> dict:
    return json.loads((DIR / f"{ticker}.json").read_text())["chart"]["result"][0]


@pytest.mark.parametrize("ticker", TICKERS)
def test_fixture_real_forma_medida(ticker):
    meta = _node(ticker)["meta"]
    assert "marketState" not in meta and isinstance(meta["tradingPeriods"], list)


@pytest.mark.parametrize("ticker", TICKERS)
def test_con_el_dato_real_del_piloto_regular_available_con_su_hora(ticker):
    node = _node(ticker)
    q = parse_extended_chart(ticker, node, FETCH_NOW)
    last = node["timestamp"][-1]
    assert q.session == "regular" and q.price_session == "regular"
    assert q.timestamp == last and 800 < FETCH_NOW - last < 1200  # ~15 min por detras, medido
    assert q.status == "available" and q.currency == "EUR" and q.price is not None
    assert q.trading_date == "2026-12-07"


@pytest.mark.parametrize("ticker", TICKERS)
def test_pasados_1200_s_en_regular_si_retrasado(ticker):
    node = _node(ticker)
    last = node["timestamp"][-1]
    assert parse_extended_chart(ticker, node, last + 1200).status == "available"
    assert parse_extended_chart(ticker, node, last + 1201).status == "retrasado"


@pytest.mark.parametrize("ticker", ["ASML.AS", "BBVA.MC"])
def test_pre_y_post_vacios_start_igual_end_no_crean_sesion(ticker):
    node = _node(ticker)
    periods = node["meta"]["currentTradingPeriod"]
    assert (
        periods["pre"]["start"] == periods["pre"]["end"]
        and periods["post"]["start"] == periods["post"]["end"]
    )
    close = periods["regular"]["end"]
    after = parse_extended_chart(ticker, node, close + 600)
    # La fixture se corta a las 09:24: sin barra de cierre no se inventa un cierre (no disponible).
    assert after.session == "cerrado" and after.status == "unavailable" and after.price is None
    before = parse_extended_chart(ticker, node, periods["regular"]["start"] - 60)
    assert before.session == "cerrado" and before.status in {"available", "unavailable"}


def test_sap_con_pre_y_post_reales_post_no_marca_retrasado_por_edad():
    node = _node("SAP.DE")
    post = node["meta"]["currentTradingPeriod"]["post"]
    assert post["end"] > post["start"]
    q = parse_extended_chart("SAP.DE", node, post["start"] + 1800)
    assert q.session == "post" and q.status == "available"
    assert q.timestamp == node["timestamp"][-1]  # sin barra de post: dato fechado, edad visible

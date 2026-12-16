"""Identidad de listado: una plaza no-US no es EE. UU. por contener
«NASDAQ»/«NYSE»/«BATS» en su nombre.

Antes, ``_us_listed`` (FMP/Finnhub), ``yahoo_symbol`` y ``_bar_is_final``
buscaban subcadenas: NASDAQ STOCKHOLM, NYSE EURONEXT - ... o BATS EUROPE
en USD entraban como listados americanos y el ticker pelado devolvia el
gemelo/ADR de EE. UU., guardado como cierre vigente de otro instrumento
(o una barra intradia europea publicada como cierre por el gate de NY).

Valores de frescura derivados a mano (jueves 29-oct-2026): ASX 16:11 AEDT
(UTC+11) = 05:11 UTC; Copenhague 17:00 CET = 16:00 UTC; Toronto 16:00 EDT
(UTC-4) = 20:00 UTC.
"""

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from app.services.market_refresh_service import _us_listed
from app.services.price_freshness import session_close_at
from app.services.propicks_price_service import yahoo_symbol
from app.services.trading_sessions import is_us_exchange_label

THU = date(2026, 10, 29)


def _c(ticker, exchange, currency="USD"):
    return SimpleNamespace(ticker=ticker, exchange=exchange, currency=currency)


@pytest.mark.parametrize(
    "label",
    [
        "NASDAQ",
        "NASDAQ NMS - GLOBAL MARKET",
        "NASDAQ GLOBAL SELECT",
        "NYSE",
        "NYSE MKT LLC",
        "NYSE ARCA",
        "NEW YORK STOCK EXCHANGE, INC.",
        "AMEX",
        "BATS EXCHANGE",
        "CBOE BZX",
        "OTC Pink",
        "IEX",
        "nyse arca",
    ],
)
def test_us_labels_are_us(label):
    assert is_us_exchange_label(label) is True


@pytest.mark.parametrize(
    "label",
    [
        "NASDAQ STOCKHOLM",
        "NASDAQ HELSINKI",
        "NASDAQ DUBAI",
        "NYSE EURONEXT - EURONEXT AMSTERDAM",
        "NYSE EURONEXT - EURONEXT PARIS",
        "BATS EUROPE",
        "CBOE EUROPE EQUITIES",
        "TORONTO STOCK EXCHANGE",
        "BME",
        "UNKNOWN",
        "",
        None,
    ],
)
def test_non_us_labels_are_not_us(label):
    assert is_us_exchange_label(label) is False


def test_us_listed_rejects_non_us_venues_even_in_usd():
    # Cotizar en USD no convierte la plaza en americana (Nasdaq Dubai,
    # lineas USD de Euronext): el pelado seria otro instrumento.
    assert _us_listed(_c("ERIC", "NASDAQ STOCKHOLM")) is False
    assert _us_listed(_c("ASML", "NYSE EURONEXT - EURONEXT AMSTERDAM")) is False
    assert _us_listed(_c("SAN", "BME", "EUR")) is False


def test_us_listed_keeps_us_and_bulk_unknown():
    assert _us_listed(_c("AAPL", "NASDAQ NMS - GLOBAL MARKET")) is True
    assert _us_listed(_c("BRK.B", "NYSE")) is True  # clase con punto, no plaza
    assert _us_listed(_c("ACME", "UNKNOWN")) is True  # bulk import en USD
    assert _us_listed(_c("ACME", "UNKNOWN", "EUR")) is False


def test_us_listed_rejects_foreign_qualified_ticker():
    # El sufijo declara el listado aunque exchange/divisa no lo hagan.
    assert _us_listed(_c("SAN.MC", "UNKNOWN")) is False
    assert _us_listed(_c("BHP.AX", "UNKNOWN")) is False
    assert _us_listed(_c("7203.T", "UNKNOWN")) is False


def test_yahoo_symbol_none_for_non_us_venue_in_usd():
    assert yahoo_symbol(_c("ERIC", "NASDAQ STOCKHOLM")) is None
    assert yahoo_symbol(_c("ASML", "NYSE EURONEXT - EURONEXT AMSTERDAM", "EUR")) == "ASML.AS"
    assert yahoo_symbol(_c("AAPL", "NASDAQ NMS - GLOBAL MARKET")) == "AAPL"


def test_freshness_suffix_covers_asx_copenhagen_and_canada():
    assert session_close_at(THU, "UNKNOWN", "BHP.AX") == datetime(
        2026, 10, 29, 5, 11, tzinfo=UTC
    )
    assert session_close_at(THU, "UNKNOWN", "NOVO-B.CO") == datetime(
        2026, 10, 29, 16, 0, tzinfo=UTC
    )
    toronto = datetime(2026, 10, 29, 20, 0, tzinfo=UTC)
    assert session_close_at(THU, "UNKNOWN", "XYZ.V") == toronto
    assert session_close_at(THU, "UNKNOWN", "XYZ.NE") == toronto

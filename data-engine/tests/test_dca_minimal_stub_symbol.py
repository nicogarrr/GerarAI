"""La ficha Company minima del alta en watchlist (exchange UNKNOWN, divisa
vacia) no debe hacer que DCA omita el simbolo: sin ficha se evaluaba con el
simbolo tal y como lo escribio el usuario."""
from types import SimpleNamespace

from app.services.dca_signal_service import TrackedSymbol, _yahoo_symbol_for


def _item(**company):
    base = {"ticker": "DCATST", "isin": None, "exchange": "UNKNOWN", "currency": ""}
    base.update(company)
    return TrackedSymbol(symbol="DCATST", company=SimpleNamespace(**base))


def test_minimal_stub_uses_typed_symbol():
    assert _yahoo_symbol_for(_item()) == "DCATST"
    assert _yahoo_symbol_for(_item(exchange="")) == "DCATST"
    assert _yahoo_symbol_for(_item(currency=None)) == "DCATST"


def test_enriched_company_rules_unchanged():
    # divisa declarada y bolsa desconocida no USD: sigue sin simbolo seguro
    assert _yahoo_symbol_for(_item(currency="EUR")) is None
    assert _yahoo_symbol_for(_item(currency="USD")) == "DCATST"
    assert _yahoo_symbol_for(_item(exchange="BME", currency="EUR")) == "DCATST.MC"
    # divisa vacia pero bolsa conocida: no es una ficha minima
    assert _yahoo_symbol_for(_item(exchange="BME", currency="")) == "DCATST.MC"
    # bolsa distinta de UNKNOWN y divisa vacia: tampoco es la ficha minima
    assert _yahoo_symbol_for(_item(exchange="NYSE", currency="")) is None

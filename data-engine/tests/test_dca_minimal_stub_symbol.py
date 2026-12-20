"""La ficha Company minima del alta en watchlist (exchange UNKNOWN, divisa
vacia) no debe hacer que DCA omita el simbolo: sin ficha se evaluaba con el
simbolo tal y como lo escribio el usuario."""
from types import SimpleNamespace

from app.services.dca_signal_service import resolve_dca_yahoo_symbol


def _company(**company):
    base = {"ticker": "DCATST", "isin": None, "exchange": "UNKNOWN", "currency": ""}
    base.update(company)
    return SimpleNamespace(**base)


def test_minimal_stub_uses_typed_symbol():
    assert resolve_dca_yahoo_symbol("DCATST", _company()) == "DCATST"
    assert resolve_dca_yahoo_symbol("DCATST", _company(exchange="")) == "DCATST"
    assert resolve_dca_yahoo_symbol("DCATST", _company(currency=None)) == "DCATST"


def test_enriched_company_rules_unchanged():
    # divisa declarada y bolsa desconocida no USD: sigue sin simbolo seguro
    assert resolve_dca_yahoo_symbol("DCATST", _company(currency="EUR")) is None
    assert resolve_dca_yahoo_symbol("DCATST", _company(currency="USD")) == "DCATST"
    assert resolve_dca_yahoo_symbol("DCATST", _company(exchange="BME", currency="EUR")) == "DCATST.MC"
    # divisa vacia pero bolsa conocida: no es una ficha minima
    assert resolve_dca_yahoo_symbol("DCATST", _company(exchange="BME", currency="")) == "DCATST.MC"
    # bolsa distinta de UNKNOWN y divisa vacia: tampoco es la ficha minima
    assert resolve_dca_yahoo_symbol("DCATST", _company(exchange="NYSE", currency="")) is None

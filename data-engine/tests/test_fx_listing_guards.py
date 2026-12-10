"""FX pairs are not equities; ticker/currency never picks a market on its own."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.company_resolver import resolve_company
from app.services.propicks_price_service import yahoo_symbol
from app.valuation.currency import ISO_4217_CODES, fx_pair_shape_codes, is_fx_pair_symbol

_SQL = Path(__file__).resolve().parents[1] / "scripts" / "export_price_gap_30d.sql"


def _co(ticker, exchange="UNKNOWN", currency="USD", isin=None):
    return SimpleNamespace(ticker=ticker, exchange=exchange, currency=currency, isin=isin)


@pytest.mark.parametrize("symbol", ["EUR.USD", "usd.eur", "GBP.JPY"])
def test_fx_pair_shape_is_recognized(symbol):
    assert is_fx_pair_symbol(symbol)


@pytest.mark.parametrize("symbol", ["BRK.B", "CGEO.L", "SAN.MC", "BFIT.AS", "EUR.EUR", "ABC.USD", "EUR", "", None])
def test_stock_symbols_are_not_fx(symbol):
    assert not is_fx_pair_symbol(symbol)


@pytest.mark.parametrize("exchange,ctype", [("UNKNOWN", "unknown"), ("", ""), (None, None)])
def test_unequivocal_fx_pair_gets_no_price_symbol(exchange, ctype):
    assert yahoo_symbol(_co(" EUR.USD ", exchange, "USD")) is None
    assert fx_pair_shape_codes("eur.usd") == ("EUR", "USD")
    assert fx_pair_shape_codes("\tEUR.USD\n") == ("EUR", "USD")


@pytest.mark.parametrize("exchange,ctype", [("IBKR", "standard"), ("IBKR", "unknown"), ("UNKNOWN", "fx")])
def test_conflicting_explicit_identity_also_gets_no_price_symbol(exchange, ctype):
    # La fila no es inequivocamente FX (bolsa o tipo explicitos): no se le
    # asigna precio de accion por adivinar, y el KPI la conserva en conflicto.
    assert yahoo_symbol(_co("EUR.USD", exchange, "USD")) is None


def test_stock_symbols_still_resolve_with_explicit_markets():
    assert yahoo_symbol(_co("CGEO.L", "LONDON STOCK EXCHANGE", "GBP")) == "CGEO.L"
    assert yahoo_symbol(_co("BRK.B", "NYSE", "USD")) == "BRK-B"
    assert yahoo_symbol(_co("CCJ", "NYSE", "USD")) == "CCJ"
    assert yahoo_symbol(_co("SAN", "BME", "EUR")) == "SAN.MC"


@pytest.mark.parametrize("ticker,exchange", [("ADUR", "CSE"), ("JD", "HKEX"), ("NVO", "COPENHAGEN"), ("PHPM", "BORSA ITALIANA")])
def test_known_nonus_or_unmapped_venue_never_gets_bare_us_symbol(ticker, exchange):
    symbol = yahoo_symbol(_co(ticker, exchange, "USD"))
    assert symbol in (None, f"{ticker}.MI")


class _Scalar:
    def __init__(self, company):
        self.company = company

    def scalar(self, *_a, **_k):
        return self.company


def test_resolver_does_not_turn_foreign_suffix_into_unknown_usd_base(monkeypatch):
    monkeypatch.setattr("app.services.company_catalog.catalog_if_loaded", lambda _db: None)
    monkeypatch.setattr("app.services.company_resolver._reference_company_candidates", lambda *_a: [])
    seen = []

    class DB:
        def scalar(self, stmt):
            seen.append(str(stmt))
            return None if len(seen) == 1 else _co("NVO", "UNKNOWN", "USD")

    assert resolve_company(DB(), "NVO.CO") is None


def test_resolver_keeps_explicit_market_match(monkeypatch):
    monkeypatch.setattr("app.services.company_catalog.catalog_if_loaded", lambda _db: None)
    monkeypatch.setattr("app.services.company_resolver._reference_company_candidates", lambda *_a: [])
    seen = []

    class DB:
        def scalar(self, stmt):
            seen.append(1)
            return None if len(seen) == 1 else _co("SAN", "BME", "EUR")

    assert resolve_company(DB(), "SAN.MC").ticker == "SAN"


def test_audit_sql_fx_code_list_matches_iso_table():
    text = _SQL.read_text()
    listed = set(re.search(r"ARRAY\[(.*?)\]::text\[\]", text, re.S).group(1).replace("'", "").replace(" ", "").split(","))
    assert listed == set(ISO_4217_CODES)
    marker = "E' \\t\\n\\r\\f\\v'"
    assert ("upper(btrim(c.ticker, " + marker + ")) ~ '^[A-Z]{3}") in text
    assert ("split_part(upper(btrim(c.ticker, " + marker + ")), '.', 1) = ANY(fx_codes.codes)") in text
    assert ("COALESCE(c.exchange, '')), " + marker) in text
    assert "btrim(COALESCE(c.isin, ''), " in text
    assert ("COALESCE(c.company_type, '')), " + marker) in text
    assert "IN ('', 'UNKNOWN')" in text
    assert "ORDER BY c.exchange, c.ticker, c.id" in text


BFIT_ISIN = "NL0011872650"


@pytest.mark.parametrize("exchange", ["UNKNOWN", "", "EURONEXT AMSTERDAM", "XAMS", "AEB"])
def test_reviewed_isin_resolves_when_row_is_compatible(exchange):
    assert yahoo_symbol(_co("BFIT", exchange, "EUR", BFIT_ISIN)) == "BFIT.AS"


@pytest.mark.parametrize("exchange,currency", [("NYSE", "EUR"), ("LONDON STOCK EXCHANGE", "EUR"), ("XAMS", "USD")])
def test_reviewed_isin_does_not_fix_a_contradictory_identity(exchange, currency):
    assert yahoo_symbol(_co("BFIT", exchange, currency, BFIT_ISIN)) is None


@pytest.mark.parametrize("exchange", ["UNKNOWN", "", "EURONEXT AMSTERDAM"])
def test_fx_shape_wins_over_any_reviewed_isin(exchange):
    # EUR.USD con ISIN de Basic-Fit sigue sin precio: la forma se clasifica
    # antes de resolver por ISIN; la fila es un conflicto, no un cruce.
    assert yahoo_symbol(_co("EUR.USD", exchange, "EUR", BFIT_ISIN)) is None
    assert yahoo_symbol(_co("EUR.USD", exchange, "USD", BFIT_ISIN)) is None

from app.api.routes import screeners


def test_real_rows_keep_provider_currency_and_leave_unknown_empty(monkeypatch):
    class Settings:
        finnhub_api_key = None
        screener_quote_vendor = "yahoo"

    monkeypatch.setattr(screeners, "get_settings", lambda: Settings())
    monkeypatch.setattr(screeners, "_REAL_UNIVERSE", [("AAA", "Alpha", "Technology"), ("BBB", "Beta", "Technology")])
    monkeypatch.setattr(screeners, "_load_universe_from_db", lambda: {})
    monkeypatch.setattr(screeners, "_load_screener_ratios", lambda **kwargs: {})
    monkeypatch.setattr(screeners, "_safe_fetch_quote", lambda client, symbol, vendor: {
        "price": 100, "currency": "EUR" if symbol == "AAA" else None,
        "change": None, "changePercent": None, "volume": None, "prevClose": None,
    })
    monkeypatch.setattr(screeners, "_safe_fetch_profile", lambda *args: {"name": "Company", "sector": "Technology", "currency": "USD", "exchange": "US", "marketCap": None})
    items = screeners._refetch_real_items(vendor="yahoo")
    assert {item["symbol"]: item["currency"] for item in items} == {"AAA": "EUR", "BBB": None}


def _real_items(monkeypatch, canonical):
    class Settings:
        finnhub_api_key = "test"
        screener_quote_vendor = "yahoo"

    from app.api.routes import screeners

    monkeypatch.setattr(screeners, "get_settings", lambda: Settings())
    monkeypatch.setattr(screeners, "_REAL_UNIVERSE", [("AAA", "Alpha", "Technology")])
    monkeypatch.setattr(screeners, "_load_universe_from_db", lambda: {})
    monkeypatch.setattr(screeners, "_load_screener_ratios", lambda **kwargs: {})
    monkeypatch.setattr(screeners, "_load_canonical_caps", lambda **kwargs: canonical)
    monkeypatch.setattr(screeners, "_safe_fetch_quote", lambda client, symbol, vendor: {
        "price": 100, "currency": "USD", "change": None, "changePercent": None,
        "volume": None, "prevClose": None, "asOf": 1_700_000_000,
    })
    monkeypatch.setattr(screeners, "_safe_fetch_profile", lambda *args: {
        "name": "Alpha", "sector": "Technology", "currency": "USD",
        "exchange": "US", "marketCap": 999_000_000_000.0, "_fetched_at": 1_700_000_000,
    })
    return screeners._refetch_real_items(vendor="yahoo")


def test_real_market_cap_prefers_canonical_fact(monkeypatch):
    # A19: mismo hecho que ficha/watchlist, no el perfil Finnhub (999 mil M).
    items = _real_items(monkeypatch, {"AAA": {
        "value": 123_000_000_000.0, "source": "Finnhub",
        "as_of": "2026-12-10", "currency": "USD",
    }})
    assert items[0]["marketCap"] == 123_000_000_000.0
    assert items[0]["marketCapSource"] == "Finnhub"
    assert items[0]["marketCapAsOf"] == "2026-12-10"
    assert items[0]["marketCapCurrency"] == "USD"


def test_real_market_cap_finnhub_fallback_is_declared(monkeypatch):
    # Sin hecho canónico: respaldo Finnhub con fuente y fecha de obtención.
    items = _real_items(monkeypatch, {})
    assert items[0]["marketCap"] == 999_000_000_000.0
    assert items[0]["marketCapSource"] == "Finnhub (perfil)"
    assert items[0]["marketCapAsOf"] == "2023-11-14"
    assert items[0]["marketCapCurrency"] == "USD"

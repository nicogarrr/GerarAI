"""Variación MCP sin mezclar escalas ni monedas de los cierres registrados."""
from datetime import date

import pytest

from jsonschema import Draft202012Validator

from app.models import Company, MarketPrice
from tests.test_mcp_account_output import _discover
from tests.test_mcp_readonly import TOKEN, call, client, db  # noqa: F401


@pytest.mark.parametrize(("ticker", "latest_unit", "reference_unit", "latest_value", "reference_value", "expected"), [
    ("SYN.L", "GBp", "GBP", 1100, 10, 10.0),
    ("SYN.L", "GBP", "GBX", 11, 1000, 10.0),
    ("SYN.L", "GBp", "GBX", 1100, 1000, 10.0),
    ("SYN.L", "GBp", "USD", 1100, 10, None),
    ("SYN.L", "GBp", None, 1100, 10, None),
    ("SYN.L", "UNKNOWN", "UNKNOWN", 1100, 1000, None),
    ("SYN", "GBP", None, 11, 10, 10.0),
])
def test_price_change_and_comparison_use_quote_units(db, monkeypatch, ticker, latest_unit, reference_unit,
                                                      latest_value, reference_value, expected):
    company = Company(ticker=ticker, name="Synthetic", exchange="LSE", currency="GBP",
                      company_type="bank", valuation_model="dcf")
    db.add(company)
    db.add(Company(ticker="OTHER", name="Other", exchange="SYNEX", currency="USD",
                   company_type="bank", valuation_model="dcf"))
    db.flush()
    db.add_all([
        MarketPrice(company_id=company.id, date=date(2026, 12, 18), close=latest_value,
                    quote_currency=latest_unit, source="yfinance"),
        MarketPrice(company_id=company.id, date=date(2026, 11, 17), close=reference_value,
                    quote_currency=reference_unit, source="yfinance"),
    ])
    db.commit()
    c = client(db, monkeypatch)
    schemas = _discover(c, TOKEN)

    def invoke(name, args):
        reply = call(c, "tools/call", {"name": name, "arguments": args})
        assert reply.status_code == 200
        data = reply.json()["result"]["structuredContent"]
        Draft202012Validator(schemas[name]).validate(data)
        return data

    direct = invoke("consultar_variacion_precio", {"ticker": ticker, "days": 30})
    assert direct["change_percent"] == expected
    assert direct["days_requested"] == 30
    assert direct["latest"]["price"] == latest_value and direct["reference"]["price"] == reference_value
    if expected is None:
        assert "note" in direct
    compare = invoke("comparar_empresas", {"tickers": [ticker, "OTHER"]})
    assert [row["change_30d_percent"] for row in compare["companies"]] == [expected, None]

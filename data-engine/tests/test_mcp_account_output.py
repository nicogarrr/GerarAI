"""Contrato de salida de cuenta, observado en MCP HTTP con SQLite."""
import json
from datetime import UTC, date, datetime

from jsonschema import Draft202012Validator

from app.models import CashBalance, DcaSignalState, InvestmentPlan, NewsEvent, Position
from tests.test_mcp_readonly import _user_key, call, client, db, seed, seed_cuenta  # noqa: F401


def _discover(c, token):
    response = call(c, "tools/list", token=token)
    assert response.status_code == 200
    return {entry["name"]: entry["outputSchema"] for entry in response.json()["result"]["tools"]}


def _query(c, token, schemas, name, args=None):
    response = call(c, "tools/call", {"name": name, "arguments": args or {}}, token=token)
    assert response.status_code == 200
    result = response.json()["result"]
    payload = result["structuredContent"]
    assert json.loads(result["content"][0]["text"]) == payload
    schema = schemas[name]
    assert set(schema["required"]) == set(payload)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(payload)
    return payload


def test_portfolio_cash_and_plan_preserve_missing_values_and_scopes(db, monkeypatch):
    company = seed(db)
    seed_cuenta(db, company)
    db.add_all([
        Position(tenant_id=1, company_id=company.id, quantity=-1, market_value_base=None,
                 base_currency="USD", as_of=date(2026, 12, 12)),
        InvestmentPlan(tenant_id=1, monthly_contribution=500, monthly_contribution_currency=None,
                       start_date=date(2026, 12, 12), horizon_years=25,
                       target_allocations=[{"symbol": "SAN", "weight": "0.5", "private": "omit"}]),
    ])
    db.info.pop("tenant_id", None)
    db.add(CashBalance(tenant_id=99, currency="USD", balance=9000, settled_cash=9000))
    db.commit()
    db.info["tenant_id"] = 1

    c = client(db, monkeypatch)
    forbidden = _user_key(db, ["research:read"])
    for name in ("consultar_cartera", "consultar_efectivo", "consultar_plan_inversion"):
        assert name not in _discover(c, forbidden)
        denied = call(c, "tools/call", {"name": name, "arguments": {}}, token=forbidden)
        assert denied.json()["error"]["code"] == -32602

    token = _user_key(db, ["portfolio:read"])
    schemas = _discover(c, token)
    portfolio = _query(c, token, schemas, "consultar_cartera")
    assert portfolio["count"] == 2
    assert portfolio["total_market_value_base"] == 825
    short = next(row for row in portfolio["positions"] if row["quantity"] == -1)
    assert short["market_value_base"] is None and short["base_currency"] == "USD"
    assert all(row["quantity"] != 7 for row in portfolio["positions"])
    assert "no es cero" in schemas["consultar_cartera"]["properties"]["positions"]["items"]["properties"][
        "market_value_base"
    ]["description"]

    cash = _query(c, token, schemas, "consultar_efectivo")
    assert cash == {"cash": [{"currency": "EUR", "balance": 1000, "settled_cash": 900, "as_of": "2026-12-12"}]}
    plan = _query(c, token, schemas, "consultar_plan_inversion")
    assert plan["plans"][0]["currency"] is None
    assert plan["plans"][0]["target_allocations"] == [{"symbol": "SAN", "weight": "0.5"}]


def test_dca_and_news_expose_distinct_dates_provenance_and_empty_results(db, monkeypatch):
    company = seed(db)
    seed_cuenta(db, company)
    db.add_all([
        DcaSignalState(tenant_id=1, symbol="SAN-USD", level=-1, previous_level=2, status="ok",
                       period="2026-12", signal_date=date(2026, 12, 12), close=8.5, currency=None,
                       params_version="v1", data_source="test", level_prices={"1": None, "2": 7}),
        NewsEvent(tenant_id=1, company_id=company.id, title="20-F", source="SEC EDGAR",
                  url="https://example.test/20-f", event_type="filing", materiality_score=80,
                  date=datetime(2026, 12, 12, 10, tzinfo=UTC)),
        NewsEvent(tenant_id=1, title="Macro test", source="macro", materiality_score=100),
    ])
    db.commit()
    c = client(db, monkeypatch)
    token = _user_key(db, ["research:read", "valuation:read"])
    schemas = _discover(c, token)
    dca = _query(c, token, schemas, "consultar_dca")
    assert [row["ticker"] for row in dca["dca"]] == ["SAN", "SAN-USD"]
    assert dca["dca"][1]["currency"] is None
    assert dca["dca"][1]["level_prices"] == {"1": None, "2": 7}
    assert dca["dca"][1]["signal_date"] == "2026-12-12"
    assert _query(c, token, schemas, "consultar_dca", {"ticker": "EMPTY"})["dca"] == []
    summary = _query(c, token, schemas, "consultar_dca_resumen")
    assert summary["total"] == 2
    assert summary["by_level"] == [{"level": -1, "companies": 1}, {"level": 3, "companies": 1}]

    company_news = _query(c, token, schemas, "consultar_noticias_empresa", {"ticker": "SAN"})
    filing = next(row for row in company_news["news"] if row["event_type"] == "filing")
    assert filing["source"] == "SEC EDGAR" and filing["url"] == "https://example.test/20-f"
    assert filing["date"].startswith("2026-12-12T10:")
    recent = _query(c, token, schemas, "consultar_noticias_recientes", {"min_materiality": 100})
    assert [(row["ticker"], row["url"]) for row in recent["news"]] == [(None, None)]

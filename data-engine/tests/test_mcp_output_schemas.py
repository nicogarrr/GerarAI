"""Client-side validation against actual JSON-RPC responses, not fabricated payloads."""

import json
from datetime import UTC, datetime

from jsonschema import Draft202012Validator, FormatChecker

from app.models import Company, SavedScreen, SavedScreenMatch, ThesisVersion
from tests.test_mcp_readonly import _user_key, call, client, db, seed, seed_cuenta  # noqa: F401


def test_research_market_and_watchlist_contracts_over_http(db, monkeypatch):
    company = seed(db)
    seed_cuenta(db, company)
    absent = Company(ticker="NODATA", name="No data", exchange="NYSE", company_type="stock", valuation_model="dcf")
    saved = SavedScreen(tenant_id=1, name="Synthetic valuation")
    empty = SavedScreen(tenant_id=1, name="Empty")
    db.add_all([absent, saved, empty])
    db.flush()
    stamp = datetime(2026, 12, 12, tzinfo=UTC)
    db.add(SavedScreenMatch(
        tenant_id=1, saved_screen_id=saved.id, company_id=company.id, first_matched_at=stamp, last_matched_at=stamp,
    ))
    db.add(ThesisVersion(
        tenant_id=1, company_id=absent.id, version=1, status="draft",
        rating="watch", executive_summary="Unpublished", thesis_markdown="Unpublished",
    ))
    db.commit()

    conn = client(db, monkeypatch)
    token = _user_key(db, ["research:read", "watchlist:read", "thesis:read", "valuation:read", "screener:read"])
    tools = call(conn, "tools/list", token=token).json()["result"]["tools"]
    schemas = {entry["name"]: entry["outputSchema"] for entry in tools if entry["outputSchema"].get("properties")
               or "oneOf" in entry["outputSchema"]}

    def invoke(tool_name, **arguments):
        reply = call(conn, "tools/call", {"name": tool_name, "arguments": arguments}, token=token)
        assert reply.status_code == 200 and "result" in reply.json(), (tool_name, reply.json())
        result = reply.json()["result"]
        data = result["structuredContent"]
        assert json.loads(result["content"][0]["text"]) == data
        validator = Draft202012Validator(schemas[tool_name], format_checker=FormatChecker())
        validator.check_schema(schemas[tool_name])
        validator.validate(data)
        return data

    assert set(schemas) >= {
        "consultar_empresas", "consultar_empresa", "consultar_ultimo_cierre", "consultar_historico_precios",
        "consultar_variacion_precio", "comparar_empresas", "consultar_valoracion", "consultar_tesis",
        "consultar_tesis_historial", "screener_empresas", "screener_lenguaje_natural", "consultar_screens_guardados",
        "consultar_screen_resultados", "consultar_watchlist",
    }
    assert invoke("consultar_empresas", query="Santander")["companies"][0]["ticker"] == "SAN"
    assert invoke("consultar_empresa", ticker="NODATA")["latest_close"] is None
    assert invoke("consultar_ultimo_cierre", ticker="SAN")["date"] == "2026-12-12"
    missing = invoke("consultar_ultimo_cierre", ticker="NODATA")
    assert missing == {"ticker": "NODATA", "price": None, "date": None, "source": None}
    assert invoke("consultar_historico_precios", ticker="SAN")["closes"][0]["price"] == 8.25
    assert invoke("consultar_historico_precios", ticker="NODATA")["closes"] == []
    assert invoke("consultar_variacion_precio", ticker="SAN", days=1)["reference"]["price"] == 8.10
    assert invoke("consultar_variacion_precio", ticker="SAN", days=10)["change_percent"] is None
    assert len(invoke("comparar_empresas", tickers=["SAN", "NODATA"])["companies"]) == 2

    valuation = invoke("consultar_valoracion", ticker="SAN")
    assert valuation["valuation_level"]["fair_value"] == 10
    assert valuation["valuation_level"]["fair_value_source"] == "tesis"
    assert valuation["thesis_scenarios"]["expected_value"] is None
    assert invoke("consultar_valoracion", ticker="NODATA")["valuation_level"] is None
    assert invoke("consultar_tesis", ticker="NODATA")["thesis"] is None
    thesis = invoke("consultar_tesis", ticker="SAN")
    assert thesis["version"] == 2 and thesis["scenario_probabilities"] is None
    assert invoke("consultar_tesis_historial", ticker="NODATA")["versions"] == []
    assert [row["version"] for row in invoke("consultar_tesis_historial", ticker="SAN")["versions"]] == [2]

    structured = invoke("screener_empresas", currency="EUR")
    assert structured["filters"]["currency"] == "EUR" and structured["results"][0]["metrics"] == {}
    assert invoke("screener_empresas", currency="JPY")["results"] == []
    natural = invoke("screener_lenguaje_natural", query="bancos en euros con ROIC mayor del 12 %")
    assert natural["results"][0]["metrics"]["roic"]["value"] == 0.16
    assert len(invoke("consultar_screens_guardados")["screens"]) == 2
    assert invoke("consultar_screen_resultados", name="Synthetic valuation")["matches"][0]["ticker"] == "SAN"
    assert invoke("consultar_screen_resultados", name="Empty")["matches"] == []

    assert [item["ticker"] for item in invoke("consultar_watchlist", limit=1)["watchlist"]] == ["SAN"]
    assert invoke("consultar_watchlist", offset=1)["next_offset"] is None
    restricted = _user_key(db, ["research:read"])
    unscoped_tools = call(conn, "tools/list", token=restricted).json()["result"]["tools"]
    assert not {entry["name"] for entry in unscoped_tools} & {
        "consultar_tesis", "consultar_valoracion", "screener_lenguaje_natural", "consultar_watchlist",
    }

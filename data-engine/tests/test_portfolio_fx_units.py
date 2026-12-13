"""Una libra y un penique se valoran a distinta escala, con el mismo riesgo GBP."""

from datetime import date

from tests.auth_helpers import signed_request
from tests.test_portfolio_fx_rates_route import SECRET, _client


def test_manual_rate_cannot_overwrite_pounds_with_pence(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    url = "/api/portfolio/fx-rates"
    payload = {"base_currency": "EUR", "quote_currency": "GBP",
               "rate_date": date.today().isoformat(), "rate": 1.17}
    saved = signed_request(client, SECRET, tenant, user, "POST", url, json_body=payload)
    assert saved.status_code == 201, saved.text
    for field in ("quote_currency", "base_currency"):
        for code in ("GBp", "GBX", "ZAc", "ILA"):
            invalid = {**payload, field: code, "rate": 0.0117}
            res = signed_request(client, SECRET, tenant, user, "POST", url, json_body=invalid)
            assert res.status_code == 422, res.text
    rates = signed_request(client, SECRET, tenant, user, "GET", url)
    assert rates.json()["items"] == [saved.json()]


def test_cash_summary_and_currency_scenario_use_the_same_units(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    today = date.today().isoformat()
    res = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/fx-rates",
        json_body={"base_currency": "EUR", "quote_currency": "GBP", "rate": 1.17, "rate_date": today},
    )
    assert res.status_code == 201, res.text
    for currency in ("GBP", "GBp"):
        res = signed_request(
            client, SECRET, tenant, user, "PUT", "/api/portfolio/cash",
            json_body={"currency": currency, "balance": 100, "as_of": today},
        )
        assert res.status_code == 200, res.text
    summary = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/summary")
    assert summary.json()["total_value"] == 118.17
    for shock in ("GBP", "GBX"):
        res = signed_request(
            client, SECRET, tenant, user, "POST", "/api/portfolio/what-if/scenario",
            json_body={"kind": "currency", "currency": shock, "shock_pct": -10},
        )
        assert res.status_code == 200, res.text
        out = res.json()
        assert out["base_total_known_base"] == 118.17
        assert out["total_impact_base"] == -11.82
        assert out["coverage"]["complete"]
        assert {row["ticker"]: row["value_base"] for row in out["contributions"]} == {
            "Efectivo GBP": 117.0, "Efectivo GBp": 1.17,
        }

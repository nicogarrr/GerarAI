"""Venta con credit_cash y GET /cash agregado por divisa.

Fija: la venta suma al efectivo previo (100 -> 399), con filas duplicadas suma
TODAS y deja una sola; sin credit_cash la caja no se toca; la
cache se invalida tras la venta; GET /cash suma duplicados por divisa.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import app.api.routes.portfolio as portfolio_route
from app.core.database import SessionLocal
from app.models import CashBalance
from tests.auth_helpers import signed_request
from tests.test_portfolio_cash_put_contracts import _rows, _seed, _tenant_id
from tests.test_portfolio_cash_route import SECRET, _client

TX = "/api/portfolio/transactions"
CASH = "/api/portfolio/cash"


def _buy(client, tenant, user):
    res = signed_request(client, SECRET, tenant, user, "POST", TX, json_body={
        "ticker": "AAPL", "action": "buy", "quantity": 5, "price": 100,
        "trade_date": "2026-11-30", "currency": "USD"})
    assert res.status_code == 201, res.text


def _sell(client, tenant, user, **extra):
    body = {"ticker": "AAPL", "action": "sell", "quantity": 2, "price": 150, "fees": 1,
            "trade_date": "2026-11-30", "currency": "USD", **extra}
    return signed_request(client, SECRET, tenant, user, "POST", TX, json_body=body)


def test_sale_adds_proceeds_to_existing_cash(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    row_id = _seed(tid, "USD", "100.00", "100.00", source="ibkr")
    _buy(client, tenant, user)
    assert _sell(client, tenant, user, credit_cash=True).status_code == 201
    (row,) = _rows(tid, "USD")
    assert row.id == row_id
    assert row.balance == Decimal("399.00") and row.settled_cash == Decimal("399.00")
    assert row.source == "sale" and row.as_of == date(2026, 11, 30)


def test_sale_with_duplicate_rows_sums_all_and_leaves_one(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    first = _seed(tid, "USD", "100.00", "100.00")
    _seed(tid, "USD", "50.00", "50.00")
    _seed(tid, "USD", "25.00", "25.00")
    _buy(client, tenant, user)
    assert _sell(client, tenant, user, credit_cash=True).status_code == 201
    (row,) = _rows(tid, "USD")
    assert row.id == first
    assert row.balance == Decimal("474.00")  # 175 + 299, no 100 + 299 ni solo 299


def test_sale_does_not_touch_cash_of_other_currency(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    _seed(tid, "EUR", "70.00", "70.00")
    _buy(client, tenant, user)
    assert _sell(client, tenant, user, credit_cash=True).status_code == 201
    (eur,) = _rows(tid, "EUR")
    (usd,) = _rows(tid, "USD")
    assert eur.balance == Decimal("70.00") and usd.balance == Decimal("299.00")


def test_sell_without_credit_cash_leaves_cash_unchanged(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    _seed(tid, "USD", "100.00", "100.00")
    _buy(client, tenant, user)
    assert _sell(client, tenant, user).status_code == 201  # credit_cash por defecto False
    assert _sell(client, tenant, user, credit_cash=False).status_code == 201
    (row,) = _rows(tid, "USD")
    assert row.balance == Decimal("100.00") and row.source == "ibkr"


def test_batch_credits_only_opted_in_sales_and_delete_reverses(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    _seed(tid, "USD", "100.00", "100.00")
    calls = []
    monkeypatch.setattr(portfolio_route, "invalidate_portfolio_cache", lambda *a, **k: calls.append(k))
    base = {"ticker": "AAPL", "trade_date": "2026-11-30", "currency": "USD"}
    res = signed_request(client, SECRET, tenant, user, "POST", TX + "/batch", json_body={"transactions": [
        {**base, "action": "buy", "quantity": 5, "price": 100},
        {**base, "action": "sell", "quantity": 2, "price": 150, "fees": 1, "credit_cash": True},
        {**base, "action": "sell", "quantity": 1, "price": 200, "credit_cash": False},
    ]})
    assert res.status_code == 201, res.text
    (row,) = _rows(tid, "USD")
    assert row.balance == Decimal("399.00") and row.settled_cash == Decimal("399.00")
    assert len(calls) == 1
    credited_id = res.json()["transaction_ids"][1]
    deleted = signed_request(client, SECRET, tenant, user, "DELETE", f"{TX}/{credited_id}")
    assert deleted.status_code < 300, deleted.text
    (row,) = _rows(tid, "USD")
    assert row.balance == Decimal("100.00")


def test_sale_invalidates_cache_only_when_cash_is_credited(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    calls = []
    monkeypatch.setattr(portfolio_route, "invalidate_portfolio_cache", lambda *a, **k: calls.append(k))
    _buy(client, tenant, user)
    n = len(calls)
    assert _sell(client, tenant, user).status_code == 201
    assert len(calls) == n
    assert _sell(client, tenant, user, credit_cash=True).status_code == 201
    assert len(calls) == n + 1 and calls[-1].get("db") is not None


def test_get_cash_sums_duplicates_per_currency(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    _seed(tid, "USD", "100.00", "90.00", source="ibkr")
    _seed(tid, "USD", "50.50", "40.25", source="manual")
    _seed(tid, "EUR", "7.00", "7.00")
    with SessionLocal() as db:
        db.info["tenant_id"] = tid
        db.add(CashBalance(currency="USD", balance=Decimal("1"), settled_cash=Decimal("1"),
                           interest_rate=Decimal("0"), source="x", as_of=date(2026, 12, 1)))
        db.commit()
    res = signed_request(client, SECRET, tenant, user, "GET", CASH)
    assert res.status_code == 200, res.text
    by = {row["currency"]: row for row in res.json()}
    assert len(res.json()) == 2
    assert by["USD"]["balance"] == 151.5 and by["USD"]["settled_cash"] == 131.25
    assert by["USD"]["interest_rate"] == 0.015 and by["USD"]["source"] == "ibkr"
    assert by["USD"]["as_of"] == "2026-12-01"  # la fecha mas reciente
    assert by["EUR"]["balance"] == 7.0
    assert set(by["USD"]) == {"currency", "balance", "settled_cash", "interest_rate", "source", "as_of"}




def test_batch_oversell_keeps_cash_unchanged(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    _seed(tid, "USD", "100.00", "100.00")
    _buy(client, tenant, user)
    base = {"ticker": "AAPL", "trade_date": "2026-11-30", "currency": "USD", "action": "sell",
            "price": 150, "credit_cash": True}
    res = signed_request(client, SECRET, tenant, user, "POST", TX + "/batch", json_body={"transactions": [
        {**base, "quantity": 2}, {**base, "quantity": 100},
    ]})
    assert res.status_code == 409, res.text
    (row,) = _rows(tid, "USD")
    assert row.balance == Decimal("100.00")

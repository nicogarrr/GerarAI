"""GET /api/portfolio/cash con response_model: el wire es el contrato.

La ruta devolvia una lista free-form (SELECT CashBalance directo, sin
servicio). Sin consumidor en el front: el contrato lo fija el
response_model. Servicio real contra SQLite, sin mock del payload.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import CashBalance, Tenant
from app.schemas.api import CashBalanceOut
from tests.auth_helpers import auth_settings, signed_request

SECRET = "portfolio-cash-route-test-secret-32ch"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"portfolio-cash-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Portfolio cash route test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "portfolio-cash-user"


def test_cash_empty(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")

    assert res.status_code == 200, res.text
    assert res.json() == []


def test_cash_put_upserts_manual_balance(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    first = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/portfolio/cash",
        json_body={"currency": "EUR", "balance": 2500.5, "as_of": "2026-11-30"},
    )
    assert first.status_code == 200, first.text
    row = first.json()
    CashBalanceOut.model_validate(row)
    assert row == {
        "currency": "EUR",
        "balance": 2500.5,
        "settled_cash": 2500.5,
        "interest_rate": 0.0,
        "source": "manual",
        "as_of": "2026-11-30",
    }

    second = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/portfolio/cash",
        json_body={"currency": "EUR", "balance": 2600.0, "as_of": "2026-11-30"},
    )
    assert second.status_code == 200, second.text
    assert second.json()["balance"] == 2600.0

    listing = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")
    assert listing.status_code == 200, listing.text
    mine = [entry for entry in listing.json() if entry["currency"] == "EUR" and entry["source"] == "manual"]
    assert len(mine) == 1
    assert mine[0]["balance"] == 2600.0


def test_cash_put_rejects_future_date(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/portfolio/cash",
        json_body={"currency": "EUR", "balance": 100, "as_of": "2099-01-01"},
    )
    assert res.status_code == 422, res.text


def test_cash_wire(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    db = SessionLocal()
    tenant_row = db.query(Tenant).filter(Tenant.external_id == tenant).one()
    db.info["tenant_id"] = tenant_row.id
    db.add(CashBalance(
        currency="EUR", balance=Decimal("1234.56"), settled_cash=Decimal("1200.00"),
        interest_rate=Decimal("0.015"), source="ibkr",
    ))
    db.commit()
    db.close()

    res = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")

    assert res.status_code == 200, res.text
    payload = res.json()
    mine = [row for row in payload if row["currency"] == "EUR" and row["source"] == "ibkr"]
    assert len(mine) == 1
    row = mine[0]
    CashBalanceOut.model_validate(row)
    assert row["balance"] == 1234.56
    assert row["settled_cash"] == 1200.0
    assert row["interest_rate"] == 0.015
    assert row["as_of"] is not None
    assert set(row) == {"currency", "balance", "settled_cash", "interest_rate", "source", "as_of"}


def test_cash_put_consolidates_duplicate_rows(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    db = SessionLocal()
    tenant_row = db.query(Tenant).filter(Tenant.external_id == tenant).one()
    db.info["tenant_id"] = tenant_row.id
    for amount in ("100.00", "50.00"):
        db.add(CashBalance(currency="EUR", balance=Decimal(amount), settled_cash=Decimal(amount), source="ibkr"))
    db.commit()
    db.close()

    res = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/portfolio/cash",
        json_body={"currency": "EUR", "balance": 200, "as_of": "2026-11-30"},
    )
    assert res.status_code == 200, res.text
    listing = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")
    mine = [entry for entry in listing.json() if entry["currency"] == "EUR"]
    assert len(mine) == 1
    assert mine[0]["balance"] == 200.0


def test_sell_with_credit_cash_adds_net_proceeds(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    buy = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={
            "ticker": "AAPL", "action": "buy", "quantity": 5, "price": 100,
            "trade_date": "2026-11-30", "currency": "USD",
        },
    )
    assert buy.status_code == 201, buy.text
    sell = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={
            "ticker": "AAPL", "action": "sell", "quantity": 2, "price": 150,
            "fees": 1, "trade_date": "2026-11-30", "currency": "USD",
            "credit_cash": True,
        },
    )
    assert sell.status_code == 201, sell.text
    cash = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")
    assert cash.status_code == 200, cash.text
    usd = [entry for entry in cash.json() if entry["currency"] == "USD"]
    assert len(usd) == 1
    assert usd[0]["balance"] == 299.0
    assert usd[0]["source"] == "sale"


def _buy_sell_credited(client, tenant: str, user: str) -> tuple[int, int]:
    buy = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={
            "ticker": "AAPL", "action": "buy", "quantity": 5, "price": 100,
            "trade_date": "2026-11-30", "currency": "USD",
        },
    )
    assert buy.status_code == 201, buy.text
    sell = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={
            "ticker": "AAPL", "action": "sell", "quantity": 2, "price": 150,
            "fees": 1, "trade_date": "2026-11-30", "currency": "USD",
            "credit_cash": True,
        },
    )
    assert sell.status_code == 201, sell.text
    return buy.json()["id"], sell.json()["id"]


def _usd_cash(client, tenant: str, user: str) -> float:
    cash = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")
    assert cash.status_code == 200, cash.text
    usd = [entry for entry in cash.json() if entry["currency"] == "USD"]
    return usd[0]["balance"] if usd else 0.0


def test_backdated_sale_does_not_move_cash_as_of(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    buy = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={
            "ticker": "AAPL", "action": "buy", "quantity": 5, "price": 100,
            "trade_date": "2024-01-02", "currency": "USD",
        },
    )
    assert buy.status_code == 201, buy.text
    cash = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/portfolio/cash",
        json_body={"currency": "USD", "balance": 1000, "as_of": "2026-12-01"},
    )
    assert cash.status_code == 200, cash.text
    sell = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={
            "ticker": "AAPL", "action": "sell", "quantity": 1, "price": 150,
            "trade_date": "2024-06-03", "currency": "USD", "credit_cash": True,
        },
    )
    assert sell.status_code == 201, sell.text
    listing = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")
    usd = [entry for entry in listing.json() if entry["currency"] == "USD"][0]
    assert usd["balance"] == 1150.0
    assert usd["as_of"] == "2026-12-01"


def test_delete_sale_reverses_cash_credit(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    _, sell_id = _buy_sell_credited(client, tenant, user)
    assert _usd_cash(client, tenant, user) == 299.0

    deleted = signed_request(
        client, SECRET, tenant, user, "DELETE", f"/api/portfolio/transactions/{sell_id}"
    )
    assert deleted.status_code == 204, deleted.text
    assert _usd_cash(client, tenant, user) == 0.0
    positions = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/positions")
    aapl = [p for p in positions.json()["items"] if p["ticker"] == "AAPL"]
    assert aapl[0]["quantity"] == 5.0


def test_edit_sale_replaces_cash_credit(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    _, sell_id = _buy_sell_credited(client, tenant, user)
    assert _usd_cash(client, tenant, user) == 299.0

    edited = signed_request(
        client, SECRET, tenant, user, "PUT", f"/api/portfolio/transactions/{sell_id}",
        json_body={
            "ticker": "AAPL", "action": "sell", "quantity": 2, "price": 200,
            "fees": 1, "trade_date": "2026-11-30", "currency": "USD",
        },
    )
    assert edited.status_code == 200, edited.text
    assert _usd_cash(client, tenant, user) == 399.0
    positions = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/positions")
    aapl = [p for p in positions.json()["items"] if p["ticker"] == "AAPL"]
    assert aapl[0]["quantity"] == 3.0


def test_delete_holding_reverses_all_credited_sales(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    _buy_sell_credited(client, tenant, user)
    assert _usd_cash(client, tenant, user) == 299.0

    deleted = signed_request(
        client, SECRET, tenant, user, "DELETE", "/api/portfolio/holdings/AAPL"
    )
    assert deleted.status_code == 204, deleted.text
    assert _usd_cash(client, tenant, user) == 0.0

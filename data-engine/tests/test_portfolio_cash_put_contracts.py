"""PUT /api/portfolio/cash: contratos que protegen el saldo manual.

Cada prueba fija una propiedad que antes no vigilaba nadie: actualizar la fila
existente (balance Y settled_cash, sin duplicar), validacion 422 de divisa y
decimales, invalidacion de la cache de cartera y aislamiento entre tenants con
la misma divisa.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

import app.api.routes.portfolio as portfolio_route
from app.core.database import SessionLocal
from app.models import CashBalance, Tenant
from tests.auth_helpers import signed_request
from tests.test_portfolio_cash_route import SECRET, _client
from tests.test_workflows_run_id_fallback import explicit_scope_only  # noqa: F401

URL = "/api/portfolio/cash"


def _tenant_id(external_id: str) -> int:
    with SessionLocal() as db:
        return db.query(Tenant).filter(Tenant.external_id == external_id).one().id


def _seed(tenant_id: int, currency: str, balance: str, settled: str, source: str = "ibkr") -> int:
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        row = CashBalance(currency=currency, balance=Decimal(balance), settled_cash=Decimal(settled),
                          interest_rate=Decimal("0.015"), source=source, as_of=date(2026, 1, 2))
        db.add(row)
        db.commit()
        return row.id


def _rows(tenant_id: int, currency: str) -> list[CashBalance]:
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        return list(db.query(CashBalance).filter(CashBalance.currency == currency,
                                                 CashBalance.tenant_id == tenant_id).order_by(CashBalance.id))


def _put(client, tenant, user, body):
    return signed_request(client, SECRET, tenant, user, "PUT", URL, json_body=body)


def test_put_updates_existing_row_balance_and_settled_cash_together(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    row_id = _seed(tid, "USD", "100.00", "80.00")  # fila IBKR con settled distinto
    res = _put(client, tenant, user, {"currency": "USD", "balance": 321.45, "as_of": "2026-11-30"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["balance"] == 321.45 and body["settled_cash"] == 321.45
    assert body["source"] == "manual" and body["interest_rate"] == 0.015  # el tipo no se toca
    (row,) = _rows(tid, "USD")  # sin duplicar
    assert row.id == row_id
    assert row.balance == Decimal("321.45") and row.settled_cash == Decimal("321.45")
    assert row.source == "manual" and row.as_of == date(2026, 11, 30)


def test_put_creates_row_with_same_figure_in_both_columns(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    res = _put(client, tenant, user, {"currency": "GBP", "balance": -15.5, "as_of": "2026-11-30"})
    assert res.status_code == 200, res.text
    (row,) = _rows(_tenant_id(tenant), "GBP")
    assert row.balance == Decimal("-15.50") and row.settled_cash == Decimal("-15.50")
    assert row.as_of == date(2026, 11, 30) and row.interest_rate == Decimal("0")


@pytest.mark.parametrize("currency", ["EU", "abc", "EUROS", "12!"])
def test_put_rejects_non_currency_codes_with_422_and_writes_nothing(monkeypatch, currency):
    client, tenant, user = _client(monkeypatch)
    res = _put(client, tenant, user, {"currency": currency, "balance": 10})
    assert res.status_code == 422, res.text
    assert _rows(_tenant_id(tenant), currency) == []


def test_put_rejects_a_code_that_is_not_a_currency_with_its_message(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    res = _put(client, tenant, user, {"currency": "abc", "balance": 10})
    assert res.status_code == 422
    assert "currency code" in res.text


@pytest.mark.parametrize("balance", [12.345, 0.001, 99.999])
def test_put_rejects_more_than_two_decimals_instead_of_rounding(monkeypatch, balance):
    client, tenant, user = _client(monkeypatch)
    res = _put(client, tenant, user, {"currency": "EUR", "balance": balance})
    assert res.status_code == 422, res.text
    assert "2 decimal" in res.text
    assert _rows(_tenant_id(tenant), "EUR") == []


def test_put_accepts_exactly_two_decimals_and_whole_numbers(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    assert _put(client, tenant, user, {"currency": "EUR", "balance": 12.3}).status_code == 200
    assert _put(client, tenant, user, {"currency": "EUR", "balance": 12.35}).json()["balance"] == 12.35
    assert _put(client, tenant, user, {"currency": "EUR", "balance": 7}).json()["balance"] == 7.0


def test_put_invalidates_the_portfolio_cache_after_commit_only_on_success(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    calls = []

    def spy(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(portfolio_route, "invalidate_portfolio_cache", spy)
    assert _put(client, tenant, user, {"currency": "EUR", "balance": 1.5}).status_code == 200
    assert len(calls) == 1 and calls[0][1].get("db") is not None
    assert _put(client, tenant, user, {"currency": "EUR", "balance": 1.555}).status_code == 422
    assert len(calls) == 1  # la validacion fallida no invalida nada


def test_two_tenants_with_the_same_currency_keep_separate_rows(monkeypatch, explicit_scope_only):  # noqa: F811
    """Sin el listener global, solo el predicado de la ruta separa los tenants."""
    client, tenant_a, user = _client(monkeypatch)
    tid_a = _tenant_id(tenant_a)
    row_a = _seed(tid_a, "EUR", "1000.00", "1000.00")  # id menor: la primera que vería una query sin tenant
    with SessionLocal() as db:
        tenant_b = Tenant(external_id=f"{tenant_a}-b", name="tenant b")
        db.add(tenant_b)
        db.commit()
        tid_b = tenant_b.id
        external_b = tenant_b.external_id
    res = _put(client, external_b, "user-b", {"currency": "EUR", "balance": 5.25, "as_of": "2026-11-30"})
    assert res.status_code == 200, res.text
    (still_a,) = _rows(tid_a, "EUR")
    assert still_a.id == row_a and still_a.balance == Decimal("1000.00")
    assert still_a.source == "ibkr"
    (mine_b,) = _rows(tid_b, "EUR")
    assert mine_b.id != row_a and mine_b.balance == Decimal("5.25")
    # y una segunda escritura de B actualiza SU fila, no la de A
    assert _put(client, external_b, "user-b", {"currency": "EUR", "balance": 6.5}).status_code == 200
    assert _rows(tid_a, "EUR")[0].balance == Decimal("1000.00")
    assert _rows(tid_b, "EUR")[0].balance == Decimal("6.50")


def test_put_only_touches_the_row_of_the_requested_currency(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    _seed(tid, "USD", "10.00", "10.00")  # id menor y otra divisa
    assert _put(client, tenant, user, {"currency": "EUR", "balance": 3}).status_code == 200
    assert _rows(tid, "USD")[0].balance == Decimal("10.00")
    assert _rows(tid, "EUR")[0].balance == Decimal("3.00")


def test_put_stores_the_canonical_currency_code_and_reuses_the_row(monkeypatch):
    client, tenant, user = _client(monkeypatch)
    tid = _tenant_id(tenant)
    assert _put(client, tenant, user, {"currency": " usd ", "balance": 1}).json()["currency"] == "USD"
    assert _put(client, tenant, user, {"currency": "USD", "balance": 2}).json()["balance"] == 2.0
    assert len(_rows(tid, "USD")) == 1
    # GBp (peniques) es una divisa distinta de GBP: no se pasa a mayusculas a ciegas
    assert _put(client, tenant, user, {"currency": "GBp", "balance": 3}).json()["currency"] == "GBp"
    assert _rows(tid, "GBp")[0].balance == Decimal("3.00")

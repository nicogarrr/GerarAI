"""PUT /api/portfolio/transactions/{id} con response_model.

La edicion solo admite transacciones buy/sell (una accion de caja se
rechaza con 400 porque rebuild_position solo replaya buy/sell): la
respuesta encaja exactamente en PortfolioTransactionOut del listado.
Servicio real, sin mock del payload.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, Tenant, Transaction
from app.schemas.api import PortfolioTransactionOut
from app.services.ibkr_import_service import IBKRImportService
from tests.auth_helpers import auth_settings, signed_request

SECRET = "portfolio-tx-put-route-test-secret-32"


def _client(monkeypatch) -> tuple[TestClient, str, str]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"portfolio-tx-put-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Portfolio tx put route test"))
    db.commit()
    db.close()
    return TestClient(main.app), tenant_ext, "portfolio-tx-put-user"


def _company_and_buy(client, tenant: str, user: str, suffix: str) -> tuple[str, int]:
    db = SessionLocal()
    tenant_row = db.query(Tenant).filter(Tenant.external_id == tenant).one()
    db.info["tenant_id"] = tenant_row.id
    ticker = f"TXU{suffix}{uuid4().hex[:4].upper()}"
    db.add(Company(
        ticker=ticker, name="Tx put route test co", exchange="TEST",
        currency="EUR", company_type="stock", valuation_model="dcf",
    ))
    db.commit()
    db.close()
    res = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={
            "ticker": ticker, "action": "buy", "quantity": "10", "price": "100",
            "trade_date": "2026-10-28", "currency": "EUR",
        },
    )
    assert res.status_code == 201, res.text
    return ticker, res.json()["id"]


def test_put_buy_wire(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker, tx_id = _company_and_buy(client, tenant, user, "W")

    res = signed_request(
        client, SECRET, tenant, user, "PUT", f"/api/portfolio/transactions/{tx_id}",
        json_body={
            "ticker": ticker, "action": "buy", "quantity": "12", "price": "101",
            "trade_date": "2026-10-29", "currency": "EUR", "fees": "2",
            "notes": "edicion",
        },
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    PortfolioTransactionOut.model_validate(payload)
    assert payload["id"] == tx_id
    assert payload["action"] == "buy"
    assert payload["quantity"] == 12.0
    assert payload["price"] == 101.0
    assert payload["fees"] == 2.0
    assert payload["trade_date"] == "2026-10-29"
    assert payload["notes"] == "edicion"
    position = _position(client, tenant, user, ticker)
    assert position["quantity"] == 12.0
    assert position["cost_basis_native"] == 1214.0


def test_put_cash_action_rejected_400(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker, tx_id = _company_and_buy(client, tenant, user, "C")

    res = signed_request(
        client, SECRET, tenant, user, "PUT", f"/api/portfolio/transactions/{tx_id}",
        json_body={
            "ticker": ticker, "action": "dividend", "quantity": "0", "price": "2",
            "trade_date": "2026-10-29", "currency": "EUR",
        },
    )

    assert res.status_code == 400, res.text


def test_put_missing_404(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)

    res = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/portfolio/transactions/999999999",
        json_body={
            "ticker": "ZZZZ", "action": "buy", "quantity": "1", "price": "1",
            "trade_date": "2026-10-29", "currency": "EUR",
        },
    )

    assert res.status_code == 404, res.text


def _position(client: TestClient, tenant: str, user: str, ticker: str) -> dict:
    response = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/positions")
    assert response.status_code == 200, response.text
    return next(row for row in response.json()["items"] if row["ticker"] == ticker)


@pytest.mark.parametrize("includes_fees", [False, True])
def test_updating_only_note_keeps_broker_snapshot_and_coverage(monkeypatch, includes_fees) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker = f"FLEX{uuid4().hex[:4].upper()}"
    with SessionLocal() as db:
        db.info["tenant_id"] = db.query(Tenant).filter(Tenant.external_id == tenant).one().id
        # The broker's 10 shares and the 3 visible ledger shares are independent facts.
        result = IBKRImportService().import_flex_xml(
            db,
            "<FlexQueryResponse><FlexStatements><FlexStatement>"
            f'<OpenPosition accountId="U1" symbol="{ticker}" position="10" markPrice="120" '
            'costBasisPrice="80" costBasisCurrency="EUR" currency="EUR" reportDate="2026-10-28"/>'
            f'<Trade accountId="U1" symbol="{ticker}" tradeID="note-fixture" buySell="BUY" '
            'quantity="3" tradePrice="80" ibCommission="1" currency="EUR" tradeDate="2026-10-26"/>'
            "</FlexStatement></FlexStatements></FlexQueryResponse>",
        )
        assert result["positions_imported"] == 1
        assert result["trades_imported"] == 1
        tx_id = db.query(Transaction).one().id

    before = _position(client, tenant, user, ticker)
    assert before["source"] == "ibkr_flex"
    assert before["quantity"] == 10
    assert before["cost_basis_native"] is None
    assert before["cost_reconciliation"]["reason"] == "quantity_mismatch"

    for note in ("nota de prueba", None):
        payload = {
            "ticker": ticker.lower(), "action": "buy", "quantity": "3", "price": "80",
            "trade_date": "2026-10-26", "currency": "eur", "notes": note,
        }
        if includes_fees:
            payload["fees"] = "1.0000"
        response = signed_request(
            client, SECRET, tenant, user, "PUT", f"/api/portfolio/transactions/{tx_id}",
            json_body=payload,
        )
        assert response.status_code == 200, response.text
        assert response.json()["notes"] == note and response.json()["fees"] == 1.0

        after = _position(client, tenant, user, ticker)
        for key in ("quantity", "source", "market_value", "cost_basis_native", "cost_reconciliation"):
            assert after[key] == before[key], key

    with SessionLocal() as db:
        db.info["tenant_id"] = db.query(Tenant).filter(Tenant.external_id == tenant).one().id
        trade = db.get(Transaction, tx_id)
        assert trade is not None
        assert trade.external_id == "note-fixture" and trade.raw_payload["tradeID"] == "note-fixture"


def test_note_preserves_credited_sale_but_explicit_opt_out_still_reverses(monkeypatch) -> None:
    client, tenant, user = _client(monkeypatch)
    ticker, _ = _company_and_buy(client, tenant, user, "S")
    sale = {
        "ticker": ticker, "action": "sell", "quantity": 2, "price": 150,
        "fees": 1, "trade_date": "2026-10-29", "currency": "EUR",
    }
    created = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/transactions",
        json_body={**sale, "credit_cash": True},
    )
    assert created.status_code == 201, created.text
    target = f"/api/portfolio/transactions/{created.json()['id']}"

    def cash() -> dict:
        response = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/cash")
        assert response.status_code == 200, response.text
        return next(row for row in response.json() if row["currency"] == "EUR")

    original = cash()
    assert original["balance"] == 299 and original["source"] == "sale"
    note = signed_request(
        client, SECRET, tenant, user, "PUT", target, json_body={**sale, "notes": "venta parcial"},
    )
    assert note.status_code == 200, note.text
    assert cash() == original

    changed = signed_request(
        client, SECRET, tenant, user, "PUT", target, json_body={**sale, "credit_cash": False},
    )
    assert changed.status_code == 200, changed.text
    assert cash()["balance"] == 0

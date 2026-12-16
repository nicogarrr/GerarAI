"""POST /api/portfolio/import/ibkr/xml con response_model.

Forma medida contra IBKRImportService.import_flex_xml (rama confirmada):
las 23 claves siempre. dry_run/reconcile destructivo nunca llegan al wire
desde la ruta (solo pasa expected_account_id y max_statement_age_days).
La ruta exige tenant propietario Flex (settings medidos en
_require_ibkr_owner). Servicio real, sin mock.
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from app.api.routes import portfolio as portfolio_module
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Tenant, Transaction
from app.schemas.api import PortfolioIbkrXmlImportOut
from tests.auth_helpers import auth_settings, signed_request

SECRET = "portfolio-ibkr-xml-test-secret---"


def _client(monkeypatch) -> tuple[TestClient, str, str, int]:
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    tenant_ext = f"portfolio-ibkr-xml-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=tenant_ext, name="Portfolio ibkr xml test"))
    db.commit()
    tenant_id = db.query(Tenant).filter(Tenant.external_id == tenant_ext).one().id
    db.close()
    monkeypatch.setattr(
        portfolio_module,
        "get_settings",
        lambda: SimpleNamespace(
            ibkr_flex_tenant_id=tenant_id, ibkr_flex_account_id="U1"
        ),
    )
    return TestClient(main.app), tenant_ext, "portfolio-ibkr-xml-user", tenant_id


def test_xml_import_wire(monkeypatch) -> None:
    client, tenant, user, _ = _client(monkeypatch)
    day = date.today().strftime("%Y%m%d")
    xml = (
        '<FlexQueryResponse><FlexStatements><FlexStatement accountId="U1" '
        f'toDate="{day}"><Trade symbol="AAPL" tradeID="X1" buySell="BUY" '
        f'quantity="1" tradePrice="10" tradeDate="{day}" currency="USD"/>'
        "</FlexStatement></FlexStatements></FlexQueryResponse>"
    )

    res = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/import/ibkr/xml",
        json_body={"xml": xml},
    )

    assert res.status_code == 200, res.text
    payload = res.json()
    PortfolioIbkrXmlImportOut.model_validate(payload)
    # Las 23 claves de la rama confirmada, ni una mas ni una menos.
    assert set(payload) == {
        "status",
        "price_backfills_enqueued",
        "positions_imported",
        "valuation_hold_kept",
        "cost_review_required",
        "cash_imported",
        "trades_imported",
        "raw_rows_stored",
        "raw_rows_already_present",
        "raw_rows_pruned",
        "fx_conversions_imported",
        "fx_conversions_skipped",
        "trades_cancelled",
        "dividends_imported",
        "fees_imported",
        "cash_transactions_imported",
        "rows_skipped",
        "unattributed_cash_rows",
        "row_errors",
        "positions_closed",
        "cash_removed",
        "reconcile_blocked",
        "portfolio_snapshot_id",
    }
    assert payload["status"] == "imported"
    assert payload["trades_imported"] == 1
    assert payload["row_errors"] == []
    assert payload["portfolio_snapshot_id"] > 0


@pytest.mark.parametrize("edit", ["notes", "trade_date", "ticker", "quantity", "price", "fees"])
def test_resync_cannot_certify_edited_buy_by_trade_id(monkeypatch, edit):
    """El siguiente extracto vuelve a ser Flex, pero la compra local puede no serlo."""
    client, tenant, user, tenant_id = _client(monkeypatch)
    monkeypatch.setattr("app.services.company_enrichment_service.CompanyEnrichmentService.enrich", lambda *a: False)
    monkeypatch.setattr("app.services.market_close_sync.enqueue_price_backfills", lambda *a, **k: 0)
    monkeypatch.setattr("app.services.dca_on_add.enqueue_dca_on_add", lambda *a, **k: 0)
    ticker = "RC" + uuid4().hex[:6].upper()
    today = date.today()
    bought = today - timedelta(days=4)

    def sync(symbol, qty, report_day):
        xml = (
            '<FlexQueryResponse><FlexStatements><FlexStatement accountId="U1" '
            f'toDate="{report_day:%Y%m%d}">'
            f'<OpenPosition accountId="U1" symbol="{symbol}" position="{qty}" markPrice="120" '
            f'costBasisPrice="100" costBasisCurrency="EUR" currency="EUR" reportDate="{report_day:%Y%m%d}"/>'
            f'<Trade accountId="U1" symbol="{ticker}" tradeID="RC1" buySell="BUY" '
            f'quantity="10" tradePrice="100" currency="EUR" tradeDate="{bought:%Y%m%d}"/>'
            "</FlexStatement></FlexStatements></FlexQueryResponse>"
        )
        res = signed_request(
            client, SECRET, tenant, user, "POST", "/api/portfolio/import/ibkr/xml",
            json_body={"xml": xml},
        )
        assert res.status_code == 200, res.text
        return res.json()

    def position(symbol):
        res = signed_request(client, SECRET, tenant, user, "GET", "/api/portfolio/positions")
        assert res.status_code == 200, res.text
        return next(row for row in res.json()["items"] if row["ticker"] == symbol)

    assert sync(ticker, 10, today - timedelta(days=1))["trades_imported"] == 1
    assert position(ticker)["cost_reconciliation"]["status"] == "ok"
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        tx_id = db.query(Transaction).one().id

    # Importes dentro de la tolerancia agregada: debe pesar la evidencia de cada pata.
    payload = {
        "ticker": "NEW" + ticker if edit == "ticker" else ticker, "action": "buy",
        "quantity": 8 if edit == "quantity" else 10,
        "price": "100.01" if edit == "price" else "100",
        "fees": "0.01" if edit == "fees" else "0",
        "trade_date": (bought + timedelta(days=1) if edit == "trade_date" else bought).isoformat(),
        "currency": "EUR", "notes": "nota",
    }
    res = signed_request(
        client, SECRET, tenant, user, "PUT", f"/api/portfolio/transactions/{tx_id}",
        json_body=payload,
    )
    assert res.status_code == 200, res.text
    assert sync(payload["ticker"], payload["quantity"], today)["trades_imported"] == 0
    row = position(payload["ticker"])
    assert row["source"] == "ibkr_flex"
    assert row["quantity"] == payload["quantity"] and row["market_price"] == 120
    if edit == "notes":
        assert row["cost_reconciliation"]["status"] == "ok"
        assert row["cost_basis_native"] == 1000
    else:
        assert row["cost_reconciliation"]["status"] == "not_comparable"
        assert row["cost_reconciliation"]["reason"] == "trade_evidence_mismatch"
        assert row["cost_basis_native"] is None and row["unrealized_pnl_native"] is None
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        tx = db.query(Transaction).one()
        assert tx.id == tx_id and tx.raw_payload["tradeID"] == tx.external_id == "RC1"
        assert tx.raw_payload["symbol"] == ticker and tx.raw_payload["quantity"] == "10"
        assert tx.raw_payload["tradePrice"] == "100" and tx.raw_payload["notes"] == "nota"

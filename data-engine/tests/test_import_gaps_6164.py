"""Huecos de #6164 (import IBKR Flex y CSV): multiplier, lote estable, campos
exigidos por tipo de fila, CashTransaction feliz y cantidad minuscula."""

from xml.etree import ElementTree

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Tenant, Transaction
from app.services import ibkr_import_service as ibkr
from app.services.ibkr_import_service import IBKRImportService
from app.services.transaction_import_service import (
    ParsedTransaction,
    TransactionImportCommitRequest,
    TransactionImportService,
)


def _el(xml: str) -> ElementTree.Element:
    return ElementTree.fromstring(xml)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)
    monkeypatch.setattr(
        "app.services.company_enrichment_service.CompanyEnrichmentService.enrich", lambda *a: False
    )
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        tenant = Tenant(external_id="gaps-6164", name="Gaps 6164")
        session.add(tenant)
        session.flush()
        session.info["tenant_id"] = tenant.id
        yield session


# --- _is_non_share_row: lectura localizada del multiplier ---------------------

@pytest.mark.parametrize("multiplier", ["1", "1.0", "1,0", "1.00"])
def test_multiplier_one_in_any_notation_is_a_share_row(multiplier):
    assert ibkr._is_non_share_row(_el(f'<Trade assetCategory="STK" multiplier="{multiplier}"/>')) is False


@pytest.mark.parametrize("multiplier", ["2", "100", "0,5", "50"])
def test_multiplier_other_than_one_is_not_a_share_row(multiplier):
    assert ibkr._is_non_share_row(_el(f'<Trade assetCategory="STK" multiplier="{multiplier}"/>')) is True


def test_no_multiplier_is_a_share_row():
    assert ibkr._is_non_share_row(_el('<Trade assetCategory="STK"/>')) is False


# --- _missing_trade_fields: CASH y no acciones no exigen campos ----------------

def test_cash_and_non_share_trades_require_no_fields():
    assert ibkr._missing_trade_fields(_el('<Trade assetCategory="CASH" symbol="EUR.USD"/>')) == []
    assert ibkr._missing_trade_fields(_el('<Trade assetCategory="cash" symbol="EUR.USD"/>')) == []
    assert ibkr._missing_trade_fields(_el('<Trade assetCategory="OPT" symbol="X" multiplier="100"/>')) == []
    # control: una accion sin campos si los exige
    missing = ibkr._missing_trade_fields(_el('<Trade assetCategory="STK" symbol="AAPL"/>'))
    assert len(missing) >= 3 and any("cantidad" in m for m in missing)


# --- CashTransaction con importe: camino feliz ---------------------------------

def test_cash_transaction_with_amount_is_imported(db):
    xml = (
        "<FlexQueryResponse><FlexStatement>"
        '<CashTransaction type="Dividends" symbol="AAPL" currency="USD" amount="12.50" '
        'dateTime="20261020" transactionID="C1"/>'
        "</FlexStatement></FlexQueryResponse>"
    )
    result = IBKRImportService().import_flex_xml(db, xml)
    assert result["rows_skipped"] == 0, result["row_errors"]
    rows = db.scalars(select(Transaction)).all()
    assert [(t.action, float(t.price) * float(t.quantity)) for t in rows] == [("dividend", 12.5)]


# --- import_batch no depende del orden del fichero ------------------------------

def _tx(row, ticker, day):
    return ParsedTransaction(
        row_number=row, ticker=ticker, date=day, action="buy", quantity=10, price=3.5, fees=0.0, currency="EUR"
    )


def test_import_batch_does_not_depend_on_row_order(db):
    a, b = _tx(2, "AAA", "2024-01-05"), _tx(3, "BBB", "2024-01-06")
    svc = TransactionImportService()
    first = svc.commit_import(db, [a, b], source_filename="a.csv")
    assert first["imported_count"] == 2
    again = svc.commit_import(db, [_tx(2, "BBB", "2024-01-06"), _tx(3, "AAA", "2024-01-05")], source_filename="a.csv")
    assert again["duplicates_skipped"] == 2
    assert again["import_batch"] == first["import_batch"]


# --- cantidad minuscula en el commit ---------------------------------------------

def _req(action, quantity):
    return TransactionImportCommitRequest(
        transactions=[
            {"row_number": 2, "ticker": "AAA", "date": "2024-01-05", "action": action,
             "quantity": quantity, "price": 3.5, "fees": 0.0, "currency": "EUR"}
        ]
    )


@pytest.mark.parametrize("action", ["buy", "sell"])
def test_tiny_quantity_is_rejected(action):
    with pytest.raises(ValidationError, match="demasiado pequeña"):
        _req(action, 1e-8)


def test_smallest_storable_quantity_is_accepted():
    assert _req("buy", 5e-7).transactions[0].quantity == 5e-7

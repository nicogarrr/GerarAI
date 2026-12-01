"""Flex de IBKR: sin precio/cantidad/divisa no se inventa 0/USD.

Un Trade al que le faltaba ``tradePrice``, ``quantity`` o ``currency`` entraba
en el ledger como 0 / USD, y la retención/dividendo de una CashTransaction sin
``amount`` o ``currency`` hacía lo mismo. Esas filas se omiten con un aviso
visible; un precio 0 explícito sigue permitido pero marcado para revisión.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select

from app.models.entities import Base, Transaction
from app.services.ibkr_import_service import IBKRImportService, validate_flex_xml
from tests.test_ibkr_import import _tenant_session


def _xml(*rows: str) -> str:
    return (
        '<FlexQueryResponse queryName="q"><FlexStatements><FlexStatement accountId="U1">'
        + "".join(rows)
        + "</FlexStatement></FlexStatements></FlexQueryResponse>"
    )


def _trade(**overrides: str) -> str:
    attrs = {
        "symbol": "AAPL",
        "tradeID": "T1",
        "buySell": "BUY",
        "quantity": "10",
        "tradePrice": "150",
        "tradeDate": "2026-03-15",
        "currency": "USD",
    }
    attrs.update(overrides)
    attrs = {key: value for key, value in attrs.items() if value}
    return "<Trade " + " ".join(f'{key}="{value}"' for key, value in attrs.items()) + "/>"


@pytest.mark.parametrize(
    ("missing", "word"),
    [("quantity", "cantidad"), ("tradePrice", "precio"), ("currency", "divisa")],
)
def test_trade_sin_campo_economico_se_omite_con_aviso(missing, word):
    xml = _xml(_trade(**{missing: ""}))
    errors = validate_flex_xml(xml)
    assert any(word in error and "se omite" in error for error in errors), errors

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with _tenant_session(engine) as db:
        result = IBKRImportService().import_flex_xml(db, xml, trades_only=True)
        assert result["trades_imported"] == 0
        assert result["rows_skipped"] == 1
        assert any(word in error for error in result["row_errors"]), result["row_errors"]
        assert db.scalars(select(Transaction)).all() == []
    engine.dispose()


@pytest.mark.parametrize(
    ("missing", "word"),
    [("amount", "importe"), ("currency", "divisa")],
)
def test_cash_transaction_sin_importe_o_divisa_se_omite(missing, word):
    attrs = {
        "type": "Dividends",
        "trxID": "D1",
        "dateTime": "2026-03-15",
        "currency": "USD",
        "amount": "25",
    }
    attrs.pop(missing)
    row = "<CashTransaction " + " ".join(f'{key}="{value}"' for key, value in attrs.items()) + "/>"
    xml = _xml(row)
    errors = validate_flex_xml(xml)
    assert any(word in error and "se omite" in error for error in errors), errors

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with _tenant_session(engine) as db:
        result = IBKRImportService().import_flex_xml(
            db, xml, trades_only=True, include_cash_income=True
        )
        assert result["dividends_imported"] == 0
        assert result["rows_skipped"] == 1
        assert any(word in error for error in result["row_errors"]), result["row_errors"]
        assert db.scalars(select(Transaction)).all() == []
    engine.dispose()


def test_trade_con_precio_cero_explicito_se_importa_pero_queda_para_revision():
    xml = _xml(_trade(tradePrice="0"))
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with _tenant_session(engine) as db:
        result = IBKRImportService().import_flex_xml(db, xml, trades_only=True)
        assert result["trades_imported"] == 1
        assert result["rows_skipped"] == 0
        assert any("precio 0" in error and "revisión" in error for error in result["row_errors"])
        trade = db.scalars(select(Transaction)).one()
        assert trade.price == Decimal("0")
        assert trade.currency == "USD"
        assert trade.raw_payload["review"] == "precio 0"
    engine.dispose()

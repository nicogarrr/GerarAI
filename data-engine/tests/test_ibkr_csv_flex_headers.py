"""Un CSV exportado desde una Flex Query de IBKR debe importarse con su divisa.

La Flex Query de operaciones de IBKR exporta la cabecera con los nombres de
campo de IBKR: «Buy/Sell» para el sentido y «CurrencyPrimary» para la divisa.
Antes la cabecera se comparaba literal: «buy/sell» no casaba con el alias
«buysell» (400 por columnas obligatorias) y, aunque se renombrase, la divisa
no se reconocia y una compra de CGEO.L en GBP entraba como USD.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Portfolio, Position, Tenant, Transaction
from app.services.ibkr_import_service import IBKRImportService, validate_ibkr_csv

FLEX_CSV = """Symbol,Buy/Sell,Quantity,TradePrice,TradeDate,IBCommission,CurrencyPrimary,TradeID
CGEO.L,BUY,100,15.20,20240105,-3.0,GBP,1001
CGEO.L,SELL,-40,16.10,20240610,-2.5,GBP,1002
"""


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="csv-flex-test", name="csv flex")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    return db


def test_cabecera_flex_de_ibkr_es_valida():
    assert validate_ibkr_csv(FLEX_CSV) == []


def test_flex_csv_conserva_sentido_divisa_y_comision():
    db = _session()
    result = IBKRImportService().import_ibkr_csv(db, FLEX_CSV)
    assert result["rows_skipped"] == 0, result["row_errors"]
    assert result["trades_imported"] == 2

    rows = db.scalars(select(Transaction).order_by(Transaction.trade_date)).all()
    assert [(row.action, row.quantity, row.currency) for row in rows] == [
        ("buy", Decimal("100"), "GBP"),
        ("sell", Decimal("40"), "GBP"),
    ]
    assert [row.fees for row in rows] == [Decimal("3.0"), Decimal("2.5")]
    assert [row.external_id for row in rows] == ["1001", "1002"]


def test_cabecera_con_bom_de_excel_es_valida():
    assert validate_ibkr_csv("\ufeffsymbol,action,quantity,price,date\nCB,buy,2,250,2024-02-01\n") == []


@pytest.mark.parametrize("trade_id", ["", "unit-1"])
@pytest.mark.parametrize("unit,expected_gbp", [("GBp", "2.50"), ("GBX", "2.50"), ("GBP", "250")])
def test_csv_preserves_quote_unit_and_replay(unit, expected_gbp, trade_id):
    csv_text = (
        "Symbol,Buy/Sell,Quantity,TradePrice,TradeDate,CurrencyPrimary,TradeID\n"
        f"VOD.L,BUY,1,250,20260105,{unit},{trade_id}\n"
    )
    with _session() as db:
        db.add(Portfolio(base_currency="GBP", is_default=True))
        db.flush()
        service = IBKRImportService()
        assert service.import_ibkr_csv(db, csv_text)["trades_imported"] == 1
        assert service.import_ibkr_csv(db, csv_text)["duplicate_trades"] == 1
        assert db.scalars(select(Transaction)).one().currency == unit
        position = db.scalars(select(Position)).one()
        assert position.cost_basis_base == Decimal(expected_gbp)
        assert position.market_value_base == Decimal(expected_gbp)


@pytest.mark.parametrize("trade_id", ["", "unit-1"])
def test_replay_of_old_uppercase_gbp_requires_review_not_another_trade(trade_id):
    # La antigua lectura de GBp guardaba la misma operación (e identidad) que GBP.
    old = (
        "symbol,action,quantity,price,date,currency,tradeID\n"
        f"VOD.L,buy,1,250,2026-01-05,GBP,{trade_id}\n"
    )
    with _session() as db:
        service = IBKRImportService()
        assert service.import_ibkr_csv(db, old)["trades_imported"] == 1
        replay = service.import_ibkr_csv(db, old.replace("GBP", "GBp"))
        assert replay["trades_imported"] == 0
        assert any("GBp" in error and "GBP" in error for error in replay["row_errors"])
        assert db.scalars(select(Transaction)).one().currency == "GBP"


def test_csv_does_not_confuse_gbp_with_pence_on_reviewed_listing(monkeypatch):
    from dataclasses import replace

    from app.services.listing_identity import BASIC_FIT

    listing = replace(BASIC_FIT, currency="GBP", ticker="TST.L")
    monkeypatch.setattr("app.services.listing_identity.reviewed_listing", lambda isin: listing)
    with _session() as db:
        result = IBKRImportService().import_ibkr_csv(
            db, f"symbol,action,quantity,price,date,currency,isin\nTST.L,buy,1,250,2026-01-05,GBp,{listing.isin}\n"
        )
        assert result["rows_skipped"] == 1
        assert "contradice el listado" in result["row_errors"][0]
        assert db.scalar(select(Transaction)) is None

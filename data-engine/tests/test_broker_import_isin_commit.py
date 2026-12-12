"""ISIN de broker sin empresa registrada: el commit no tumba el lote.

Auditoria A21 importadores: la vista previa de DEGIRO/TR/MyInvestor/IBKR
Activity daba las filas por buenas (ticker = ISIN) y el commit, atomico,
fallaba entero si el ISIN no estaba registrado. Con ISIN + nombre del
extracto se registra el valor (ticker provisional = ISIN); sin nombre
(CSV generico) se sigue fallando, como hasta ahora.
"""

from __future__ import annotations

import csv
import io

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, Position, Tenant, Transaction
from app.services.transaction_import_service import ParsedTransaction, TransactionImportService


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)


def _session():
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        s.add(Tenant(external_id="t-isin", name="t", metadata_={}))
        s.commit()
    s = factory()
    s.info["tenant_id"] = "t-isin"
    return s


def _degiro_csv() -> bytes:
    header = ["Fecha", "Hora", "Producto", "ISIN", "Bolsa de", "Centro de ejecucion", "Numero",
              "Precio", "", "Valor local", "", "Valor", "", "Tipo de cambio",
              "Costes de transaccion", "", "Total", "", "ID Orden"]
    rows = [
        ["03-01-2025", "10:00", "APPLE INC", "US0378331005", "NDQ", "X", "10", "100.00", "USD",
         "-1000.00", "USD", "-920.00", "EUR", "0.92", "-2.00", "EUR", "-922.00", "EUR", "o1"],
        ["04-02-2025", "10:00", "APPLE INC", "US0378331005", "NDQ", "X", "-4", "110.00", "USD",
         "440.00", "USD", "404.80", "EUR", "0.92", "-2.00", "EUR", "402.80", "EUR", "o2"],
    ]
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return out.getvalue().encode()


def test_degiro_preview_carries_product_name_and_commit_registers_isin():
    svc = TransactionImportService()
    res = svc.preview_import(_degiro_csv(), "Transactions.csv")
    assert res.success and res.valid_rows_count == 4
    assert {i.name for i in res.preview_items} == {"APPLE INC"}

    s = _session()
    first = svc.commit_import(s, res.preview_items, source_filename="Transactions.csv")
    assert first["imported_count"] == 4 and first["duplicates_skipped"] == 0
    company = s.scalar(select(Company).where(Company.isin == "US0378331005"))
    assert company is not None
    assert company.ticker == "US0378331005" and company.name == "APPLE INC"
    pos = s.scalar(select(Position).where(Position.company_id == company.id))
    assert pos is not None and float(pos.quantity) == 6.0

    # Reimportar el mismo extracto no duplica (misma empresa, misma identidad).
    second = svc.commit_import(s, res.preview_items, source_filename="Transactions.csv")
    assert second["imported_count"] == 0 and second["duplicates_skipped"] == 4
    assert s.scalar(select(func.count(Transaction.id))) == 4


def test_unknown_isin_without_name_still_fails_atomically():
    svc = TransactionImportService()
    s = _session()
    leg = ParsedTransaction(
        row_number=2, ticker="US0000000000", date="2025-01-03", action="buy",
        quantity=1, price=1.0, fees=0.0, currency="USD",
    )
    with pytest.raises(ValueError, match="sin empresa registrada"):
        svc.commit_import(s, [leg], source_filename="generico.csv")
    assert s.scalar(select(func.count(Transaction.id))) == 0


def test_registered_isin_is_reused_not_shadowed_by_placeholder():
    svc = TransactionImportService()
    s = _session()
    s.add(Company(ticker="AAPL", name="Apple Inc.", exchange="NASDAQ", currency="USD",
                  isin="US0378331005", company_type="equity", valuation_model="dcf"))
    s.commit()
    leg = ParsedTransaction(
        row_number=2, ticker="US0378331005", date="2025-01-03", action="buy",
        quantity=10, price=100.0, fees=1.0, currency="USD", name="APPLE INC",
    )
    assert svc.commit_import(s, [leg])["imported_count"] == 1
    assert s.scalar(select(func.count(Company.id))) == 1
    tx = s.scalar(select(Transaction))
    assert tx.company.ticker == "AAPL"


def test_overlong_statement_name_is_truncated_not_a_preview_crash():
    leg = ParsedTransaction(
        row_number=2, ticker="US0378331005", date="2025-01-03", action="buy",
        quantity=1, price=1.0, fees=0.0, currency="USD", name="X" * 500,
    )
    assert leg.name == "X" * 200

"""Filas no clasificadas: visibles y con revisión, nunca ignoradas.

Una acción que el motor fiscal no conoce (p. ej. ``tax`` a secas o una
operación corporativa) o una compra sin empresa resuelta desaparecía del
informe sin dejar rastro: el resumen podía salir limpio omitiendo un hecho
imponible. Ahora se listan en ``summary.unclassified_rows`` y fuerzan
``manual_review``. Depósitos/retiradas conocidos no cuentan.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Portfolio, Transaction
from app.services.tax_report_service import TaxReportService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _setup(db):
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    c = Company(ticker="UNC", name="UNC", exchange="X", currency="EUR",
                sector="S", industry="I", company_type="holding",
                valuation_model="unassigned", special_sources=[],
                special_risks=[], factor_tags=[])
    db.add(c); db.commit()
    return c


def _tx(db, company_id, day, action, qty=1, price=10):
    db.add(Transaction(company_id=company_id, trade_date=day, action=action,
                       quantity=Decimal(str(qty)), price=Decimal(str(price)),
                       fees=Decimal("0"), currency="EUR"))
    db.commit()


def test_accion_desconocida_visible_y_revision(db):
    c = _setup(db)
    _tx(db, c.id, date(2026, 3, 1), "tax", price=15)
    report = TaxReportService().compute_report(db, 2026)
    rows = report["summary"]["unclassified_rows"]
    assert [(r["ticker"], r["action"]) for r in rows] == [("UNC", "tax")]
    assert report["summary"]["manual_review"] is True


def test_compra_sin_empresa_visible(db):
    _setup(db)
    _tx(db, None, date(2026, 3, 1), "buy", qty=5, price=20)
    report = TaxReportService().compute_report(db, 2026)
    rows = report["summary"]["unclassified_rows"]
    assert len(rows) == 1 and rows[0]["action"] == "buy"
    assert report["summary"]["manual_review"] is True


def test_deposito_y_retirada_no_cuentan(db):
    c = _setup(db)
    _tx(db, c.id, date(2026, 3, 1), "deposit", price=1000)
    _tx(db, None, date(2026, 3, 2), "withdrawal", price=500)
    report = TaxReportService().compute_report(db, 2026)
    assert report["summary"]["unclassified_rows"] == []

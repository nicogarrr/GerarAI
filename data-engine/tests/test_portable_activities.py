"""Hueco comparable 6: export/import portable de actividades v1."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, Portfolio, Tenant, Transaction
from app.services.portable_activities import export_document, preview_document


def _db_with_book():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="portable-test", name="Portable test")
    db.add(tenant)
    db.flush()
    portfolio = Portfolio(tenant_id=tenant.id, name="Main", base_currency="EUR", is_default=True)
    company = Company(ticker="AAA", name="AAA", exchange="X", currency="EUR", sector="S", industry="I", company_type="imported_holding", valuation_model="unassigned")
    db.add_all([portfolio, company])
    db.flush()
    db.add(
        Transaction(
            tenant_id=tenant.id,
            portfolio_id=portfolio.id,
            company_id=company.id,
            trade_date=date(2025, 1, 10),
            action="buy",
            quantity=Decimal("10"),
            price=Decimal("100.5"),
            fees=Decimal("1.25"),
            currency="EUR",
            external_id="broker:1",
            raw_payload={"notes": "primera"},
        )
    )
    db.commit()
    return db


def test_export_roundtrip_preview_marks_duplicate():
    db = _db_with_book()
    document = export_document(db)
    assert document["schema"] == "gerarai.activities"
    assert document["schema_version"] == 1
    assert document["activities"][0]["quantity"] == "10.000000"
    assert document["activities"][0]["notes"] == "primera"

    preview = preview_document(db, document)
    assert preview["valid_rows_count"] == 1
    assert preview["duplicates_count"] == 1
    assert preview["new_rows_count"] == 0
    assert preview["preview_items"][0]["external_ref"] == "broker:1"


def test_preview_new_and_identical_occurrences():
    db = _db_with_book()
    activity = {
        "external_id": None, "date": "2025-02-01", "action": "buy", "ticker": "BBB",
        "quantity": "5", "price": "20", "fees": "0", "currency": "EUR", "notes": None,
    }
    document = {
        "schema": "gerarai.activities", "schema_version": 1,
        "activities": [activity, dict(activity), {**activity, "action": "hack"}],
    }
    preview = preview_document(db, document)
    # Dos compras idénticas nuevas son dos (ocurrencias), no duplicado.
    assert preview["new_rows_count"] == 2
    assert preview["duplicates_count"] == 0
    assert preview["invalid_rows_count"] == 1
    assert preview["success"] is False


def test_preview_rejects_wrong_schema_or_version():
    db = _db_with_book()
    with pytest.raises(ValueError, match="Esquema"):
        preview_document(db, {"schema": "otro", "schema_version": 1, "activities": [{}]})
    with pytest.raises(ValueError, match="Versión"):
        preview_document(
            db, {"schema": "gerarai.activities", "schema_version": 99, "activities": [{}]}
        )

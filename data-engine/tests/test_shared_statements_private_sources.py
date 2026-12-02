"""Defensa en profundidad: estados sin procedencia y tipos de documento de prueba/semilla son privados."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Document, Tenant
from app.models.entities import Base, FinancialStatement
from app.services.shared_public_fundamentals import (
    PRIVATE_DOCUMENT_SOURCE_TYPES,
    PRIVATE_FACT_SOURCE_TYPES,
    shared_public_statements,
)

DONOR, EMPTY = 1, 2


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    for tid in (DONOR, EMPTY):
        db.add(Tenant(id=tid, external_id=f"t{tid}", name=f"T{tid}"))
    db.add(Company(
        id=1, ticker="SHR", name="Shr Inc", exchange="NASDAQ", currency="USD", sector="Tech",
        industry="Software", company_type="mature", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    ))
    db.commit()
    yield db
    db.close()
    engine.dispose()


def _stmt(db, source_id, revenue, period="2025-12-31:FY"):
    db.add(FinancialStatement(
        tenant_id=DONOR, company_id=1, statement_type="income", period=period, fiscal_year=2025,
        source_id=source_id, facts={"revenue": revenue},
    ))
    db.commit()


def _shared(db):
    db.info["tenant_id"] = EMPTY
    return [s.facts["revenue"] for s in shared_public_statements(db, 1)]


def test_statement_without_source_document_is_private(world):
    _stmt(world, None, "111")
    assert _shared(world) == []


def test_null_source_statement_does_not_leak_next_to_a_public_one(world):
    doc = Document(tenant_id=DONOR, company_id=1, title="10-K", source_type="SEC")
    world.add(doc)
    world.commit()
    _stmt(world, None, "111", period="2024-12-31:FY")
    _stmt(world, doc.id, "222")
    assert _shared(world) == ["222"]


def test_statement_with_public_document_is_still_shared(world):
    doc = Document(tenant_id=DONOR, company_id=1, title="10-K", source_type="SEC")
    world.add(doc)
    world.commit()
    _stmt(world, doc.id, "222")
    assert _shared(world) == ["222"]


@pytest.mark.parametrize("source_type", ["seed", "test", "dummy", "placeholder", "inferred", "SEED", "Dummy"])
def test_statement_backed_by_seed_like_document_is_private(world, source_type):
    doc = Document(tenant_id=DONOR, company_id=1, title="x", source_type=source_type)
    world.add(doc)
    world.commit()
    _stmt(world, doc.id, "333")
    assert _shared(world) == []


def test_document_private_types_cover_every_private_fact_type():
    assert {t.lower() for t in PRIVATE_FACT_SOURCE_TYPES} <= {t.lower() for t in PRIVATE_DOCUMENT_SOURCE_TYPES} | {
        "manual_transcript"
    }

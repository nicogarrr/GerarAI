"""Lecturas compartidas de #6244: cierra dos mutantes vivos (solo tests).

1. ``resolve_evidence(allow_shared_public=True)`` resuelve chunks de documento
   de OTRO tenant; sin la opción, el filtro de tenant los oculta.
2. ``_first_maturity_date(include_all_published=True)`` mira las tesis
   publicadas de todos los tenants; sin la opción, el lector no ve ninguna.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    Company,
    Document,
    DocumentChunk,
    Tenant,
    ThesisRealizedReturn,
    ThesisVersion,
)
from app.models.entities import Base
from app.services import bottleneck_discovery_service as bds
from app.services.thesis_track_record_service import (
    company_track_record,
    first_maturity,
    tenant_track_record,
)

PUBLISHED_AT = datetime(2026, 3, 10, 12, tzinfo=UTC)
DRAFT_AT = datetime(2026, 1, 5, 12, tzinfo=UTC)  # anterior: no debe ganar


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        session.add_all([Tenant(id=1, external_id="t1"), Tenant(id=2, external_id="t2")])
        session.add(
            Company(id=1, ticker="PUBC", name="Pub", exchange="NASDAQ", currency="USD",
                    company_type="mature", valuation_model="dcf")
        )
        session.flush()
        session.info["tenant_id"] = 1  # escribe como dueño
        yield session
    engine.dispose()


def _published_track_record(db: Session) -> None:
    for version, status, created in ((1, "draft", DRAFT_AT), (2, "published", PUBLISHED_AT)):
        db.add(ThesisVersion(
            tenant_id=1, company_id=1, version=version, status=status, rating="buy",
            executive_summary="x", thesis_markdown="# x", expected_value=Decimal("250.00"),
            created_at=created, updated_at=created,
        ))
    db.flush()
    db.add(ThesisRealizedReturn(
        tenant_id=1, thesis_version_id=2, company_id=1, ticker="PUBC", thesis_version=2,
        thesis_published_at=PUBLISHED_AT, thesis_status="published", judgement_status="complete",
        judgement_horizon="6M",
        horizons=[{"horizon": "6M", "status": "matured", "direction_hit": True, "abs_error": 0.1,
                   "signed_error": 0.1, "touched": True, "upside_at_entry": 0.2,
                   "realized_return": 0.18}],
        outcome="hit", computed_at=PUBLISHED_AT, revisions=[], metadata_={},
    ))
    db.commit()


def test_shared_first_maturity_uses_other_tenants_published_thesis(db: Session):
    _published_track_record(db)
    db.info["tenant_id"] = 2
    expected = first_maturity(PUBLISHED_AT.date()).isoformat()

    company = db.get(Company, 1)
    by_company = company_track_record(db, company)
    assert by_company["scope"] == "shared" and by_company["status"] == "ready"
    assert by_company["first_maturity_date"] == expected

    by_tenant = tenant_track_record(db)
    assert by_tenant["scope"] == "shared" and by_tenant["status"] == "ready"
    assert by_tenant["first_maturity_date"] == expected


def test_shared_first_maturity_ignores_unpublished_versions(db: Session):
    _published_track_record(db)
    db.info["tenant_id"] = 2
    draft_first = first_maturity(DRAFT_AT.date()).isoformat()
    assert company_track_record(db, db.get(Company, 1))["first_maturity_date"] != draft_first
    assert tenant_track_record(db)["first_maturity_date"] != draft_first


def _document_chunk(db: Session) -> str:
    doc = Document(tenant_id=1, title="Filing", source_type="filing",
                   source_url="https://chips.example/filing", published_at=PUBLISHED_AT)
    db.add(doc)
    db.flush()
    chunk = DocumentChunk(tenant_id=1, document_id=doc.id, chunk_index=0, text="Chip shortages persist")
    db.add(chunk)
    db.commit()
    return f"document_chunk:{chunk.id}"


def test_shared_public_resolves_other_tenants_document_chunk(db: Session):
    key = _document_chunk(db)
    db.info["tenant_id"] = 2
    found = bds.resolve_evidence(db, [key], allow_shared_public=True)
    assert set(found) == {key}
    assert found[key].title == "Filing" and found[key].url == "https://chips.example/filing"
    assert found[key].text == "Chip shortages persist"


def test_without_shared_flag_other_tenants_document_chunk_stays_hidden(db: Session):
    key = _document_chunk(db)
    db.info["tenant_id"] = 2
    assert bds.resolve_evidence(db, [key]) == {}
    assert bds.resolve_evidence(db, [key], allow_shared_public=False) == {}
    db.info["tenant_id"] = 1
    assert set(bds.resolve_evidence(db, [key])) == {key}

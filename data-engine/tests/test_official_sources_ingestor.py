"""Ingestor del manifiesto oficial: la politica se aplica en runtime."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_rag.official_sources import (
    OfficialSourcePolicyError,
    entry_from_manifest,
    ingest_official_sources,
    load_manifest,
    tenant_for,
)

MANIFEST = Path(__file__).resolve().parents[1] / "evals" / "rag" / "official_sources_v1.json"
OWNER = 7


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    yield session
    session.close()


def _raw(sid: str) -> dict:
    return copy.deepcopy(next(s for s in load_manifest(MANIFEST) if s["id"] == sid))


def test_every_ingest_entry_in_manifest_is_accepted():
    for raw in load_manifest(MANIFEST):
        if raw["policy"] == "ingest":
            assert entry_from_manifest(raw).meta.source_uri == raw["source_uri"]


def test_link_only_is_rejected_at_runtime():
    with pytest.raises(OfficialSourcePolicyError):
        entry_from_manifest(_raw("finra-4210"))


@pytest.mark.parametrize("rights", ["unknown", "owner_licensed", "", None])
def test_rights_outside_allowed_are_rejected(rights):
    raw = _raw("sec-etfs")
    raw["rights"] = rights
    with pytest.raises(OfficialSourcePolicyError):
        entry_from_manifest(raw)


@pytest.mark.parametrize("field", ["license_basis_url", "retrieved_on", "source_uri", "inbox_filename"])
def test_url_date_license_are_required(field):
    raw = _raw("sec-etfs")
    raw[field] = "  "
    with pytest.raises(OfficialSourcePolicyError):
        entry_from_manifest(raw)


def test_cnmv_never_goes_to_shared_corpus():
    cnmv = entry_from_manifest(_raw("cnmv-guia-etf"))
    assert tenant_for(cnmv, OWNER) == OWNER
    with pytest.raises(OfficialSourcePolicyError):
        tenant_for(cnmv, None)


def test_public_rights_go_to_shared_corpus_even_with_owner():
    assert tenant_for(entry_from_manifest(_raw("sec-etfs")), OWNER) is None
    assert tenant_for(entry_from_manifest(_raw("aeat-modelo-720")), OWNER) is None


def test_ingest_registers_present_files_reports_missing_and_skips_link_only(db, tmp_path):
    raws = [_raw("sec-etfs"), _raw("cnmv-guia-etf"), _raw("sec-short-sales"), _raw("finra-4210")]
    for raw in raws[:2]:
        f = tmp_path / raw["inbox_filename"]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"contenido {raw['id']}")
    # Un link_only con fichero presente igualmente no se registra.
    sneaky = tmp_path / "official" / "finra.html"
    sneaky.parent.mkdir(parents=True, exist_ok=True)
    sneaky.write_text("x")
    raws[3]["inbox_filename"] = "official/finra.html"

    report = ingest_official_sources(db, raw_sources=raws, inbox=tmp_path, owner_tenant_id=OWNER)
    assert report.registered == ["sec-etfs", "cnmv-guia-etf"]
    assert report.missing == ["sec-short-sales"]
    assert report.skipped_not_ingest == ["finra-4210"]

    rows = {r.title: r for r in db.scalars(select(KnowledgeRagSource))}
    assert len(rows) == 2
    by_rights = {r.rights: r for r in rows.values()}
    assert by_rights["public_domain"].tenant_id is None
    assert by_rights["private_use"].tenant_id == OWNER
    assert all(r.source_uri.startswith("https://") for r in rows.values())

    again = ingest_official_sources(db, raw_sources=raws, inbox=tmp_path, owner_tenant_id=OWNER)
    assert again.duplicates == ["sec-etfs", "cnmv-guia-etf"] and again.registered == []


def test_private_entry_without_owner_aborts_before_registering(db, tmp_path):
    raw = _raw("cnmv-guia-fondos")
    f = tmp_path / raw["inbox_filename"]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("x")
    with pytest.raises(OfficialSourcePolicyError):
        ingest_official_sources(db, raw_sources=[raw], inbox=tmp_path, owner_tenant_id=None)
    assert db.scalars(select(KnowledgeRagSource)).first() is None


def test_link_only_policy_is_rejected_even_with_ingestable_rights():
    raw = _raw("sec-etfs")
    raw["policy"] = "link_only"
    with pytest.raises(OfficialSourcePolicyError):
        entry_from_manifest(raw)


def test_mixed_batch_is_atomic_when_private_entry_has_no_owner(db, tmp_path):
    raws = [_raw("sec-etfs"), _raw("cnmv-guia-etf")]
    for raw in raws:
        f = tmp_path / raw["inbox_filename"]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(raw["id"])
    with pytest.raises(OfficialSourcePolicyError):
        ingest_official_sources(db, raw_sources=raws, inbox=tmp_path, owner_tenant_id=None)
    assert db.scalars(select(KnowledgeRagSource)).first() is None

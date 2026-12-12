"""Transiciones de estado de la tesis por apply_approval_decision (propiedad).

Invariante de veracidad: una version nacida insufficient_data o
draft_failed_audit NUNCA llega a published, con cualquier secuencia de
approve/reject. Y published solo se alcanza con approve desde un estado aprobable.
"""

from unittest import mock

import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisSection, ThesisVersion
from app.services import thesis_approval_service as approval

STATES = ["draft", "final", "insufficient_data", "draft_failed_audit", "changes_requested", "published"]
BLOCKED = {"insufficient_data", "draft_failed_audit"}


@pytest.fixture(autouse=True)
def _no_knowledge_sync():
    with mock.patch("app.services.thesis_knowledge_sync.sync_thesis_knowledge", return_value={}):
        yield


def _thesis(status):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = "tenant-test"
    company = Company(
        ticker="POOL", name="POOL", exchange="NASDAQ", currency="USD", sector="s", industry="i",
        company_type="holding", valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=1, status=status, thesis_markdown="# T",
        executive_summary="r", rating="watch",
    )
    db.add(thesis)
    db.commit()
    return db, thesis


def _apply(db, thesis, decision):
    try:
        approval.apply_approval_decision(db, thesis.id, decision)
    except ValueError:
        db.rollback()
    db.refresh(thesis)


@pytest.mark.parametrize("start", sorted(BLOCKED))
def test_reject_then_approve_cannot_launder_a_blocked_thesis(start):
    db, thesis = _thesis(start)
    _apply(db, thesis, "reject")
    assert thesis.status == start
    _apply(db, thesis, "approve")
    assert thesis.status == start


@settings(max_examples=40, deadline=None, phases=[Phase.explicit, Phase.reuse, Phase.generate],
          suppress_health_check=[HealthCheck.too_slow])
@given(start=st.sampled_from(sorted(BLOCKED)), seq=st.lists(st.sampled_from(["approve", "reject"]), min_size=1, max_size=6))
def test_blocked_thesis_never_reaches_published(start, seq):
    db, thesis = _thesis(start)
    for decision in seq:
        _apply(db, thesis, decision)
        assert thesis.status == start


@settings(max_examples=40, deadline=None, phases=[Phase.explicit, Phase.reuse, Phase.generate],
          suppress_health_check=[HealthCheck.too_slow])
@given(start=st.sampled_from(["draft", "final", "changes_requested", "published"]),
       seq=st.lists(st.sampled_from(["approve", "reject"]), min_size=1, max_size=6))
def test_approvable_thesis_follows_the_last_decision(start, seq):
    db, thesis = _thesis(start)
    for decision in seq:
        _apply(db, thesis, decision)
    assert thesis.status == ("published" if seq[-1] == "approve" else "changes_requested")


@pytest.mark.parametrize("start", sorted(BLOCKED))
def test_reject_on_blocked_thesis_leaves_a_coherent_approval_trail(start):
    db, thesis = _thesis(start)
    approval.apply_approval_decision(db, thesis.id, "reject", via="api")
    sections = db.query(ThesisSection).filter_by(thesis_version_id=thesis.id, section_key="approval").all()
    assert len(sections) == 1
    section = sections[0]
    assert section.status == "changes_requested"
    assert section.metadata_["state"] == "changes_requested"
    assert section.metadata_["via"] == "api"
    assert section.metadata_["decided_at"]
    assert "Aprobación vía api: changes_requested." in section.body
    db.refresh(thesis)
    assert thesis.status == start  # el rechazo queda anotado, el estado no cambia
    # Un approve posterior se rechaza y no escribe una seccion "approved".
    with pytest.raises(ValueError):
        approval.apply_approval_decision(db, thesis.id, "approve", via="api")
    db.rollback()
    db.refresh(section)
    assert section.status == "changes_requested"


def test_empty_thesis_cannot_be_published():
    # Publicada vacia (NTGY): estado aprobable pero sin resumen ni texto.
    db, thesis = _thesis("final")
    thesis.executive_summary = "  "
    thesis.thesis_markdown = ""
    thesis.narrative_sections = None
    db.commit()
    with pytest.raises(ValueError, match="vacia"):
        approval.apply_approval_decision(db, thesis.id, "approve")
    db.rollback()
    db.refresh(thesis)
    assert thesis.status == "final"

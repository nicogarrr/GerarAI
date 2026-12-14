"""Rastro de auditoria de approve/reject (AuditLog inmutable).

Cada decision aplicada deja UN evento, en orden, con version, estado antes/despues
(encadenados), via y el actor que paso la ruta (principal autenticado, nunca el
body). Una decision rechazada por el gate no deja evento. El evento no lleva
contenido de la tesis.
"""

from unittest import mock

import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.routes.thesis import ThesisApproveRequest, approve_thesis
from app.models.entities import AuditLog, Base, Company, ThesisVersion
from app.services import thesis_approval_service as approval


@pytest.fixture(autouse=True)
def _no_knowledge_sync():
    with mock.patch("app.services.thesis_knowledge_sync.sync_thesis_knowledge", return_value={}):
        yield


def _thesis(status, user_id=None):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = "tenant-test"
    if user_id:
        db.info["user_id"] = user_id
    company = Company(
        ticker="POOL", name="POOL", exchange="NASDAQ", currency="USD", sector="s", industry="i",
        company_type="holding", valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=3, status=status, thesis_markdown="# TEXTO PRIVADO DE LA TESIS",
        executive_summary="r", rating="watch",
    )
    db.add(ThesisVersion(company_id=company.id, version=2, status="final", thesis_markdown="x", executive_summary="r", rating="watch"))
    db.add(thesis)
    db.commit()
    return db, thesis


def _events(db):
    return db.scalars(select(AuditLog).order_by(AuditLog.id)).all()


@settings(max_examples=40, deadline=None, phases=[Phase.explicit, Phase.reuse, Phase.generate],
          suppress_health_check=[HealthCheck.too_slow])
@given(start=st.sampled_from(["draft", "final", "changes_requested", "published", "insufficient_data", "draft_failed_audit"]),
       seq=st.lists(st.sampled_from(["approve", "reject"]), min_size=1, max_size=6))
def test_every_applied_decision_leaves_one_ordered_chained_event(start, seq):
    db, thesis = _thesis(start)
    applied = []
    for decision in seq:
        try:
            approval.apply_approval_decision(db, thesis.id, decision, via="api", actor="u-1")
        except ValueError:
            db.rollback()
            continue
        applied.append(decision)
    events = _events(db)
    assert [e.action for e in events] == [f"thesis.{d}" for d in applied]
    status = start
    for event in events:
        assert event.resource_type == "thesis_version"
        assert event.resource_id == str(thesis.id)
        assert event.user_id == "u-1"
        assert event.before_state == {"status": status, "version": 3}
        assert set(event.after_state) == {"status", "version", "via"}  # sin contenido de la tesis
        assert event.after_state["via"] == "api"
        status = event.after_state["status"]
    db.refresh(thesis)
    assert status == thesis.status  # la cadena termina en el estado real


@pytest.mark.parametrize("start", ["insufficient_data", "draft_failed_audit"])
def test_blocked_approve_leaves_no_event(start):
    db, thesis = _thesis(start)
    with pytest.raises(ValueError):
        approval.apply_approval_decision(db, thesis.id, "approve", via="api", actor="u-1")
    db.rollback()
    assert _events(db) == []


def test_route_records_the_authenticated_user_not_the_body_actor():
    db, thesis = _thesis("final", user_id="user-autenticado")
    result = approve_thesis("POOL", ThesisApproveRequest(decision="approved", actor="mallory", thesis_version_id=thesis.id), db)
    assert result["status"] == "published"
    (event,) = _events(db)
    assert event.action == "thesis.approve"
    assert event.user_id == "user-autenticado"
    assert event.after_state["via"] == "api"
    assert "mallory" not in str(event.before_state) + str(event.after_state)


def test_automatic_publish_leaves_an_event_with_its_via_and_no_user():
    db, thesis = _thesis("final")
    approval.apply_approval_decision(db, thesis.id, "approve", via=approval.AUTO_PUBLISH_VIA)
    (event,) = _events(db)
    assert event.user_id is None
    assert event.after_state["via"] == "universe-sweep"


def test_explicit_actor_wins_over_session_principal():
    db, thesis = _thesis("final", user_id="sesion")
    approval.apply_approval_decision(db, thesis.id, "approve", via="api", actor="explicito")
    (event,) = _events(db)
    assert event.user_id == "explicito"


def test_without_explicit_actor_falls_back_to_session_principal():
    db, thesis = _thesis("final", user_id="sesion")
    approval.apply_approval_decision(db, thesis.id, "approve", via="api")
    (event,) = _events(db)
    assert event.user_id == "sesion"

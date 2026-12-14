"""ReviewAlertService contract tests.

Reviews dedupe by open status + owning object; alerts dedupe by
fingerprint and reopen honestly from resolved; severity mapping and
state transitions are deterministic.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Claim,
    Company,
    ResearchAlert,
    ResearchReview,
    ThesisChange,
)
from app.services.review_alert_service import ReviewAlertService, _severity


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_severity_mapping():
    assert _severity(9, negative=True) == "critical"
    assert _severity(9, negative=False) == "high"  # critical requires negative
    assert _severity(8) == "high"
    assert _severity(5) == "medium"
    assert _severity(4) == "low"


def test_create_review_dedupes_open_review_and_alert(db):
    company = _company(db)
    service = ReviewAlertService()
    first = service.create_review(
        db, review_type="thesis_update", title="Review required: thesis update",
        summary="s", company_id=company.id, materiality_score=8,
    )
    assert first.priority == "high"
    alerts = db.scalars(select(ResearchAlert)).all()
    assert len(alerts) == 1
    assert alerts[0].review_id == first.id
    assert alerts[0].severity == "high"
    assert alerts[0].status == "open"
    assert alerts[0].channels == ["in_app"]

    second = service.create_review(
        db, review_type="thesis_update", title="Review required: thesis update",
        summary="s", company_id=company.id, materiality_score=8,
    )
    assert second.id == first.id
    assert db.scalar(select(func.count()).select_from(ResearchReview)) == 1
    assert db.scalar(select(func.count()).select_from(ResearchAlert)) == 1


def test_create_from_change_skips_when_review_not_required(db):
    company = _company(db)
    change = ThesisChange(
        company_id=company.id, change_type="update", summary="minor",
        requires_review=False,
    )
    db.add(change)
    db.commit()
    assert ReviewAlertService().create_from_change(db, change) is None
    assert db.scalar(select(func.count()).select_from(ResearchReview)) == 0


def test_create_from_claim_marks_contradicted_negative(db):
    company = _company(db)
    claim = Claim(company_id=company.id, statement="c", materiality_score=9)
    db.add(claim)
    db.commit()
    review = ReviewAlertService().create_from_claim(db, claim, "contradicted", "evidence contra")
    assert review.review_type == "claim_contradicted"
    assert review.priority == "critical"  # 9 + negative
    assert review.claim_id == claim.id


def test_emit_alert_dedupes_by_fingerprint_and_reopens_resolved(db):
    service = ReviewAlertService()
    alert = service.emit_alert(
        db, company_id=None, alert_type="system", severity="medium",
        title="t", message="first", fingerprint_parts=["a", "b"],
    )
    again = service.emit_alert(
        db, company_id=None, alert_type="system", severity="high",
        title="t", message="second", fingerprint_parts=["a", "b"],
    )
    assert again.id == alert.id
    assert again.message == "second"  # updated in place, no duplicate
    assert again.severity == "high"
    assert db.scalar(select(func.count()).select_from(ResearchAlert)) == 1

    service.transition_alert(alert, action="resolve", actor="tester")
    assert alert.status == "resolved"
    assert alert.resolved_at is not None

    revived = service.emit_alert(
        db, company_id=None, alert_type="system", severity="medium",
        title="t", message="third", fingerprint_parts=["a", "b"],
    )
    assert revived.status == "open"
    assert revived.resolved_at is None


def test_emit_alert_tracks_real_last_trigger_time(db):
    # F146: la fila se reutiliza por fingerprint; la hora exhibida debe ser
    # la del ultimo disparo (last_triggered_at), no la de creacion.
    service = ReviewAlertService()
    alert = service.emit_alert(
        db, company_id=None, alert_type="system", severity="medium",
        title="t", message="first", fingerprint_parts=["x", "y"],
    )
    assert alert.last_triggered_at is not None
    created_at = alert.created_at
    first_trigger = alert.last_triggered_at

    again = service.emit_alert(
        db, company_id=None, alert_type="system", severity="medium",
        title="t", message="second", fingerprint_parts=["x", "y"],
    )
    assert again.id == alert.id
    assert again.created_at == created_at  # la creacion no se mueve
    assert again.last_triggered_at >= first_trigger  # el disparo exhibido si


def test_transition_alert_actions(db):
    service = ReviewAlertService()
    alert = ResearchAlert(
        company_id=None, severity="low", status="open", alert_type="t",
        title="t", message="m", fingerprint="fp1", channels=["in_app"],
    )
    db.add(alert)
    db.commit()

    service.transition_alert(alert, action="acknowledge", actor="analyst")
    assert alert.status == "acknowledged"
    assert alert.acknowledged_by == "analyst"
    assert alert.acknowledged_at is not None

    with pytest.raises(ValueError):
        service.transition_alert(alert, action="snooze", actor="analyst",
                                 snoozed_until=datetime.now(UTC) - timedelta(minutes=1))
    future = datetime.now(UTC) + timedelta(hours=2)
    service.transition_alert(alert, action="snooze", actor="analyst", snoozed_until=future)
    assert alert.status == "snoozed"
    assert alert.snoozed_until == future

    service.transition_alert(alert, action="reopen", actor="analyst")
    assert alert.status == "open"
    assert alert.snoozed_until is None

    with pytest.raises(ValueError):
        service.transition_alert(alert, action="explode", actor="analyst")


def test_transition_review_sets_status_and_notes(db):
    review = ResearchReview(
        company_id=None, review_type="t", status="open", priority="low",
        title="t", summary="s",
    )
    db.add(review)
    db.commit()
    ReviewAlertService().transition_review(review, status="resolved", resolution_notes="done")
    assert review.status == "resolved"
    assert review.resolution_notes == "done"


def test_closed_thesis_change_review_does_not_reappear_with_guard(db, monkeypatch):
    """Cableado total equipo 2: con el flag, cerrar el aviso de un cambio de
    tesis es terminal para esa evidencia; re-emitir el mismo ThesisChange no
    crea otra revisión ni reabre la alerta resuelta."""
    from app.core.config import get_settings

    monkeypatch.setenv("THESIS_CHANGE_CLOSED_ALERT_GUARD_ENABLED", "true")
    get_settings.cache_clear()
    try:
        company = _company(db)
        change = ThesisChange(
            company_id=company.id, change_type="update", summary="material",
            requires_review=True, materiality_score=8,
        )
        db.add(change)
        db.commit()
        service = ReviewAlertService()
        first = service.create_from_change(db, change)
        assert first is not None
        alert = db.scalar(select(ResearchAlert))
        assert alert is not None and alert.status == "open"
        service.transition_review(first, status="resolved", resolution_notes="visto")
        service.transition_alert(alert, action="resolve", actor="user")
        db.commit()

        again = service.create_from_change(db, change)
        assert again is not None and again.id == first.id
        assert db.scalar(select(func.count()).select_from(ResearchReview)) == 1
        assert db.scalar(select(func.count()).select_from(ResearchAlert)) == 1
        assert db.scalar(select(ResearchAlert)).status == "resolved"
    finally:
        get_settings.cache_clear()


def test_closed_review_same_thesis_change_does_not_realert(db):
    """Guard encendido por defecto: re-emitir el mismo ThesisChange tras
    cerrar su revisión no crea otra revisión ni reabre la alerta; una
    evidencia nueva (otro cambio) sí avisa."""
    company = _company(db)
    change = ThesisChange(
        company_id=company.id, change_type="news_material_update",
        summary="hecho material", requires_review=True,
        materiality_score=9, impact_direction="negative",
    )
    db.add(change)
    db.commit()
    service = ReviewAlertService()
    first = service.create_from_change(db, change)
    assert first is not None
    alert = db.scalar(select(ResearchAlert))
    assert alert.status == "open"
    service.transition_review(first, status="resolved", resolution_notes="visto")
    service.transition_alert(alert, action="resolve", actor="tester")
    db.commit()

    again = service.create_from_change(db, change)
    assert again is not None and again.id == first.id
    assert db.scalar(select(func.count()).select_from(ResearchReview)) == 1
    assert db.scalar(select(func.count()).select_from(ResearchAlert)) == 1
    assert db.scalar(select(ResearchAlert)).status == "resolved"

    new_change = ThesisChange(
        company_id=company.id, change_type="news_material_update",
        summary="hecho nuevo", requires_review=True,
        materiality_score=9, impact_direction="negative",
    )
    db.add(new_change)
    db.commit()
    fresh = service.create_from_change(db, new_change)
    assert fresh is not None and fresh.id != first.id
    assert db.scalar(select(func.count()).select_from(ResearchAlert)) == 2

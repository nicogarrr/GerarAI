"""Ramas de error de routes/alerts.py: 404 por id/ticker y 400 de transicion."""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import alerts as route
from app.models.entities import Base, ResearchAlert
from app.schemas.api import ResearchAlertAction, ResearchAlertChannels


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session
    engine.dispose()


def _alert(db) -> ResearchAlert:
    alert = ResearchAlert(company_id=None, alert_type="price_above", severity="high", title="t",
                          message="m", fingerprint="fp", channels=["in_app"], status="open")
    db.add(alert)
    db.commit()
    return alert


def test_rules_unknown_ticker_is_404(db):
    with pytest.raises(HTTPException) as exc:
        route.list_alert_rules(ticker="NOEXISTE", active=None, limit=10, offset=0, db=db)
    assert exc.value.status_code == 404 and exc.value.detail == "Company not found"


def test_evaluate_rules_without_rules_reports_zero(db):
    assert route.evaluate_alert_rules(db=db) == {"status": "ok", "evaluated": 0, "results": []}


def test_unknown_alert_id_is_404_in_action_dispatch_and_channels(db):
    with pytest.raises(HTTPException) as a:
        route.action_alert(999, ResearchAlertAction(action="resolve"), db=db)
    with pytest.raises(HTTPException) as b:
        route.dispatch_alert(999, db=db)
    with pytest.raises(HTTPException) as c:
        route.update_alert_channels(999, ResearchAlertChannels(channels=["in_app"]), db=db)
    assert [a.value.status_code, b.value.status_code, c.value.status_code] == [404, 404, 404]
    assert {a.value.detail, b.value.detail, c.value.detail} == {"Alert not found"}


def test_snooze_without_future_date_is_400_and_leaves_status(db):
    alert = _alert(db)
    with pytest.raises(HTTPException) as exc:
        route.action_alert(alert.id, ResearchAlertAction(action="snooze"), db=db)
    assert exc.value.status_code == 400 and "future" in exc.value.detail
    db.refresh(alert)
    assert alert.status == "open"


def test_channels_are_deduplicated_keeping_order(db):
    alert = _alert(db)
    out = route.update_alert_channels(
        alert.id, ResearchAlertChannels(channels=["email", "in_app", "email"]), db=db)
    assert out.channels == ["email", "in_app"]

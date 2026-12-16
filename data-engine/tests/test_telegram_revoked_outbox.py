"""Una baja no puede dejar un reintento eterno ni reescribir una entrega."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import alerts
from app.models import AlertDelivery, ResearchAlert, Tenant
from app.models.entities import Base, TelegramChatBinding
from app.services import notification_service, telegram_link
from app.services.notification_service import STALE_CLAIM_SECONDS, NotificationService

ROOT = "/api/alerts"
ROUTE = f"{ROOT}/telegram-subscriptions/price_alert"
CHAT = "12345"


@pytest.fixture
def scenario(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    calls = []

    def defer(self, settings, payload):
        calls.append(payload["alert_id"])
        return self._result("throttled", error="429", retry_after=600)

    monkeypatch.setattr(notification_service, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(NotificationService, "_dispatch_telegram", defer)
    with Session(engine) as db:
        db.info.update(tenant_id=1, user_id="owner")
        db.add(Tenant(id=1, external_id="owner"))
        db.add(TelegramChatBinding(tenant_id=1, user_id="owner", chat_id=CHAT))
        db.commit()
        api = FastAPI()
        api.include_router(alerts.router, prefix=ROOT)
        api.dependency_overrides[alerts.get_db] = lambda: db
        with TestClient(api) as client:
            assert client.put(ROUTE, json={"enabled": True, "chat_id": CHAT}).status_code == 200
            alert = ResearchAlert(
                tenant_id=1, alert_type="price_above", title="Cruce de precio de ejemplo",
                message="Aviso", fingerprint="probe", channels=["in_app"], severity="high",
            )
            db.add(alert)
            db.commit()
            result = client.post(f"{ROOT}/{alert.id}/dispatch")
            assert result.json()["deliveries"]["telegram"]["status"] == "throttled"
            assert calls == [alert.id]
            row = db.scalars(select(AlertDelivery).where(AlertDelivery.channel == "telegram")).one()
            yield db, client, row, calls
    engine.dispose()


def _expire(db, row):
    row.updated_at = datetime.now(UTC) - timedelta(seconds=STALE_CLAIM_SECONDS + 1)
    db.commit()


@pytest.mark.parametrize("reason", ["disabled", "unlinked", "rejoined", "channel_removed"])
def test_worker_retires_revoked_delivery_and_inbox_agrees(scenario, reason):
    db, client, row, calls = scenario
    if reason == "unlinked":
        telegram_link.unlink(db)
    else:
        assert client.put(ROUTE, json={"enabled": False, "chat_id": CHAT}).status_code == 200
        if reason == "rejoined":
            assert client.put(ROUTE, json={"enabled": True, "chat_id": CHAT}).status_code == 200
        elif reason == "channel_removed":
            result = client.patch(f"{ROOT}/{row.alert_id}/channels", json={"channels": ["in_app"]})
            assert result.status_code == 200
    _expire(db, row)
    service = NotificationService()
    first = service.reconcile_stale_deliveries(db, tenant_id=1, limit=1)
    assert first == {"candidates": 1, "redispatched": 1, "errors": []}
    deliveries = client.get(ROOT).json()[0]["metadata"]["deliveries"]
    assert deliveries["telegram"]["status"] == "skipped"
    assert deliveries["in_app"]["status"] == "delivered"
    assert row.attempts == 1
    assert service.reconcile_stale_deliveries(db, tenant_id=1, limit=1)["candidates"] == 0
    assert calls == [row.alert_id]


@pytest.mark.parametrize("state", ["pending", "sending", "unknown", "throttled"])
def test_expired_retry_no_longer_occupies_the_batch(scenario, state):
    db, client, row, calls = scenario
    assert client.put(ROUTE, json={"enabled": False, "chat_id": CHAT}).status_code == 200
    row.status = state
    _expire(db, row)
    assert client.post(f"{ROOT}/{row.alert_id}/dispatch").json()["deliveries"]["telegram"]["status"] == "skipped"
    db.refresh(row)
    assert row.status == "skipped"
    if state in ("unknown", "sending"):
        assert "sin confirmar" in row.last_error
    assert row.attempts == 1
    assert calls == [row.alert_id]


@pytest.mark.parametrize("state", ["delivered", "failed", "not_configured", "skipped", "sending"])
def test_no_overwrite_of_terminal_or_live_claim(scenario, state):
    db, client, row, calls = scenario
    assert client.put(ROUTE, json={"enabled": False, "chat_id": CHAT}).status_code == 200
    row.status = state
    row.last_error = "previous"
    db.commit()
    assert client.post(f"{ROOT}/{row.alert_id}/dispatch").status_code == 200
    db.refresh(row)
    assert (row.status, row.attempts, row.last_error) == (state, 1, "previous")
    assert calls == [row.alert_id]


@pytest.mark.parametrize("user", ["other", None])
def test_unverified_owner_cannot_retire_a_retry(scenario, user):
    db, client, row, calls = scenario
    assert client.put(ROUTE, json={"enabled": False, "chat_id": CHAT}).status_code == 200
    db.info["user_id"] = user
    _expire(db, row)
    NotificationService().reconcile_stale_deliveries(db, tenant_id=1)
    db.refresh(row)
    assert row.status == "throttled"
    assert calls == [row.alert_id]


def test_valid_retry_still_runs(scenario):
    db, _, row, calls = scenario
    _expire(db, row)
    NotificationService().reconcile_stale_deliveries(db, tenant_id=1)
    db.refresh(row)
    assert row.status == "throttled"
    assert row.attempts == 2
    assert calls == [row.alert_id, row.alert_id]


def test_missing_binding_alone_does_not_prove_a_revocation(scenario):
    db, _, row, calls = scenario
    binding = db.scalars(select(TelegramChatBinding)).one()
    db.delete(binding)
    _expire(db, row)
    NotificationService().reconcile_stale_deliveries(db, tenant_id=1)
    db.refresh(row)
    assert row.status == "throttled"
    assert calls == [row.alert_id]

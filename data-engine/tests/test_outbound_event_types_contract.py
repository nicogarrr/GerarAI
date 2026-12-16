"""Contract tests ensuring OutboundEventType stays in sync with outbound_alerts.EVENT_TYPES."""

from __future__ import annotations

from typing import get_args
from uuid import uuid4

import main
from app.api.routes.alerts import (
    EmailEventType,
    EmailStatusOut,
    OutboundEventType,
    PushEventType,
    PushStatusOut,
    TelegramSubscriptionOut,
)
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import PushSubscription, Tenant, UserEmailBinding
from app.models.entities import TelegramChatBinding
from app.services import web_push
from app.services.outbound_alerts import EVENT_TYPES
from tests.auth_helpers import auth_settings, csrf_client, signed_request

SECRET = "outbound-event-types-secret-"


def _setup_client(monkeypatch):
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    monkeypatch.setattr(web_push, "is_configured", lambda _settings=None: True)
    init_db()
    tenant_ext = f"outbound-contract-{uuid4().hex[:8]}"
    user_id = f"user-{uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        tenant = Tenant(external_id=tenant_ext, name="Outbound contract test")
        db.add(tenant)
        db.flush()
        db.add(UserEmailBinding(tenant_id=tenant.id, user_id=user_id, address="user@example.com"))
        db.add(TelegramChatBinding(tenant_id=tenant.id, user_id=user_id, chat_id="123456789"))
        db.add(
            PushSubscription(
                tenant_id=tenant.id,
                user_id=user_id,
                endpoint="https://push.example/sub/12345678901234567890",
                endpoint_hash=f"hash-{uuid4().hex}",
                p256dh="B" * 32,
                auth_secret="A" * 16,
            )
        )
        db.commit()
    finally:
        db.close()
    return csrf_client(main.app), tenant_ext, user_id


def test_outbound_event_type_literal_matches_service_event_types():
    assert set(get_args(OutboundEventType)) == set(EVENT_TYPES)
    assert set(get_args(EmailEventType)) == set(EVENT_TYPES)
    assert set(get_args(PushEventType)) == set(EVENT_TYPES)
    assert "price_alert" in set(get_args(OutboundEventType))


def test_pydantic_models_validate_all_event_types_including_price_alert():
    subs = [TelegramSubscriptionOut(event_type=kind, enabled=False, chat_id=None) for kind in EVENT_TYPES]
    assert any(item.event_type == "price_alert" for item in subs)

    email_out = EmailStatusOut(
        email="u@example.com",
        smtp=True,
        preferences=[{"event_type": kind, "enabled": kind == "price_alert"} for kind in EVENT_TYPES],
    )
    assert [p.event_type for p in email_out.preferences if p.enabled] == ["price_alert"]

    push_out = PushStatusOut(
        enabled=True,
        public_key="pub",
        devices=1,
        preferences=[{"event_type": kind, "enabled": kind == "price_alert"} for kind in EVENT_TYPES],
    )
    assert [p.event_type for p in push_out.preferences if p.enabled] == ["price_alert"]


def test_http_outbound_routes_serve_and_toggle_price_alert(monkeypatch):
    client, tenant, user = _setup_client(monkeypatch)

    for path in (
        "/api/alerts/push/status",
        "/api/alerts/email-preferences",
        "/api/alerts/telegram-subscriptions",
    ):
        res = signed_request(client, SECRET, tenant, user, "GET", path)
        assert res.status_code == 200, f"{path}: {res.text}"
        body = res.json()
        prefs = body if isinstance(body, list) else body["preferences"]
        assert "price_alert" in [item["event_type"] for item in prefs]

    put_push = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/alerts/push/preferences/price_alert",
        json_body={"enabled": True},
    )
    assert put_push.status_code == 200, put_push.text
    assert put_push.json() == {"event_type": "price_alert", "enabled": True}

    put_email = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/alerts/email-preferences/price_alert",
        json_body={"enabled": True},
    )
    assert put_email.status_code == 200, put_email.text
    assert put_email.json() == {"event_type": "price_alert", "enabled": True}

    put_tg = signed_request(
        client, SECRET, tenant, user, "PUT", "/api/alerts/telegram-subscriptions/price_alert",
        json_body={"enabled": True, "chat_id": "123456789"},
    )
    assert put_tg.status_code == 200, put_tg.text
    assert put_tg.json() == {"event_type": "price_alert", "enabled": True, "chat_id": "123456789"}

    unlink = signed_request(client, SECRET, tenant, user, "DELETE", "/api/alerts/telegram-link")
    assert unlink.status_code == 200, unlink.text
    read = signed_request(client, SECRET, tenant, user, "GET", "/api/alerts/telegram-subscriptions")
    assert read.status_code == 200, read.text
    assert {row["event_type"] for row in read.json()} == set(EVENT_TYPES)
    assert all(row["chat_id"] is None and not row["enabled"] for row in read.json())

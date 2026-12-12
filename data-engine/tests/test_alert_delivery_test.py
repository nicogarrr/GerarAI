"""Prueba de entrega fuera de la app: destino propio, 1/hora, sin spam."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, TelegramChatBinding, UserEmailBinding
from app.services import delivery_test
from app.services.delivery_test import clear_cooldowns, send_delivery_test


@pytest.fixture()
def db():
    clear_cooldowns()
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[
        TelegramChatBinding.__table__, UserEmailBinding.__table__,
    ])
    session = Session(engine)
    session.info["tenant_id"] = 1
    session.info["user_id"] = "user-1"
    yield session
    session.close()


def _settings(**overrides):
    base = {
        "app_url": "https://gerarai.example.test",
        "telegram_enabled": True,
        "telegram_bot_token": "token-de-prueba",
        "telegram_api_base_url": "https://api.telegram.org",
        "telegram_timeout_seconds": 5.0,
        "smtp_host": "smtp.example.test",
        "smtp_from": "GerarAI <nico@example.test>",
        "web_push_enabled": False,
        "vapid_public_key": None,
        "vapid_private_key": None,
        "vapid_subject": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_sin_destino_no_envia_ni_consume_enfriamiento(db):
    result = send_delivery_test(db, _settings(), "telegram", now=1000.0)
    assert result["status"] == "skipped"
    # Vincular el chat y reintentar al momento: no hay enfriamiento previo.
    db.add(TelegramChatBinding(tenant_id=1, user_id="user-1", chat_id="12345"))
    db.commit()
    sent = []
    from app.services.notification_service import NotificationService
    original = NotificationService._dispatch_telegram
    NotificationService._dispatch_telegram = lambda self, s, p: sent.append(p) or {"status": "delivered", "error": None}
    try:
        result = send_delivery_test(db, _settings(), "telegram", now=1001.0)
    finally:
        NotificationService._dispatch_telegram = original
    assert result["status"] == "delivered"
    assert sent[0]["chat_id"] == "12345"
    assert "Prueba de entrega" in sent[0]["title"]


def test_segunda_prueba_en_una_hora_queda_en_enfriamiento(db):
    db.add(TelegramChatBinding(tenant_id=1, user_id="user-1", chat_id="12345"))
    db.commit()
    from app.services.notification_service import NotificationService
    original = NotificationService._dispatch_telegram
    calls = []
    NotificationService._dispatch_telegram = lambda self, s, p: calls.append(p) or {"status": "delivered", "error": None}
    try:
        first = send_delivery_test(db, _settings(), "telegram", now=2000.0)
        second = send_delivery_test(db, _settings(), "telegram", now=2060.0)
        third = send_delivery_test(db, _settings(), "telegram", now=2000.0 + 3601)
    finally:
        NotificationService._dispatch_telegram = original
    assert first["status"] == "delivered"
    assert second["status"] == "cooldown"
    assert second["retry_after_seconds"] == 3540
    assert third["status"] == "delivered"
    assert len(calls) == 2  # la de en medio nunca salio


def test_correo_solo_a_la_direccion_propia_verificada(db, monkeypatch):
    db.add(UserEmailBinding(tenant_id=1, user_id="user-1", address="nico@example.test"))
    db.commit()
    sent = {}
    monkeypatch.setattr(
        "app.services.email_delivery.send_email",
        lambda settings, content, to=None: sent.update(to=to, subject=content.subject)
        or {"status": "delivered", "error": None},
    )
    result = send_delivery_test(db, _settings(), "email", now=3000.0)
    assert result["status"] == "delivered"
    assert sent["to"] == ["nico@example.test"]
    assert "Prueba de entrega" in sent["subject"]


def test_push_sin_configurar_no_envia(db):
    result = send_delivery_test(db, _settings(), "push", now=4000.0)
    assert result["status"] == "not_configured"


def test_sin_identidad_no_envia(db):
    db.info.clear()
    assert send_delivery_test(db, _settings(), "telegram", now=5000.0)["status"] == "skipped"


def test_reserva_atomica_segunda_peticion_simultanea_no_envia(db):
    assert delivery_test._reserve_attempt(1, "user-1", "telegram", 9000.0) == 0
    assert delivery_test._reserve_attempt(1, "user-1", "telegram", 9000.0) == 3600
    assert delivery_test._reserve_attempt(1, "user-1", "email", 9000.0) == 0

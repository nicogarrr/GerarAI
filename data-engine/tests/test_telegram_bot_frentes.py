"""Bot de Telegram listo para activar: preferencias, webhook y recorrido.

Sin red real: el envio se sustituye por mocks y el webhook se prueba con
updates sinteticos. Fail-closed sin token/secreto cubierto aqui y en
test_telegram_notifications.py.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models import AlertDelivery
from app.models.entities import AlertSubscription, TelegramChatBinding, TelegramPreference
from app.services import notification_service, telegram_bot, telegram_preferences
from app.services.telegram_link import start_link, unlink
from tests.test_outbound_alerts import alert, db, opt_in  # noqa: F401


def _settings(**overrides):
    base = dict(
        telegram_enabled=True, telegram_bot_token="test-token",
        telegram_api_base_url="https://api.telegram.org",
        telegram_timeout_seconds=10, app_url="https://gerarai.example",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _mock_send(monkeypatch):
    calls = []
    monkeypatch.setattr(notification_service, "get_settings", lambda: _settings())
    monkeypatch.setattr(
        notification_service.NotificationService, "_dispatch_telegram",
        lambda self, settings, payload: calls.append(payload) or self._result("delivered"),
    )
    return calls


def test_quiet_hours_wrap_midnight_and_validation(db):
    row = telegram_preferences.upsert_preference(
        db, tenant_id=1, user_id="owner", quiet_start="23:00", quiet_end="08:00",
        timezone="Europe/Madrid", max_per_hour=5,
    )
    # 02:00 Madrid en invierno = 01:00 UTC: dentro del silencio.
    wait = telegram_preferences.quiet_seconds_remaining(
        row, datetime(2026, 12, 12, 1, 0, tzinfo=UTC))
    assert 5 * 3600 < wait <= 6 * 3600
    assert telegram_preferences.quiet_seconds_remaining(
        row, datetime(2026, 12, 12, 11, 0, tzinfo=UTC)) == 0
    with pytest.raises(ValueError):
        telegram_preferences.upsert_preference(
            db, tenant_id=1, user_id="owner", quiet_start="23:00", quiet_end=None,
            timezone="Europe/Madrid", max_per_hour=5)
    with pytest.raises(ValueError):
        telegram_preferences.upsert_preference(
            db, tenant_id=1, user_id="owner", quiet_start=None, quiet_end=None,
            timezone="No/Existe", max_per_hour=5)


def test_quiet_hours_defer_without_sending_or_duplicating(db, monkeypatch):
    calls = _mock_send(monkeypatch)
    opt_in(db)
    now_madrid_hour = datetime.now(UTC).hour  # ventana que cubre ahora seguro
    telegram_preferences.upsert_preference(
        db, tenant_id=1, user_id="owner",
        quiet_start="00:00", quiet_end="23:59",
        timezone="UTC", max_per_hour=20,
    )
    assert now_madrid_hour >= 0
    record = alert(db)
    record.channels = ["in_app", "telegram"]
    db.commit()
    result = notification_service.NotificationService().dispatch(db, record)
    assert result["telegram"]["status"] == "throttled"
    assert calls == []
    row = db.scalar(select(AlertDelivery).where(AlertDelivery.channel == "telegram"))
    assert row.status == "throttled" and row.attempts == 0


def test_hourly_cap_defers_after_limit(db, monkeypatch):
    calls = _mock_send(monkeypatch)
    opt_in(db)
    telegram_preferences.upsert_preference(
        db, tenant_id=1, user_id="owner", quiet_start=None, quiet_end=None,
        timezone="Europe/Madrid", max_per_hour=1,
    )
    first = alert(db)
    first.channels = ["telegram"]
    db.commit()
    notification_service.NotificationService().dispatch(db, first)
    second = alert(db, created=datetime.now(UTC) + timedelta(seconds=1))
    second.fingerprint = "segunda"
    second.channels = ["telegram"]
    db.commit()
    result = notification_service.NotificationService().dispatch(db, second)
    assert result["telegram"]["status"] == "throttled"
    assert len(calls) == 1


def test_closed_thesis_alert_never_reaches_telegram(db, monkeypatch):
    calls = _mock_send(monkeypatch)
    opt_in(db)
    record = alert(db)
    record.channels = ["telegram"]
    record.status = "resolved"
    record.metadata_ = {"decision_saved": True, "evidence_identity": "ev-1"}
    db.commit()
    result = notification_service.NotificationService().dispatch(db, record)
    assert result["telegram"]["status"] == "skipped"
    assert calls == []


def test_same_evidence_identity_not_sent_twice(db, monkeypatch):
    calls = _mock_send(monkeypatch)
    opt_in(db)
    first = alert(db)
    first.channels = ["telegram"]
    first.metadata_ = {"evidence_identity": "ev-misma"}
    db.commit()
    notification_service.NotificationService().dispatch(db, first)
    second = alert(db, created=datetime.now(UTC) + timedelta(seconds=2))
    second.fingerprint = "otra-fila-misma-evidencia"
    second.channels = ["telegram"]
    second.metadata_ = {"evidence_identity": "ev-misma"}
    db.commit()
    result = notification_service.NotificationService().dispatch(db, second)
    assert result["telegram"]["status"] == "skipped"
    assert len(calls) == 1


def test_thesis_text_has_quote_assumption_weight_and_deep_link():
    text = notification_service.NotificationService._telegram_text({
        "type": "thesis_broken", "title": "Supuesto contradicho",
        "message": "Revisar", "severity": "high", "company_id": 1, "alert_id": 2,
        "company_name": "Acme", "ticker": "ACME", "app_url": "https://gerarai.example",
        "thesis": {
            "thesis_change_id": 42, "evidence_quote": "revenue fell 12%",
            "assumption": "crecimiento de ingresos", "thesis_version": 3,
            "position_amount": "1.250", "position_currency": "EUR",
            "position_weight_pct": "4,2", "source_url": "https://example.com/10q",
        },
    })
    assert "«revenue fell 12%»" in text
    assert "crecimiento de ingresos" in text and "versión 3" in text
    assert "1.250 EUR" in text and "4,2 % de la cartera" in text
    assert "https://gerarai.example/research/ACME?view=changes#thesis-change-42" in text
    assert "no asesoramiento financiero" in text


def test_thesis_text_declares_missing_position():
    text = notification_service.NotificationService._telegram_text({
        "type": "thesis_broken", "title": "Cambio", "message": "",
        "severity": "medium", "company_id": 1, "alert_id": 2,
        "ticker": "ACME", "app_url": "", "thesis": {},
    })
    assert "no consta" in text
    assert "http" not in text


def test_unlink_disables_subscriptions_and_is_idempotent(db):
    opt_in(db)
    assert unlink(db) == {"linked": True, "unlinked": True}
    assert db.scalar(select(TelegramChatBinding)) is None
    assert all(not row.enabled for row in db.scalars(select(AlertSubscription)))
    assert unlink(db) == {"linked": False, "unlinked": True}


def _update(text, chat_type="private", chat_id=12345):
    return {"message": {"text": text, "chat": {"id": chat_id, "type": chat_type},
                        "from": {"id": chat_id}}}


def test_webhook_secret_fail_closed():
    with pytest.raises(HTTPException) as exc:
        telegram_bot.verify_webhook_secret(None, "lo-que-sea")
    assert exc.value.status_code == 503
    with pytest.raises(HTTPException) as exc:
        telegram_bot.verify_webhook_secret("s" * 40, "incorrecto")
    assert exc.value.status_code == 401
    telegram_bot.verify_webhook_secret("s" * 40, "s" * 40)


def test_bot_link_only_private_and_never_activates(db):
    replies = []
    link = start_link(db)
    token = link["command"].split()[1]
    group = telegram_bot.handle_update(
        db, _update(f"/link {token}", chat_type="group", chat_id=-999),
        reply=lambda c, t: replies.append((c, t)))
    assert group["action"] == "ignored_non_private"
    result = telegram_bot.handle_update(
        db, _update(f"/link {token}"), reply=lambda c, t: replies.append((c, t)))
    assert result["action"] == "link_received"
    # Proponer chat no vincula ni activa avisos: falta confirmar en la app.
    assert db.scalar(select(TelegramChatBinding)) is None
    again = telegram_bot.handle_update(db, _update(f"/link {token}"))
    assert again["action"] == "link_rejected"  # un solo uso
    assert token not in " ".join(text for _, text in replies)


def test_bot_unlink_and_help(db):
    opt_in(db)
    assert telegram_bot.handle_update(db, _update("/unlink"))["action"] == "unlinked"
    assert db.scalar(select(TelegramChatBinding)) is None
    assert telegram_bot.handle_update(db, _update("/unlink"))["action"] == "unlink_noop"
    replies = []
    telegram_bot.handle_update(db, _update("/help"), reply=lambda c, t: replies.append(t))
    assert "/link" in replies[0] and "no asesoramiento" in replies[0]


def test_preferences_default_without_row(db):
    assert telegram_preferences.as_dict(
        telegram_preferences.preference_for(db, 1, "owner"))["max_per_hour"] == 20
    assert db.scalar(select(TelegramPreference)) is None

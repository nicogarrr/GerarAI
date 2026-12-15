"""Prueba de entrega de alertas fuera de la app, sin spam.

Un mensaje de prueba claramente rotulado, SOLO al destino propio verificado
del usuario (su chat de Telegram vinculado, su direccion de correo firmada,
sus dispositivos push) y como maximo uno por hora y canal. Nunca crea una
alerta ni toca el outbox: es la acreditacion de que el canal llega, no un
aviso mas. Sin destino/configuracion devuelve ``not_configured``/``skipped``
sin consumir el enfriamiento.
"""

from __future__ import annotations

import hashlib
import threading
import time
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

COOLDOWN_SECONDS = 3600
CHANNELS = ("telegram", "email", "push")

# Solo en desarrollo y pruebas; en producción la reserva se comparte en Redis.
_lock = threading.Lock()
_last_attempt: dict[tuple[int, str, str], float] = {}


def _reserve_attempt(tenant: int, user: str, channel: str, now: float) -> int:
    """Reserva atomica del hueco: 0 si puede enviar, segundos de espera si no.

    Comprobar y registrar en dos pasos dejaba pasar dos peticiones
    concurrentes del mismo usuario/canal (doble prueba = spam).
    """
    with _lock:
        # Poda oportunista: el dict no crece sin limite.
        stale = [key for key, ts in _last_attempt.items() if now - ts > COOLDOWN_SECONDS]
        for key in stale:
            del _last_attempt[key]
        last = _last_attempt.get((tenant, user, channel))
        if last is not None and now - last < COOLDOWN_SECONDS:
            return max(1, int(COOLDOWN_SECONDS - (now - last)))
        _last_attempt[(tenant, user, channel)] = now
        return 0


def _reserve_shared_attempt(tenant: int, user: str, channel: str) -> int | None:
    """Segundos hasta la siguiente prueba; None si no se pudo comprobar el cupo."""
    from app.core.cache import _redis_client

    digest = hashlib.sha256(f"{tenant}:{channel}:{user}".encode()).hexdigest()
    key = f"cavaai:delivery-test:{digest}"
    try:
        client = _redis_client()
        if client is None:
            return None
        # SET NX no prolonga una reserva anterior. Leer su TTL en la misma
        # transacción evita confundir la caducidad con otra reserva nueva.
        with client.pipeline(transaction=True) as pipe:
            pipe.set(key, "1", nx=True, ex=COOLDOWN_SECONDS)
            pipe.pttl(key)
            reserved, remaining_ms = pipe.execute()
    except Exception:  # noqa: BLE001 - sin reserva confirmada no se envía la prueba
        return None
    if reserved:
        return 0
    if remaining_ms < 0:
        return None
    return max(1, (remaining_ms + 999) // 1000)


def clear_cooldowns() -> None:
    with _lock:
        _last_attempt.clear()


def _result(channel: str, status: str, error: str | None = None,
            retry_after: int | None = None) -> dict:
    result = {"channel": channel, "status": status, "error": error}
    if retry_after is not None:
        result["retry_after_seconds"] = retry_after
    return result


def send_delivery_test(db: Session, settings, channel: str,
                       now: float | None = None) -> dict:
    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if not tenant or not user:
        return _result(channel, "skipped", "Sin identidad verificada")
    if channel not in CHANNELS:
        return _result(channel, "skipped", "Canal no soportado")

    # Primero destino/configuracion: sin ellos no se consume el enfriamiento
    # y el usuario puede reintentar en cuanto vincule el canal.
    sender = _prepare_sender(db, settings, tenant, user, channel)
    if isinstance(sender, dict):
        return sender
    if settings.is_production:
        left = _reserve_shared_attempt(tenant, user, channel)
        if left is None:
            return _result(channel, "failed",
                           "No se pudo comprobar el límite. Prueba no enviada.",
                           retry_after=60)
    else:
        moment = time.monotonic() if now is None else now
        left = _reserve_attempt(tenant, user, channel, moment)
    if left > 0:
        return _result(channel, "cooldown",
                       "Ya se envio una prueba hace poco; espera para repetirla",
                       retry_after=left)
    outcome = sender()
    return _result(channel, outcome.get("status", "unknown"), outcome.get("error"),
                   outcome.get("retry_after"))


def _prepare_sender(db: Session, settings, tenant: int, user: str, channel: str):
    """Callable de envio al destino propio, o dict de resultado sin envio."""
    app_url = str(getattr(settings, "app_url", "") or "").strip().rstrip("/")
    if channel == "telegram":
        from app.models.entities import TelegramChatBinding
        from app.services.notification_service import NotificationService

        binding = db.scalar(select(TelegramChatBinding).where(
            TelegramChatBinding.tenant_id == tenant,
            TelegramChatBinding.user_id == user,
        ))
        if binding is None or not (binding.chat_id or "").strip():
            return _result(channel, "skipped", "Sin chat de Telegram vinculado")
        if not settings.telegram_enabled or not (settings.telegram_bot_token or "").strip():
            return _result(channel, "not_configured", "Telegram sin configurar")
        payload = {
            "chat_id": binding.chat_id,
            "severity": "low",
            "type": "delivery_test",
            "title": "Prueba de entrega de GerarAI",
            "message": "Si lees esto, las alertas por Telegram llegan a este chat. "
                       "No es una alerta real.",
            "company_id": None,
            "alert_id": None,
            **({"deep_link": f"{app_url}/alerts"} if app_url else {}),
        }
        return lambda: NotificationService()._dispatch_telegram(settings, payload)
    if channel == "email":
        from app.services import email_alerts
        from app.services.email_delivery import EmailContent, send_email, smtp_host_configured

        binding = email_alerts.binding_for(db, tenant, user)
        if binding is None:
            return _result(channel, "skipped", "Sin direccion de correo propia verificada")
        if not smtp_host_configured(settings):
            return _result(channel, "not_configured", "SMTP sin configurar")
        link = f"\n\nAbrir en GerarAI: {app_url}/alerts" if app_url else ""
        content = EmailContent(
            subject="[GerarAI] Prueba de entrega de alertas",
            text="Si lees esto, las alertas por correo llegan a esta direccion. "
                 f"No es una alerta real.{link}",
        )
        return lambda: send_email(settings, content, to=[binding.address])
    # push
    from app.services import web_push

    if not web_push.is_configured(settings):
        return _result(channel, "not_configured",
                       "Web Push requiere WEB_PUSH_ENABLED y claves VAPID")
    if not web_push.devices_for(db, tenant, user):
        return _result(channel, "skipped", "Sin dispositivos con notificaciones activadas")
    probe = SimpleNamespace(
        id=0, tenant_id=tenant, company_id=None, alert_type="delivery_test",
        title="Prueba de entrega de GerarAI",
        message="Si ves esto, las notificaciones push llegan a este dispositivo. "
                "No es una alerta real.",
    )
    return lambda: web_push.send_to_user(db, settings, probe)

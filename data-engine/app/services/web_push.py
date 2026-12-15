"""Web Push (PWA) sobre el outbox de alertas. Gratis: claves VAPID propias.

* Consentimiento: el usuario activa el permiso del navegador y, por separado,
  cada tipo de evento (``push_preferences``), igual que Telegram.
* Seguridad: el endpoint lo aporta el cliente y el servidor hace POST a el, asi
  que solo se aceptan https y los servicios de push de los navegadores
  (anti-SSRF). Los endpoints no se registran ni se exportan.
* Contenido: titulo y texto de la propia alerta, sin ids tecnicos.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PushPreference, PushSubscription, ResearchAlert

# Servicios de push de Chrome/Edge/Android, Firefox, Safari/iOS y Windows.
ALLOWED_HOST_SUFFIXES = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
)
MAX_BODY_CHARS = 180
PUSH_TTL_SECONDS = 6 * 3600


def endpoint_is_allowed(endpoint: str) -> bool:
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password or not host:
        return False
    if parts.port not in (None, 443):
        return False
    return any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_HOST_SUFFIXES)


def endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


def is_configured(settings) -> bool:
    return bool(settings.web_push_enabled and settings.vapid_public_key
                and settings.vapid_private_key and settings.vapid_subject)


def preference_for(
    db: Session, alert: ResearchAlert, *, _cache: dict | None = None
) -> PushPreference | None:
    """Preferencia de push que cubre esta alerta, o None. Mismas garantias que Telegram.

    _cache (solo dispatch_pending) memoiza por categoria la MISMA consulta
    dentro de una llamada; ver subscription_for.
    """
    from app.services.outbound_alerts import alert_after_opt_in, alert_category

    category = alert_category(db, alert)
    if category is None:
        return None
    user = db.info.get("user_id")
    key = ("push", category)
    row: PushPreference | None
    if _cache is not None and key in _cache:
        row = _cache[key]
    else:
        row = db.scalar(select(PushPreference).where(
            PushPreference.tenant_id == alert.tenant_id,
            PushPreference.user_id == user,
            PushPreference.event_type == category,
            PushPreference.enabled.is_(True),
        ))
        if _cache is not None:
            _cache[key] = row
    if row is None:
        return None
    return row if alert_after_opt_in(alert.created_at, row.enabled_at) else None


def devices_for(db: Session, tenant_id: int, user_id: str) -> list[PushSubscription]:
    return list(db.scalars(select(PushSubscription).where(
        PushSubscription.tenant_id == tenant_id, PushSubscription.user_id == user_id,
    ).order_by(PushSubscription.id)))


THESIS_ALERT_TYPES = frozenset({
    "thesis_broken", "claim_contradicted", "thesis_invalidation",
    "thesis_invalidation_filing",
})


def build_payload(alert: ResearchAlert, ticker: str | None = None) -> str:
    body = " ".join((alert.message or "").split())
    if len(body) > MAX_BODY_CHARS:
        body = body[: MAX_BODY_CHARS - 1].rstrip() + "…"
    # Al tocar la notificacion, una alerta de tesis abre la tarjeta
    # decidible del aviso (mismo destino que la tarjeta en la app,
    # alertThesisHref); la vista de tesis a secas no tiene botones de
    # decision. El resto, la bandeja.
    import re
    from urllib.parse import quote

    primary = re.split(r"[,\s]+", ticker.strip())[0] if ticker else ""
    url = "/alerts"
    if alert.alert_type in THESIS_ALERT_TYPES and re.fullmatch(r"[A-Za-z0-9.\-]{1,20}", primary or ""):
        anchor = f"#thesis-alert-{alert.id}" if isinstance(alert.id, int) and alert.id > 0 else "#cambios"
        url = f"/research/{quote(primary, safe='.-')}?view=fuentes{anchor}"
    return json.dumps({"title": (alert.title or "GerarAI")[:120], "body": body,
                       "url": url, "tag": f"alert-{alert.id}"}, ensure_ascii=False)


def _send(info: dict[str, Any], data: str, settings) -> None:
    from pywebpush import webpush

    webpush(subscription_info=info, data=data, vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_subject}, ttl=PUSH_TTL_SECONDS,
            timeout=settings.web_push_timeout_seconds)


def _classify(exc: Exception) -> tuple[str, int | None, bool]:
    """(estado del outbox, Retry-After, dispositivo caducado)."""
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None)
    if code in (404, 410):
        return "failed", None, True
    if code == 429:
        raw = (getattr(response, "headers", None) or {}).get("Retry-After")
        try:
            return "throttled", min(int(raw), 3600), False
        except (TypeError, ValueError):
            return "throttled", 600, False
    if isinstance(code, int) and 400 <= code < 500:
        return "failed", None, False
    return "unknown", None, False


def send_to_user(db: Session, settings, alert: ResearchAlert) -> dict:
    """Envia la alerta a todos los dispositivos del usuario de la sesion.

    Devuelve ``{"status", "error", "retry_after"?}`` con los estados del outbox.
    Un dispositivo caducado (404/410) se elimina; nunca se persiste texto de
    excepciones (pueden llevar el endpoint).
    """
    tenant_id, user_id = alert.tenant_id, db.info.get("user_id")
    if not is_configured(settings):
        return {"status": "not_configured", "error": "Web Push requiere WEB_PUSH_ENABLED y claves VAPID"}
    devices = devices_for(db, tenant_id, user_id) if tenant_id is not None and user_id else []
    if not devices:
        return {"status": "skipped", "error": "Sin dispositivos con notificaciones activadas"}
    ticker = None
    if alert.company_id is not None:
        from app.models import Company

        company = db.get(Company, alert.company_id)
        ticker = company.ticker if company else None
    data = build_payload(alert, ticker)
    delivered = 0
    worst: tuple[str, int | None] | None = None
    order = {"failed": 0, "unknown": 1, "throttled": 2}
    for device in devices:
        info = {"endpoint": device.endpoint, "keys": {"p256dh": device.p256dh, "auth": device.auth_secret}}
        try:
            _send(info, data, settings)
            delivered += 1
        except Exception as exc:
            status, retry_after, expired = _classify(exc)
            if expired:
                db.delete(device)
            if worst is None or order[status] > order[worst[0]]:
                worst = (status, retry_after)
    db.commit()
    if delivered:
        return {"status": "delivered", "error": None}
    status, retry_after = worst or ("unknown", None)
    result: dict = {"status": status, "error": "WebPushError"}
    if retry_after is not None:
        result["retry_after"] = retry_after
    return result


def send_community_payload(db: Session, settings, *, tenant_id: int,
                           user_id: str, title: str, body: str,
                           url: str = "/comunidad") -> dict:
    """Push de actividad de comunidad al autor, si el canal está activo.

    El opt-in «community_activity» lo comprueba quien llama; aquí solo se
    exige VAPID configurado y dispositivos del autor. Sin escrituras
    cross-tenant: un dispositivo caducado no se borra desde la sesión de
    otro miembro, lo limpia su propio flujo de alertas.
    """
    if not is_configured(settings):
        return {"status": "not_configured", "error": "Web Push no configurado"}
    devices = list(db.scalars(
        select(PushSubscription).where(
            PushSubscription.tenant_id == tenant_id,
            PushSubscription.user_id == user_id,
        ).order_by(PushSubscription.id)
        .execution_options(include_all_tenants=True)).all())
    if not devices:
        return {"status": "skipped", "error": "Sin dispositivos"}
    data = json.dumps(
        {"title": title[:120], "body": " ".join(body.split())[:MAX_BODY_CHARS],
         "url": url, "tag": "community-activity"},
        ensure_ascii=False)
    delivered = 0
    for device in devices:
        info = {"endpoint": device.endpoint,
                "keys": {"p256dh": device.p256dh, "auth": device.auth_secret}}
        try:
            _send(info, data, settings)
            delivered += 1
        except Exception:  # noqa: BLE001 - best-effort, sin filtrar endpoint
            continue
    return {"status": "delivered" if delivered else "failed",
            "error": None if delivered else "WebPushError"}

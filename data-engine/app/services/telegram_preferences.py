"""Preferencias transversales del bot: silencio nocturno y techo horario.

Los tipos de aviso (tesis, resultados, resumen diario, ...) se activan por
tipo en AlertSubscription; aqui vive lo que aplica a todo el canal. Sin
fila de preferencias: sin silencio y techo por defecto. Diferir nunca es
descartar: el dispatch marca la entrega 'throttled' con elegibilidad
futura y el reconciliador del outbox la reintenta pasada la ventana, con
el mismo claim atomico (sin duplicar).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AlertDelivery
from app.models.entities import TelegramPreference

DEFAULT_MAX_PER_HOUR = 20
DEFAULT_TIMEZONE = "Europe/Madrid"
_HHMM = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")


def parse_hhmm(value: str | None) -> time | None:
    if value is None:
        return None
    match = _HHMM.match(value.strip())
    if not match:
        raise ValueError("Hora no valida: usa HH:MM (00:00-23:59)")
    return time(int(match.group(1)), int(match.group(2)))


def valid_timezone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Zona horaria no valida: {name}") from exc
    return name


def preference_for(db: Session, tenant_id: int | None, user_id: str | None):
    if tenant_id is None or not user_id:
        return None
    return db.scalar(
        select(TelegramPreference).where(
            TelegramPreference.tenant_id == tenant_id,
            TelegramPreference.user_id == user_id,
        )
    )


def upsert_preference(
    db: Session,
    *,
    tenant_id: int,
    user_id: str,
    quiet_start: str | None,
    quiet_end: str | None,
    timezone: str,
    max_per_hour: int,
) -> TelegramPreference:
    start, end = parse_hhmm(quiet_start), parse_hhmm(quiet_end)
    if (start is None) != (end is None):
        raise ValueError("El silencio necesita hora de inicio y de fin, o ninguna")
    if start is not None and start == end:
        raise ValueError("El silencio no puede empezar y terminar a la misma hora")
    if not 1 <= max_per_hour <= 200:
        raise ValueError("El techo horario debe estar entre 1 y 200")
    valid_timezone(timezone)
    row = preference_for(db, tenant_id, user_id)
    if row is None:
        row = TelegramPreference(tenant_id=tenant_id, user_id=user_id)
        db.add(row)
    row.quiet_start = quiet_start.strip() if quiet_start else None
    row.quiet_end = quiet_end.strip() if quiet_end else None
    row.timezone = timezone
    row.max_per_hour = max_per_hour
    db.commit()
    db.refresh(row)
    return row


def as_dict(row: TelegramPreference | None) -> dict:
    if row is None:
        return {
            "quiet_start": None,
            "quiet_end": None,
            "timezone": DEFAULT_TIMEZONE,
            "max_per_hour": DEFAULT_MAX_PER_HOUR,
        }
    return {
        "quiet_start": row.quiet_start,
        "quiet_end": row.quiet_end,
        "timezone": row.timezone or DEFAULT_TIMEZONE,
        "max_per_hour": row.max_per_hour or DEFAULT_MAX_PER_HOUR,
    }


def quiet_seconds_remaining(row: TelegramPreference | None, now: datetime) -> int:
    """Segundos hasta salir del silencio (0 si no hay silencio activo)."""
    if row is None:
        return 0
    try:
        start, end = parse_hhmm(row.quiet_start), parse_hhmm(row.quiet_end)
        zone = ZoneInfo(row.timezone or DEFAULT_TIMEZONE)
    except ValueError:
        # Preferencia corrupta: no silenciar para siempre ni enviar a
        # ciegas de noche; se trata como sin silencio y la UI la reescribe.
        return 0
    if start is None or end is None:
        return 0
    local = now.astimezone(zone)
    current = local.time()
    if start < end:
        inside = start <= current < end
    else:  # cruza medianoche, p. ej. 23:00-08:00
        inside = current >= start or current < end
    if not inside:
        return 0
    end_today = datetime.combine(local.date(), end, tzinfo=zone)
    if end_today <= local:
        end_today += timedelta(days=1)
    return max(1, int((end_today - local).total_seconds()))


def rate_limit_seconds_remaining(
    db: Session, *, tenant_id: int | None, max_per_hour: int, now: datetime
) -> int:
    """Segundos hasta que quepa otro envio (0 si hay hueco en la hora).

    Cuenta entregas Telegram 'delivered' del tenant en la ultima hora por
    updated_at (hora del resultado). Es un techo de rafaga propio, ademas
    del 429 del proveedor que ya honra el outbox.
    """
    if tenant_id is None or max_per_hour <= 0:
        return 0
    since = now - timedelta(hours=1)
    sent = db.scalar(
        select(func.count())
        .select_from(AlertDelivery)
        .where(
            AlertDelivery.tenant_id == tenant_id,
            AlertDelivery.channel == "telegram",
            AlertDelivery.status == "delivered",
            AlertDelivery.updated_at >= since,
        )
    ) or 0
    if sent < max_per_hour:
        return 0
    oldest = db.scalar(
        select(func.min(AlertDelivery.updated_at)).where(
            AlertDelivery.tenant_id == tenant_id,
            AlertDelivery.channel == "telegram",
            AlertDelivery.status == "delivered",
            AlertDelivery.updated_at >= since,
        )
    )
    if oldest is None:
        return 60
    if oldest.tzinfo is None:
        oldest = oldest.replace(tzinfo=UTC)
    return max(60, int((oldest + timedelta(hours=1) - now).total_seconds()))

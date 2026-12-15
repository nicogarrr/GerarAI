"""Retencion de error_events y sus cubos (coste 0, sin red).

ENCENDIDO por defecto (``error_events_retention_enabled``, 2026-12-15) pero en
simulacro (``error_events_retention_dry_run`` True): cuenta lo que borraria y no
borra nada hasta que el operador lo ponga en False.

Reglas, en este orden:
1. Cubos de ``error_event_buckets`` de mas de 48 h (los escribe cada error aunque
   el vigilante este apagado; sin esto la tabla crece sin limite).
2. Filas ``resuelto`` cuya fecha de resolucion (``resolved_at`` o, si falta,
   ``last_seen``) tiene mas de 30 dias.
3. Tope de filas (5000): si hay mas, se borran las mas antiguas por ``last_seen``
   entre ``resuelto``/``ignorado`` y, si aun sobran, ``nuevo`` sin actividad en 90
   dias. Nunca ``en_curso`` ni ``reabierto`` (el piloto los esta tratando).
Cada ejecucion borra como mucho 1000 filas de error_events (lotes por id), para no
mantener un bloqueo largo; el resto cae en la siguiente ejecucion diaria.

Consultas (EXPLAIN pendiente del piloto; sin migracion nueva):
  select id from error_events where status = 'resuelto'
    and coalesce(resolved_at, last_seen) < :corte order by id limit 1000;
  select id from error_events where status in ('resuelto','ignorado')
    order by last_seen limit :n;
  delete from error_event_buckets where bucket_start < :corte48h;
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger("gerarai.error_events_retention")

RESOLVED_DAYS = 30
STALE_NEW_DAYS = 90
BUCKET_HOURS = 48
MAX_ROWS = 5000
BATCH = 1000


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _ids(db: Session, statement, limit: int) -> list[int]:
    return list(db.scalars(statement.limit(limit))) if limit > 0 else []


def run_retention(db: Session, *, now: datetime | None = None, settings=None) -> dict:
    from app.models.entities import ErrorEvent, ErrorEventBucket

    settings = settings or get_settings()
    if not settings.error_events_retention_enabled:
        return {"status": "disabled"}
    now = _utc(now or datetime.now(UTC))
    dry = bool(settings.error_events_retention_dry_run)
    result = {"status": "dry_run" if dry else "ok", "buckets": 0, "resolved": 0, "capped": 0}

    bucket_cut = now - timedelta(hours=BUCKET_HOURS)
    bucket_where = ErrorEventBucket.bucket_start < bucket_cut
    result["buckets"] = int(
        db.scalar(select(func.count()).select_from(ErrorEventBucket).where(bucket_where)) or 0
    )
    if not dry and result["buckets"]:
        db.execute(delete(ErrorEventBucket).where(bucket_where))

    resolved_cut = now - timedelta(days=RESOLVED_DAYS)
    resolved = (
        ErrorEvent.status == "resuelto",
        func.coalesce(ErrorEvent.resolved_at, ErrorEvent.last_seen) < resolved_cut,
    )
    resolved_ids = _ids(db, select(ErrorEvent.id).where(*resolved).order_by(ErrorEvent.id), BATCH)
    result["resolved"] = len(resolved_ids)
    budget = BATCH - len(resolved_ids)

    total = int(db.scalar(select(func.count()).select_from(ErrorEvent)) or 0)
    excess = max(0, total - len(resolved_ids) - MAX_ROWS)
    capped_ids: list[int] = []
    if excess:
        take = min(excess, budget)
        capped_ids = _ids(
            db,
            select(ErrorEvent.id)
            .where(ErrorEvent.status.in_(("resuelto", "ignorado")), ErrorEvent.id.not_in(resolved_ids or [0]))
            .order_by(ErrorEvent.last_seen, ErrorEvent.id),
            take,
        )
        missing = min(excess, budget) - len(capped_ids)
        if missing > 0:
            capped_ids += _ids(
                db,
                select(ErrorEvent.id)
                .where(
                    ErrorEvent.status == "nuevo",
                    ErrorEvent.last_seen < now - timedelta(days=STALE_NEW_DAYS),
                )
                .order_by(ErrorEvent.last_seen, ErrorEvent.id),
                missing,
            )
        if excess > len(capped_ids):
            logger.warning(
                "error_events sobre el tope (%s filas, tope %s): quedan %s sin poder borrarse",
                total,
                MAX_ROWS,
                excess - len(capped_ids),
            )
    result["capped"] = len(capped_ids)

    if not dry and (resolved_ids or capped_ids):
        db.execute(delete(ErrorEvent).where(ErrorEvent.id.in_(resolved_ids + capped_ids)))
    if not dry:
        db.commit()
    return result


def run_job(*, session_factory=None, settings=None) -> dict:
    """Entrada del planificador (cron diario)."""
    settings = settings or get_settings()
    if not settings.error_events_retention_enabled:
        return {"status": "disabled"}
    if session_factory is None:
        from app.core.database import SessionLocal as session_factory
    with session_factory() as db:
        result = run_retention(db, settings=settings)
    logger.info("error_events_retention %s", result)
    return result

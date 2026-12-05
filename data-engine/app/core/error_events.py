"""Persistencia de errores por firma (autoarreglo de bugs): upsert con contador.

Una fila por firma (``error_events.signature``): la primera vez inserta; las
siguientes suben ``count`` de forma atomica (``count = count + 1``) y mueven
``last_seen``. Un error ``resuelto`` que reaparece vuelve a ``nuevo``.
Mensaje y traceback llegan YA redactados (``redact_secrets``) y se acotan aqui
otra vez. Nada de esto rompe al llamador: ``record_error_event`` traga y
registra cualquier fallo, y ``record_in_background`` usa un hilo daemon con un
tope de hilos simultaneos (si esta saturado, descarta y cuenta ``dropped``).
"""

from __future__ import annotations

import hashlib
import logging
import threading
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets

logger = logging.getLogger("gerarai.error_events")

COMPONENTS = ("back", "front", "worker")
MAX_MESSAGE = 500
MAX_TRACEBACK = 8000
MAX_ROUTE = 300
MAX_INFLIGHT = 8
_META = ("build", "ua_class", "digest")

_inflight = threading.BoundedSemaphore(MAX_INFLIGHT)
dropped = 0


def make_signature(component: str, error_type: str, fingerprint: list[str] | tuple[str, ...]) -> str:
    raw = "|".join([component, error_type, *fingerprint])
    return hashlib.sha256(raw.encode()).hexdigest()


def record_error_event(
    *,
    component: str,
    error_type: str,
    message: str,
    traceback_text: str,
    fingerprint: list[str] | tuple[str, ...],
    route: str | None = None,
    session_factory=None,
    now: datetime | None = None,
    build: str | None = None,
    ua_class: str | None = None,
    digest: str | None = None,
) -> bool:
    """Upsert de una ocurrencia. True si quedo escrita; nunca lanza."""
    from app.models.entities import ErrorEvent

    if component not in COMPONENTS:
        return False
    when = now or datetime.now(UTC)
    values: dict[str, Any] = {
        "component": component,
        "route": (route or None) and route[:MAX_ROUTE],
        "error_type": error_type[:200],
        "message": redact_secrets(message)[:MAX_MESSAGE],
        "traceback": redact_secrets(traceback_text)[-MAX_TRACEBACK:],
    }
    for name, value, size in (("build", build, 40), ("ua_class", ua_class, 10), ("digest", digest, 64)):
        if value:
            values[name] = value[:size]
    signature = make_signature(component, error_type, fingerprint)
    try:
        if session_factory is None:
            from app.core.database import SessionLocal as session_factory
        with session_factory() as db:
            _upsert(db, ErrorEvent, signature, values, when)
        return True
    except Exception:  # noqa: BLE001 - el registro de errores nunca rompe nada
        logger.warning("error_events write failed", exc_info=True)
        return False


def _bump(db: Session, model, signature: str, values: dict[str, Any], when: datetime) -> int:
    result = db.execute(
        update(model)
        .where(model.signature == signature)
        .values(
            count=model.count + 1,
            last_seen=when,
            message=values["message"],
            traceback=values["traceback"],
            status=case((model.status == "resuelto", "nuevo"), else_=model.status),
            **{k: values[k] for k in _META if k in values},
        )
    )
    return result.rowcount


def _upsert(db: Session, model, signature: str, values: dict[str, Any], when: datetime) -> None:
    if _bump(db, model, signature, values, when):
        db.commit()
        return
    try:
        db.add(model(signature=signature, first_seen=when, last_seen=when, count=1, status="nuevo", **values))
        db.commit()
    except IntegrityError:
        # Otro hilo/proceso inserto la misma firma entre el UPDATE y el INSERT.
        db.rollback()
        _bump(db, model, signature, values, when)
        db.commit()


def record_in_background(**kwargs: Any) -> bool:
    """Escribe en un hilo daemon; descarta si ya hay MAX_INFLIGHT escrituras en curso."""
    global dropped
    if not _inflight.acquire(blocking=False):
        dropped += 1
        return False

    def run() -> None:
        try:
            record_error_event(**kwargs)
        finally:
            _inflight.release()

    try:
        threading.Thread(target=run, name="error-events", daemon=True).start()
    except Exception:  # noqa: BLE001
        _inflight.release()
        return False
    return True

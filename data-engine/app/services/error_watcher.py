"""Vigilante de error_events: avisa por Telegram al propietario (coste 0, sin LLM).

Corre en el planificador cada 5 min (job ``error_watcher``), con lock Redis y
tope de 30 s. APAGADO por defecto (``error_watcher_enabled``): sin el flag no se
registra el job. Sin TELEGRAM_ENABLED + TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID no
envia nada y lo registra en el log (no inventa destino). Usa el bot de Asistenta
ya existente (docs/telegram-outbound-alerts.md); los errores no llevan tenant, el
destino es el chat global del propietario.

Candidatas: filas ``nuevo`` o ``reabierto`` con actividad en la ultima hora.
Avisa si:
  a) firma nueva (primera vez hace menos de 1 h, nunca avisada) de back/worker, o
     de front con >= 3 ocurrencias en 10 min;
  b) regresion: la firma resuelta reaparecio (``reabierto``);
  c) repunte: >= 10 en la ultima hora y >= 5x la media horaria de las 24 h previas.
No avisa de: ``en_curso``/``ignorado``, errores de proveedor externo ya
clasificados (502 de upstream_network_error_handler, 429 de proveedor), firmas
avisadas hace menos de 6 h (el repunte tiene su propio limite: 1 aviso por hora y
firma, para no repetirse cada ciclo) ni un front aislado (< 3 en 10 min).
Topes: 1 aviso por firma y 6 h; 10 avisos al dia (zona Europe/Madrid); pasado el
tope, las firmas quedan marcadas y salen en UN resumen "N firmas mas" por hora;
si el vigilante falla, UN aviso "vigilante caido" por hora.

Series temporales: ``error_event_buckets`` (cubos de 5 min, escritos por
``record_error_event``). Las ventanas de 10 min, 1 h y 24 h suman cubos cuyo
``bucket_start`` cae dentro, asi que la de 10 min cubre en realidad entre 10 y
15 min. El contador de PR2 (``POST /api/client-errors`` escribe como mucho 1 vez
por firma y minuto) es una COTA MINIMA: el vigilante nunca lee
``error_events.count`` para decidir, solo los cubos, y un repunte real del front
puede estar subcontado; el aviso sale igual si el minimo ya supera el umbral.

Clasificacion determinista (``classify``): LOGICA = excepcion propia (TypeError,
KeyError, AttributeError, IndexError, ZeroDivisionError, ValidationError interno,
error de render del front) con un frame en app/ o componentes propios; NEGOCIO =
datos/proveedor/coste/permisos/precios, cuotas, 4xx de proveedor y rutas de
alertas/envios/pagos/importacion de cartera; ante la duda, NEGOCIO (solo aviso).
Cola minima del piloto (solo con ``error_watcher_autofix_enabled``, apagado): las
firmas LOGICA nuevas pasan a ``en_curso`` (el piloto escribe ``pr_url`` en la
fila; la fila lleva firma, traceback redactado y ruta). NEGOCIO nunca encola.

Fallo de Telegram: la fila no cambia; reintenta el ciclo siguiente, maximo 3
intentos por firma (``error_watch_state``, clave ``fail:<id>``).

Consultas (EXPLAIN pendiente del piloto, ver migracion 0158):
  select * from error_events where status in ('nuevo','reabierto')
    and last_seen >= :desde order by last_seen desc limit 200;
  select coalesce(sum(count),0) from error_event_buckets
    where signature = :s and bucket_start >= :a and bucket_start < :b;
"""

from __future__ import annotations

import logging
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import redact_secrets

logger = logging.getLogger("gerarai.error_watcher")

JOB_ID = "error_watcher"
LOCK_KEY = "error_watcher:lock"
LOCK_TTL_SECONDS = 60
DEADLINE_SECONDS = 30.0

ACTIVE_WINDOW = timedelta(hours=1)
NEW_WINDOW = timedelta(hours=1)
FRONT_WINDOW = timedelta(minutes=10)
FRONT_MIN_COUNT = 3
SPIKE_MIN_COUNT = 10
SPIKE_FACTOR = 5
SPIKE_BASELINE_HOURS = 24
COOLDOWN = timedelta(hours=6)
SPIKE_COOLDOWN = timedelta(hours=1)
DAILY_CAP = 10
SUMMARY_EVERY = timedelta(hours=1)
DOWN_EVERY = timedelta(hours=1)
MAX_SEND_ATTEMPTS = 3
RETENTION = timedelta(hours=48)
MAX_CANDIDATES = 200
MAX_TEXT_MESSAGE = 200
DAY_TZ = ZoneInfo("Europe/Madrid")

LOGICA = "LOGICA"
NEGOCIO = "NEGOCIO"
REGRESION = "REGRESION"

_LOGICA_TYPES = frozenset(
    {"TypeError", "KeyError", "AttributeError", "IndexError", "ZeroDivisionError", "ValidationError"}
)
_FRONT_LOGICA_TYPES = frozenset({"TypeError", "ReferenceError", "RangeError", "RenderError"})

# Ciclo de vida de transaccion por codigo propio (EV-5007). Defecto, no pico de negocio.
# OperationalError queda fuera a proposito: una caida real de la BD no abre hotfix.
_TXN_LIFECYCLE_TYPES = frozenset(
    {
        "IdleInTransactionSessionTimeout",
        "InFailedSqlTransaction",
        "PendingRollbackError",
        "InvalidRequestError",
        "InternalError",
    }
)
_TXN_LIFECYCLE_MESSAGE = re.compile(
    r"idle.in.transaction|current transaction is aborted|pending rollback"
    r"|rolled back due to a previous exception|terminating connection due to"
    r"|connection (?:was )?(?:closed|terminated|aborted)",
    re.IGNORECASE,
)
_EXTERNAL_TYPES = frozenset(
    {
        "ConnectError",
        "ConnectTimeout",
        "ReadTimeout",
        "ReadError",
        "WriteTimeout",
        "PoolTimeout",
        "TimeoutException",
        "NetworkError",
        "RemoteProtocolError",
        "ProxyError",
        "RequestException",
    }
)
_NEGOCIO_ROUTE_WORDS = ("alert", "send", "payment", "billing", "notification", "import")
_NEGOCIO_MESSAGE = re.compile(
    r"quota|rate.?limit|permission|forbidden|unauthori[sz]ed|price|valuation|cost|provider|api.?key"
    r"|\b(?:status|http|code)[ =:]*4\d\d\b",
    re.IGNORECASE,
)
_PY_FRAME = re.compile(r'File "([^"]+)"')
_FRONT_OWN = re.compile(r"[/\\](?:components|app|lib|hooks)[/\\]")

_last_down_alert: datetime | None = None


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


# --- clasificacion ----------------------------------------------------------------


def is_external_provider_error(error_type: str, message: str, traceback: str) -> bool:
    if error_type in _EXTERNAL_TYPES:
        return True
    if "upstream_network_error_handler" in traceback or "upstream_network_error_handler" in message:
        return True
    return bool(re.search(r"\b429\b", message))


def _has_own_frame(component: str, traceback: str) -> bool:
    if component == "front":
        return any(_FRONT_OWN.search(line) for line in traceback.splitlines() if "node_modules" not in line)
    for path in _PY_FRAME.findall(traceback):
        if "site-packages" in path or "dist-packages" in path:
            continue
        if path.startswith("app/") or "/app/" in path.replace("\\", "/"):
            return True
    return False


def is_txn_lifecycle_error(error_type: str, message: str) -> bool:
    if error_type == "IdleInTransactionSessionTimeout":
        return True
    return error_type in _TXN_LIFECYCLE_TYPES and bool(_TXN_LIFECYCLE_MESSAGE.search(message))


def _is_own_code(component: str, route: str | None, traceback: str) -> bool:
    # Un actor ES codigo de app: error_events recorta el traceback a 8000
    # caracteres y puede no conservar frames /app/ (EV-5007).
    if component == "worker" and (route or "").startswith("actor:"):
        return True
    return _has_own_frame(component, traceback)


def classify(
    *, component: str, route: str | None, error_type: str, message: str, traceback: str
) -> str | None:
    """LOGICA, NEGOCIO, o None si es un error de proveedor externo (sin aviso)."""
    if is_external_provider_error(error_type, message, traceback):
        return None
    if component != "front" and is_txn_lifecycle_error(error_type, message) and _is_own_code(
        component, route, traceback
    ):
        return LOGICA
    lowered_route = (route or "").lower()
    if any(word in lowered_route for word in _NEGOCIO_ROUTE_WORDS) or _NEGOCIO_MESSAGE.search(message):
        return NEGOCIO
    types = _FRONT_LOGICA_TYPES if component == "front" else _LOGICA_TYPES
    if error_type in types and _has_own_frame(component, traceback):
        return LOGICA
    return NEGOCIO


# --- estado y series -----------------------------------------------------------------


def _state_get(db: Session, key: str) -> str | None:
    from app.models.entities import ErrorWatchState

    return db.scalar(select(ErrorWatchState.value).where(ErrorWatchState.key == key))


def _state_set(db: Session, key: str, value: str, now: datetime) -> None:
    from app.models.entities import ErrorWatchState

    row = db.get(ErrorWatchState, key)
    if row is None:
        db.add(ErrorWatchState(key=key, value=value, updated_at=now))
    else:
        row.value, row.updated_at = value, now


def _bucket_sum(db: Session, signature: str, start: datetime, end: datetime | None = None) -> int:
    from app.models.entities import ErrorEventBucket as bucket

    query = select(func.coalesce(func.sum(bucket.count), 0)).where(
        bucket.signature == signature, bucket.bucket_start >= start
    )
    if end is not None:
        query = query.where(bucket.bucket_start < end)
    return int(db.scalar(query) or 0)


def purge(db: Session, now: datetime) -> None:
    from app.models.entities import ErrorEventBucket, ErrorWatchState

    cutoff = now - RETENTION
    db.execute(delete(ErrorEventBucket).where(ErrorEventBucket.bucket_start < cutoff))
    db.execute(delete(ErrorWatchState).where(ErrorWatchState.updated_at < cutoff))
    db.commit()


# --- decision -------------------------------------------------------------------------


@dataclass(frozen=True)
class Alert:
    event: Any
    kind: str  # regresion | repunte | nueva
    cls: str  # LOGICA | NEGOCIO
    detail: str = ""

    @property
    def label(self) -> str:
        return REGRESION if self.kind == "regresion" else self.cls


_PRIORITY = {"regresion": 0, "repunte": 1, "nueva": 2}


def decide(db: Session, event, now: datetime) -> Alert | None:
    """Regla que aplica a una fila candidata, o None. Solo lee cubos."""
    cls = classify(
        component=event.component,
        route=event.route,
        error_type=event.error_type,
        message=event.message or "",
        traceback=event.traceback or "",
    )
    if cls is None or event.status not in ("nuevo", "reabierto"):
        return None
    notified = _utc(event.last_notified_at) if event.last_notified_at else None
    # c) repunte: tiene su propio limite (1 por hora), no el de 6 h.
    hour = _bucket_sum(db, event.signature, now - timedelta(hours=1))
    if hour >= SPIKE_MIN_COUNT:
        baseline = _bucket_sum(
            db,
            event.signature,
            now - timedelta(hours=1 + SPIKE_BASELINE_HOURS),
            now - timedelta(hours=1),
        )
        mean = baseline / SPIKE_BASELINE_HOURS
        if hour >= SPIKE_FACTOR * mean and (notified is None or now - notified >= SPIKE_COOLDOWN):
            return Alert(event, "repunte", cls, f"{hour} en 1 h (media 24 h: {mean:.1f}/h)")
    if notified is not None and now - notified < COOLDOWN:
        return None
    # b) regresion: reaparecio tras resolverse y no se aviso despues de resolverse.
    if event.status == "reabierto":
        resolved = _utc(event.resolved_at) if event.resolved_at else None
        if notified is None or (resolved is not None and notified < resolved):
            return Alert(event, "regresion", cls)
        return None
    # a) firma nueva.
    if notified is None and _utc(event.first_seen) >= now - NEW_WINDOW:
        if event.component != "front":
            return Alert(event, "nueva", cls)
        if _bucket_sum(db, event.signature, now - FRONT_WINDOW) >= FRONT_MIN_COUNT:
            return Alert(event, "nueva", cls)
    return None


# --- mensaje y envio ------------------------------------------------------------------


def _short(value: str, limit: int) -> str:
    text = " ".join(redact_secrets(value or "").split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _stamp(value: datetime) -> str:
    return _utc(value).strftime("%Y-%m-%d %H:%MZ")


def build_text(alert: Alert) -> str:
    event = alert.event
    parts = [
        f"[{alert.label}] EV-{event.id}",
        event.component,
        _short(event.route or "-", 120),
        _short(event.error_type, 60),
        _short(event.message, MAX_TEXT_MESSAGE),
        f"n={event.count}",
        f"primera {_stamp(event.first_seen)}",
        f"ultima {_stamp(event.last_seen)}",
    ]
    if alert.kind == "repunte":
        parts.insert(1, f"REPUNTE {alert.detail}")
    return " | ".join(parts)


def telegram_configured(settings) -> bool:
    return bool(settings.telegram_enabled and settings.telegram_bot_token and settings.telegram_chat_id)


def send_telegram(settings, text: str, timeout: float | None = None) -> str:
    """sendMessage al chat del propietario con el bot de Asistenta. Nunca lanza."""
    if not telegram_configured(settings):
        return "not_configured"
    endpoint = f"{settings.telegram_api_base_url.rstrip('/')}/bot{settings.telegram_bot_token}/sendMessage"
    try:
        with httpx.Client(timeout=timeout or settings.telegram_timeout_seconds) as client:
            client.post(
                endpoint, json={"chat_id": settings.telegram_chat_id, "text": text}
            ).raise_for_status()
    except Exception as exc:  # noqa: BLE001 - un fallo de Telegram nunca rompe al vigilante
        logger.warning("error_watcher telegram failed: %s", type(exc).__name__)
        return "failed"
    return "delivered"


# --- ciclo ----------------------------------------------------------------------------


def _day_key(now: datetime) -> str:
    return "sent:" + now.astimezone(DAY_TZ).strftime("%Y-%m-%d")


def run_watcher(
    db: Session,
    *,
    now: datetime | None = None,
    settings=None,
    send: Callable[..., str] | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    deadline: float = DEADLINE_SECONDS,
) -> dict:
    from app.models.entities import ErrorEvent

    settings = settings or get_settings()
    if not settings.error_watcher_enabled:
        return {"status": "disabled"}
    if not telegram_configured(settings):
        logger.warning("error_watcher: Telegram sin configurar (enabled/token/chat_id); no se envia nada")
        return {"status": "not_configured"}
    deliver = send or (lambda text, timeout=None: send_telegram(settings, text, timeout))
    now = _utc(now or datetime.now(UTC))
    started = monotonic()
    purge(db, now)
    rows = db.scalars(
        select(ErrorEvent)
        .where(ErrorEvent.status.in_(("nuevo", "reabierto")), ErrorEvent.last_seen >= now - ACTIVE_WINDOW)
        .order_by(ErrorEvent.last_seen.desc())
        .limit(MAX_CANDIDATES)
    ).all()
    alerts = [a for a in (decide(db, row, now) for row in rows) if a is not None]
    alerts.sort(key=lambda a: (_PRIORITY[a.kind], -_utc(a.event.last_seen).timestamp()))
    result: dict[str, Any] = {"status": "ok", "sent": 0, "suppressed": 0, "failed": 0, "timed_out": False}
    day = _day_key(now)
    sent_today = int(_state_get(db, day) or 0)

    def remaining() -> float:
        return deadline - (monotonic() - started)

    def timeout_for_send() -> float:
        return max(1.0, min(settings.telegram_timeout_seconds, remaining()))

    for alert in alerts:
        event = alert.event
        if remaining() <= 0:
            result["timed_out"] = True
            break
        fail_key = f"fail:{event.id}"
        if int(_state_get(db, fail_key) or 0) >= MAX_SEND_ATTEMPTS:
            continue
        if sent_today >= DAILY_CAP:
            event.last_notified_at = now
            pending = int(_state_get(db, "summary_pending") or 0) + 1
            _state_set(db, "summary_pending", str(pending), now)
            db.commit()
            result["suppressed"] += 1
            continue
        if deliver(build_text(alert), timeout=timeout_for_send()) != "delivered":
            _state_set(db, fail_key, str(int(_state_get(db, fail_key) or 0) + 1), now)
            db.commit()
            result["failed"] += 1
            continue
        event.last_notified_at = now
        if alert.kind == "nueva" and alert.cls == LOGICA and settings.error_watcher_autofix_enabled:
            event.status = "en_curso"
        sent_today += 1
        _state_set(db, day, str(sent_today), now)
        db.commit()
        result["sent"] += 1
    _send_summary(db, now, deliver, result, remaining, timeout_for_send)
    return result


def _send_summary(db: Session, now: datetime, deliver, result: dict, remaining, timeout_for_send) -> None:
    pending = int(_state_get(db, "summary_pending") or 0)
    if pending <= 0 or remaining() <= 0:
        return
    last = _state_get(db, "summary_last")
    if last is not None and now - datetime.fromisoformat(last) < SUMMARY_EVERY:
        return
    text = (
        f"{pending} firmas mas sin aviso individual (tope de {DAILY_CAP} avisos al dia). Revisa error_events."
    )
    if deliver(text, timeout=timeout_for_send()) == "delivered":
        _state_set(db, "summary_pending", "0", now)
        _state_set(db, "summary_last", now.isoformat(), now)
        db.commit()
        result["summary"] = pending


# --- job del planificador ---------------------------------------------------------------


def alert_watcher_down(settings, exc: Exception, *, now: datetime | None = None, send=None) -> bool:
    """UN aviso "vigilante caido" por hora (estado en proceso: la BD puede ser la caida)."""
    global _last_down_alert
    now = _utc(now or datetime.now(UTC))
    if _last_down_alert is not None and now - _last_down_alert < DOWN_EVERY:
        return False
    deliver = send or (lambda text, timeout=None: send_telegram(settings, text, timeout))
    if deliver(f"vigilante caido: {type(exc).__name__} en {JOB_ID}") != "delivered":
        return False
    _last_down_alert = now
    return True


def run_job(*, lock_client=None, session_factory=None, settings=None, send=None) -> dict:
    """Entrada del planificador: flag, lock Redis, ciclo y aviso de caida."""
    settings = settings or get_settings()
    if not settings.error_watcher_enabled:
        return {"status": "disabled"}
    client = lock_client
    if client is None:
        try:
            from app.workers.dramatiq_app import _redis_client

            client = _redis_client()
        except Exception:  # noqa: BLE001 - sin Redis, max_instances=1 sigue evitando solapes
            logger.warning("error_watcher: sin Redis para el lock", exc_info=True)
    token = secrets.token_hex(8)
    held = False
    try:
        if client is not None:
            try:
                held = bool(client.set(LOCK_KEY, token, nx=True, ex=LOCK_TTL_SECONDS))
            except Exception:  # noqa: BLE001
                logger.warning("error_watcher: lock Redis no disponible", exc_info=True)
            else:
                if not held:
                    return {"status": "locked"}
        if session_factory is None:
            from app.core.database import SessionLocal as session_factory
        with session_factory() as db:
            return run_watcher(db, settings=settings, send=send)
    except Exception as exc:
        logger.exception("error_watcher fallo")
        alert_watcher_down(settings, exc, send=send)
        raise
    finally:
        if held:
            try:
                if client.get(LOCK_KEY) in (token, token.encode()):
                    client.delete(LOCK_KEY)
            except Exception:  # noqa: BLE001
                logger.warning("error_watcher: no se pudo soltar el lock", exc_info=True)

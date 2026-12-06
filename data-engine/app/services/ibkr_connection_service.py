"""Encrypted tenant Flex connections. Never calls trading endpoints."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from functools import wraps
from threading import Lock
from typing import Concatenate, NamedTuple, ParamSpec, TypeVar

# XML externo (servicio web de IBKR): defusedxml solo para PARSEAR.
from defusedxml import ElementTree as DefusedElementTree
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.llm_settings_crypto import decrypt_api_key, encrypt_api_key
from app.models import IBKRConnection, IbkrRawRow, IBKRSyncReceipt
from app.services.connectors.ibkr import IBKRFlexClient, IBKRFlexError
from app.services.ibkr_import_service import (
    _PNL_NOT_READY_MESSAGE,
    IBKRImportError,
    IBKRImportService,
    IBKRPnlNotReadyError,
    _statement_identity_blockers,
    validate_flex_xml,
)


class ConnectionError(ValueError):
    """Only fixed safe messages, no upstream payloads or credentials."""


# Tipos cortos de fallo persistibles en el receipt (sin mensajes ni datos
# sensibles). Lo no clasificado conserva "sync_failed", el valor historico.
ERROR_KINDS = frozenset({
    "sync_failed",
    "credentials",
    "timeout",
    "ibkr_rejected",
    "unavailable",
    "report",
    "not_ready",
    "connection_changed",
    "import",
})


class SyncError(ConnectionError):
    """Fallo de sincronizacion con tipo corto persistible en el receipt."""

    def __init__(self, kind: str, message: str, reason: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.reason = reason


# Subcausa del error "report", de vocabulario cerrado: se guarda en counts del receipt para saber
# cual de las validaciones fallo sin persistir mensajes ni datos del extracto.
ERROR_REASONS = frozenset({
    "too_large", "incomplete_or_pending", "account_or_date_mismatch", "missing_sections",
    "missing_report_date", "dates_differ", "statement_older",
})


def error_reason(exc: BaseException) -> str | None:
    """Subcausa de vocabulario cerrado, o None si no la hay o no es conocida."""
    reason = getattr(exc, "reason", None)
    return reason if reason in ERROR_REASONS else None


def error_kind(exc: BaseException) -> str:
    """Tipo corto para el receipt; lo no clasificado conserva 'sync_failed'."""
    kind = getattr(exc, "kind", None)
    return kind if kind in ERROR_KINDS else "sync_failed"


class SyncBusy(ConnectionError):
    """Another manual or scheduled sync already owns this tenant."""


# SQLite is test/dev only. Production exclusion is PostgreSQL session-scoped,
# on a dedicated connection: importer commits cannot accidentally release it.
_LOCAL_LOCKS: dict[int, Lock] = {}
_LOCAL_LOCKS_GUARD = Lock()
_LOCK_NAMESPACE = 0x49424B52


@contextmanager
def sync_lease(db: Session):
    tenant_id = require_tenant(db)
    engine = db.get_bind()
    if engine.dialect.name == "sqlite":
        with _LOCAL_LOCKS_GUARD:
            lock = _LOCAL_LOCKS.setdefault(tenant_id, Lock())
        if not lock.acquire(blocking=False):
            raise SyncBusy("Ya hay una sincronización IBKR en curso.")
        try:
            yield
        finally:
            lock.release()
        return
    if engine.dialect.name != "postgresql":
        raise ConnectionError("La sincronización necesita PostgreSQL.")
    with engine.connect() as lease:
        acquired = lease.scalar(text("SELECT pg_try_advisory_lock(:ns, :tenant)"),
                                {"ns": _LOCK_NAMESPACE, "tenant": tenant_id})
        lease.commit()
        if not acquired:
            raise SyncBusy("Ya hay una sincronización IBKR en curso.")
        try:
            yield
        finally:
            try:
                lease.execute(text("SELECT pg_advisory_unlock(:ns, :tenant)"),
                              {"ns": _LOCK_NAMESPACE, "tenant": tenant_id})
                lease.commit()
            except BaseException:
                # Never return a pooled connection still owning a session lock.
                lease.invalidate()
                raise


_P = ParamSpec("_P")
_R = TypeVar("_R")


def _connection_mutation(fn: Callable[Concatenate[Session, _P], _R]) -> Callable[Concatenate[Session, _P], _R]:
    """Serialize credential changes with sync across importer commit boundaries.

    Reject rather than wait: the caller can retry when the sync completes. The
    separate session advisory lease survives every commit on the ORM session.
    Acquire before any row lock to keep the lock order identical to sync.
    """
    @wraps(fn)
    def guarded(db: Session, *args: _P.args, **kwargs: _P.kwargs) -> _R:
        with sync_lease(db):
            return fn(db, *args, **kwargs)
    return guarded


def start_receipt(db: Session, *, revision: int, origin: str | None = None) -> int:
    # Origen del disparo ("manual" o "scheduled") en el JSONB de counts: sin
    # migracion. Los contadores numericos se fusionan al cerrar el receipt.
    counts = {"origin": origin} if origin in {"manual", "scheduled"} else {}
    receipt = IBKRSyncReceipt(tenant_id=require_tenant(db), revision=revision,
                              started_at=datetime.now(UTC), result="running", counts=counts)
    db.add(receipt)
    db.flush()
    receipt_id = receipt.id
    db.commit()
    return receipt_id


def _receipt_view(row: IBKRSyncReceipt | None) -> dict | None:
    if row is None:
        return None
    return {key: getattr(row, key) for key in (
        "id", "revision", "started_at", "finished_at", "period_start", "period_end",
        "result", "counts", "error_code",
    )}


# Only fixed numeric fields leave the importer. Row errors can contain raw XML
# attribute values, so store counts, never the messages or unknown attributes.
_COUNT_KEYS = (
    "positions_imported", "cash_imported", "trades_imported", "dividends_imported",
    "fees_imported", "cash_transactions_imported", "raw_rows_stored",
    "raw_rows_already_present", "rows_skipped", "fx_conversions_imported",
    "fx_conversions_skipped", "valuation_hold_kept",
)


def require_tenant(db: Session) -> int:
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        raise ConnectionError("Inicia sesión para configurar IBKR.")
    return tenant_id


def connection(db: Session, *, lock: bool = False) -> IBKRConnection | None:
    query = select(IBKRConnection).where(IBKRConnection.tenant_id == require_tenant(db))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def view(db: Session) -> dict:
    row = connection(db)
    latest = db.scalar(select(IBKRSyncReceipt).where(
        IBKRSyncReceipt.tenant_id == require_tenant(db),
    ).order_by(IBKRSyncReceipt.id.desc()).limit(1))
    return {
        "last_sync": _receipt_view(latest),
        "connected": bool(row and row.enabled and row.token_ciphertext),
        "account_id": row.account_id if row else None,
        "query_id": row.query_id if row and row.enabled else None,
        "status": row.status if row else "not_connected",
        "message": row.message if row else "Conecta una cuenta IBKR mediante Flex, solo lectura.",
        "last_attempt_at": row.last_attempt_at if row else None,
        "last_success_at": row.last_success_at if row else None,
        "statement_date": row.statement_date if row else None,
        "complete_query": row.complete_query if row else False,
    }


def validate_input(token: str, query_id: str, account_id: str) -> tuple[str, str, str]:
    token, query_id, account_id = token.strip(), query_id.strip(), account_id.strip().upper()
    if not re.fullmatch(r"[0-9]{8,128}", token):
        raise ConnectionError("Revisa el token Flex: debe contener solo números.")
    if not re.fullmatch(r"[0-9]{1,32}", query_id):
        raise ConnectionError("Revisa el Query ID de tu consulta Flex.")
    if not re.fullmatch(r"[A-Z][A-Z0-9]{2,63}", account_id):
        raise ConnectionError("Introduce la cuenta IBKR tal como figura en el extracto.")
    return token, query_id, account_id


def check_report(xml: str, account_id: str) -> date:
    # Strict gate: unlike manual imports this automatic path never partially
    # imports malformed rows or combines cash/positions from different dates.
    if len(xml) > 20_000_000:
        raise SyncError("report", "El extracto es demasiado grande. Reduce el período de la consulta Flex.", reason="too_large")
    validation_errors = validate_flex_xml(xml)
    if validation_errors:
        if any(_PNL_NOT_READY_MESSAGE in error for error in validation_errors):
            raise SyncError("not_ready", "IBKR aún prepara los costes del extracto. Reintenta más tarde.")
        raise SyncError("report", "El extracto Flex está incompleto o IBKR aún prepara los costes. Revisa la consulta y vuelve a intentarlo más tarde.", reason="incomplete_or_pending")
    root = DefusedElementTree.fromstring(xml)
    if _statement_identity_blockers(root, expected_account_id=account_id, max_age_days=5):
        raise SyncError("report", "La cuenta o la fecha del extracto no coincide. Selecciona una sola cuenta y un extracto reciente en IBKR.", reason="account_or_date_mismatch")
    statement = next(e for e in root.iter() if e.tag.rsplit('}', 1)[-1] == "FlexStatement")

    def _day(raw: str) -> date:
        raw = raw.split(';', 1)[0]
        return date.fromisoformat(raw) if '-' in raw else datetime.strptime(raw, "%Y%m%d").date()

    report_date = _day(statement.attrib["toDate"])
    # Informe de rango (curacion de huecos): las filas de posiciones y caja
    # pueden venir fechadas en cualquier dia del periodo pedido; se acepta
    # cualquier reportDate dentro de [fromDate, toDate]. Sin fromDate, el
    # periodo es un dia y la guardia queda como antes (== toDate).
    raw_from = statement.attrib.get("fromDate")
    from_date = _day(raw_from) if raw_from else report_date
    tags = {e.tag.rsplit('}', 1)[-1] for e in statement.iter()}
    if not {"OpenPositions", "CashReport"}.issubset(tags):
        raise SyncError("report", "La consulta debe incluir Open Positions y Cash Report, también cuando estén vacíos.", reason="missing_sections")
    for element in statement.iter():
        if element.tag.rsplit('}', 1)[-1] not in {"OpenPosition", "CashReportCurrency", "CashReport"}:
            continue
        if element.tag.rsplit('}', 1)[-1] == "CashReport" and "currency" not in element.attrib:
            continue
        raw = element.attrib.get("reportDate") or element.attrib.get("asOfDate") or element.attrib.get("toDate")
        if not raw:
            raise SyncError("report", "Incluye la fecha del informe en posiciones y caja para no mezclar fechas.", reason="missing_report_date")
        try:
            element_date = _day(raw)
        except ValueError:
            raise SyncError("report", "Las posiciones y la caja tienen fechas distintas. Revisa la consulta Flex.", reason="dates_differ") from None
        if not from_date <= element_date <= report_date:
            raise SyncError("report", "Las posiciones y la caja tienen fechas distintas. Revisa la consulta Flex.", reason="dates_differ")
    return report_date


# Maximo de dias que IBKR Flex Web Service acepta en una peticion con rango.
GAP_REQUEST_CAP_DAYS = 365


def last_closed_business_day(today: date | None = None) -> date:
    """Ultimo dia habil cerrado (lu-vi). Festivos no modelados: un to_date en
    festivo devuelve un extracto vacio o un not_ready transitorio que el sync
    ya reintenta; nunca un dato inventado."""
    day = (today or date.today()) - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


class GapRequestPlan(NamedTuple):
    from_date: str | None
    to_date: str | None
    capped: bool


def gap_request_plan(statement_date: date | None, *, today: date | None = None) -> GapRequestPlan:
    """Rango a pedir para curar el hueco desde el ultimo extracto importado.

    Sin extracto previo o sin hueco: sin fechas, la query usa su periodo por
    defecto (comportamiento historico). Hueco mayor que GAP_REQUEST_CAP_DAYS (365, el maximo de IBKR):
    sin fechas y ``capped=True``; lo cura el backfill historico, no el sync
    diario, y el caller lo anota en el receipt o el log.
    """
    if statement_date is None:
        return GapRequestPlan(None, None, False)
    end = last_closed_business_day(today)
    start = statement_date + timedelta(days=1)
    if start > end:
        return GapRequestPlan(None, None, False)
    if (end - start).days + 1 > GAP_REQUEST_CAP_DAYS:
        return GapRequestPlan(None, None, True)
    return GapRequestPlan(start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), False)


def latest_imported_report_date(db: Session, tenant_id: int) -> date | None:
    """Ultima fecha de extracto guardada en las filas crudas: ancla de huecos
    del flujo global (sin IBKRConnection)."""
    return db.scalar(
        select(func.max(IbkrRawRow.report_date))
        .where(
            IbkrRawRow.tenant_id == tenant_id,
            IbkrRawRow.report_date.is_not(None),
        )
        .execution_options(include_all_tenants=True)
    )


def note_receipt(db: Session, receipt_id: int | None, key: str, value: object) -> None:
    """Anota un dato en el intento en curso; import_report conserva la clave."""
    if receipt_id is None:
        return
    receipt = db.scalar(select(IBKRSyncReceipt).where(IBKRSyncReceipt.id == receipt_id))
    if receipt is not None and receipt.result == "running":
        counts = dict(receipt.counts or {})
        counts[key] = value
        receipt.counts = counts
        db.flush()


async def download(token: str, query_id: str, *, from_date: str | None = None, to_date: str | None = None) -> str:
    _msg = (
        "IBKR no pudo entregar el informe. Revisa token, caducidad, Query ID "
        "y restricciones de IP; si está preparándolo, prueba más tarde."
    )
    try:
        return await asyncio.wait_for(
            IBKRFlexClient(token=token, query_id=query_id).fetch_latest_xml(from_date, to_date), timeout=90,
        )
    except TimeoutError:
        raise SyncError("timeout", _msg) from None
    except IBKRFlexError:
        # IBKR respondio Fail (token caducado o invalido, query, IP, extracto).
        raise SyncError("ibkr_rejected", _msg) from None
    except Exception:
        # Red, DNS u otro fallo transitorio de entrega.
        raise SyncError("unavailable", _msg) from None


@_connection_mutation
def save_connection(db: Session, settings: Settings, *, token: str, query_id: str,
                    account_id: str, complete_query: bool, statement_date: date) -> dict:
    tenant_id = require_tenant(db)
    token, query_id, account_id = validate_input(token, query_id, account_id)
    row = connection(db, lock=True)
    if row and row.account_id != account_id:
        raise ConnectionError("Esta cartera ya está vinculada a otra cuenta IBKR. No se pueden mezclar cuentas en esta versión.")
    # Keep the high-water mark even when credentials were disconnected. A
    # renewed token/query must never make an older report eligible for import.
    if row and row.statement_date and statement_date < row.statement_date:
        raise SyncError("report", "El extracto es anterior al último verificado. Conservamos los datos más recientes.", reason="statement_older")
    # Preserve the existing owner-only legacy source account, never switch it.
    if settings.ibkr_flex_tenant_id == tenant_id and settings.ibkr_flex_account_id and settings.ibkr_flex_account_id.upper() != account_id:
        raise ConnectionError("La cuenta no coincide con la fuente IBKR existente de esta cartera.")
    ciphertext = encrypt_api_key(token, settings)
    if row is None:
        row = IBKRConnection(tenant_id=tenant_id, account_id=account_id, query_id=query_id)
        db.add(row)
    row.token_ciphertext = ciphertext
    row.query_id = query_id
    row.revision = (row.revision or 0) + 1
    row.enabled = True
    row.complete_query = complete_query
    row.status = "connected"
    row.message = "Conexión verificada. Pulsa Sincronizar para importar posiciones y caja."
    row.statement_date = statement_date
    db.commit()
    return view(db)


@_connection_mutation
def disconnect(db: Session) -> dict:
    row = connection(db, lock=True)
    if row:
        row.enabled = False
        row.token_ciphertext = None
        row.revision += 1
        row.status = "disconnected"
        row.message = "Desconectado. Se han conservado las posiciones y operaciones importadas."
        db.commit()
    return view(db)


def credentials(db: Session, settings: Settings) -> tuple[str, str, str, int]:
    row = connection(db)
    if not row or not row.enabled or not row.token_ciphertext:
        raise SyncError("credentials", "Conecta IBKR antes de sincronizar.")
    try:
        token = decrypt_api_key(row.token_ciphertext, settings)
    except Exception:
        raise SyncError(
            "credentials",
            "No se pudo descifrar el token guardado. Vuelve a conectar IBKR.",
        ) from None
    result = (token, row.query_id, row.account_id, row.revision)
    # Do not hold a DB transaction across report generation.
    db.commit()
    return result


def import_report(db: Session, xml: str, account_id: str, revision: int, *, receipt_id: int | None = None) -> dict:
    try:
        report_date = check_report(xml, account_id)
    except SyncError as exc:
        if exc.kind == "not_ready":
            _stamp_period(db, receipt_id, xml)
        raise
    row = connection(db, lock=True)
    if not row or not row.enabled or row.revision != revision:
        raise SyncError("connection_changed", "La conexión cambió durante la descarga. No se ha importado nada.")
    if row.statement_date and report_date < row.statement_date:
        raise SyncError("report", "El extracto es anterior al último verificado. Conservamos los datos más recientes.", reason="statement_older")
    if receipt_id is None:
        receipt_id = start_receipt(db, revision=revision, origin="manual")
        row = connection(db, lock=True)
        if not row or not row.enabled or row.revision != revision:
            raise SyncError("connection_changed", "La conexión cambió durante la descarga. No se ha importado nada.")
        if row.statement_date and report_date < row.statement_date:
            raise SyncError("report", "El extracto es anterior al último verificado. Conservamos los datos más recientes.", reason="statement_older")
    receipt = db.scalar(select(IBKRSyncReceipt).where(IBKRSyncReceipt.id == receipt_id))
    if not receipt or receipt.revision != revision or receipt.result != "running":
        raise SyncError("connection_changed", "El intento de sincronización ya no es válido.")
    statement = next(e for e in DefusedElementTree.fromstring(xml).iter()
                     if e.tag.rsplit('}', 1)[-1] == "FlexStatement")
    raw_start = statement.attrib.get("fromDate", "").split(';', 1)[0]
    try:
        receipt.period_start = date.fromisoformat(raw_start)
    except ValueError:
        receipt.period_start = None
    receipt.period_end = report_date
    # Period is flushed with the import; final result is saved after its commit.
    db.flush()
    row.last_attempt_at = datetime.now(UTC)
    try:
        result = IBKRImportService().import_flex_xml(
            db, xml, expected_account_id=account_id,
            reconcile=row.complete_query, query_complete_attested=row.complete_query,
        )
    except IBKRPnlNotReadyError:
        db.rollback()
        raise SyncError("not_ready", "IBKR aún prepara los costes del extracto. Reintenta más tarde.") from None
    except IBKRImportError:
        db.rollback()
        raise SyncError("import", "No se ha podido importar el extracto. Revisa la consulta Flex.") from None
    partial = bool(not row.complete_query or result.get("row_errors") or result.get("rows_skipped") or result.get("reconcile_blocked"))
    receipt = db.scalar(select(IBKRSyncReceipt).where(IBKRSyncReceipt.id == receipt_id))
    receipt.result = "partial" if partial else "synced"
    receipt.finished_at = datetime.now(UTC)
    counts = dict(receipt.counts or {})
    counts.update({key: result[key] for key in _COUNT_KEYS if type(result.get(key)) is int})
    counts["row_errors"] = len(result.get("row_errors") or [])
    counts["reconcile_blocked"] = len(result.get("reconcile_blocked") or [])
    receipt.counts = counts
    row = connection(db, lock=True)
    if row and row.enabled and row.revision == revision:
        row.last_success_at = datetime.now(UTC)
        row.statement_date = report_date
        row.status = "partial" if partial else "synced"
        row.message = "Datos actualizados sin cerrar posiciones ausentes. Confirma una consulta completa para reconciliar la cartera." if not row.complete_query else "Importación parcial: revisa la consulta antes de dar la cartera por completa." if partial else "Posiciones y caja sincronizadas con el extracto de IBKR."
    db.commit()
    return view(db)


# Tras este tiempo seguido en not_ready, la espera deja de ser "IBKR aun
# prepara la PyG" y pasa a ser un atasco: se avisa con la verdad y se baja a un
# intento al dia (el sync programado) en vez de martillear la Flex Web API.
NOT_READY_STALL = timedelta(hours=24)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def not_ready_streak(db: Session, tenant_id: int, revision: int) -> tuple[int, datetime | None]:
    """(intentos seguidos en not_ready, inicio del primero) para esa revision.

    Cuenta los receipts mas recientes con result=error y error_code=not_ready
    de la MISMA revision, hasta el primero que sea otra cosa. Un intento en
    curso (running) no corta la racha ni suma. Sin migracion: se deriva del
    historial, que ya es append-only.
    """
    rows = db.execute(
        select(IBKRSyncReceipt.result, IBKRSyncReceipt.error_code, IBKRSyncReceipt.started_at)
        .where(IBKRSyncReceipt.tenant_id == tenant_id, IBKRSyncReceipt.revision == revision)
        .order_by(IBKRSyncReceipt.id.desc())
        .limit(500)
        .execution_options(include_all_tenants=True)
    ).all()
    count, first = 0, None
    for result, error_code, started_at in rows:
        if result == "running":
            continue
        if result == "error" and error_code == "not_ready":
            count += 1
            first = started_at
            continue
        break
    return count, (_aware(first) if first is not None else None)


def not_ready_stalled(db: Session, tenant_id: int, revision: int, *, now: datetime | None = None) -> bool:
    _, first = not_ready_streak(db, tenant_id, revision)
    return first is not None and (now or datetime.now(UTC)) - first >= NOT_READY_STALL


def stalled_message(count: int, first: datetime, statement_date: date | None) -> str:
    last_valid = (
        f"el último extracto válido es del {statement_date:%d/%m/%Y}"
        if statement_date
        else "todavía no hay ningún extracto válido"
    )
    return (
        f"IBKR no entrega la PyG del extracto desde el {first:%d/%m/%Y} ({count} intentos seguidos). "
        f"Conservamos los datos anteriores; {last_valid}. "
        "Se reintenta una vez al día. Si persiste, revisa la consulta Flex o contacta con IBKR."
    )


def statement_period(xml: str) -> tuple[date | None, date | None]:
    """fromDate/toDate del FlexStatement, o (None, None) si no se pueden leer.

    Mejor esfuerzo para diagnostico: nunca lanza, no valida nada.
    """
    try:
        root = DefusedElementTree.fromstring(xml)
        statement = next(e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "FlexStatement")
    except Exception:  # noqa: BLE001
        return None, None

    def _day(name: str) -> date | None:
        raw = statement.attrib.get(name, "").split(";", 1)[0]
        try:
            return date.fromisoformat(raw) if "-" in raw else datetime.strptime(raw, "%Y%m%d").date()
        except ValueError:
            return None

    return _day("fromDate"), _day("toDate")


_ACCOUNT_LIKE = re.compile(r"\b[A-Za-z]{1,3}\d{5,}\b")


def not_ready_message(xml: str) -> str | None:
    """Texto del <Message> de IBKR que dice que el P/L no esta listo.

    Solo ese mensaje (no el resto del XML), normalizado, sin identificadores
    tipo cuenta y recortado a 300 caracteres: sin importes ni credenciales.
    """
    try:
        root = DefusedElementTree.fromstring(xml)
    except Exception:  # noqa: BLE001
        return None
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "Message":
            continue
        text_ = " ".join(" ".join(element.itertext()).split())
        if "realized p/l is not ready" in text_.lower():
            return _ACCOUNT_LIKE.sub("[cuenta]", text_)[:300]
    return None


def _stamp_period(db: Session, receipt_id: int | None, xml: str) -> None:
    """Guarda en el receipt en curso el periodo del XML rechazado.

    Se confirma ya: record_failure empieza con rollback y lo perderia.
    """
    if receipt_id is None:
        return
    receipt = db.scalar(select(IBKRSyncReceipt).where(IBKRSyncReceipt.id == receipt_id))
    if receipt is None or receipt.result != "running":
        return
    start, end = statement_period(xml)
    message = not_ready_message(xml)
    if start is None and end is None and message is None:
        return
    receipt.period_start, receipt.period_end = start, end
    if message is not None:
        receipt.counts = {**dict(receipt.counts or {}), "ibkr_message": message}
    db.commit()


def record_failure(db: Session, *, revision: int | None, receipt_id: int | None = None,
                   error_code: str = "sync_failed", error_reason: str | None = None) -> None:
    """Only the connection revision that started the failed request may change.

    No credentials obtained means no report request was attributed to a revision.
    Roll back its read transaction without changing a possibly renewed connection.
    """
    db.rollback()
    if revision is None:
        return
    if receipt_id is not None:
        receipt = db.scalar(select(IBKRSyncReceipt).where(IBKRSyncReceipt.id == receipt_id))
        if receipt and receipt.revision == revision and receipt.result == "running":
            receipt.result = "error"
            receipt.error_code = error_code if error_code in ERROR_KINDS else "sync_failed"
            receipt.finished_at = datetime.now(UTC)
            if error_reason in ERROR_REASONS:
                receipt.counts = {**dict(receipt.counts or {}), "error_reason": error_reason}
            db.flush()
            if receipt.error_code == "not_ready":
                streak, _ = not_ready_streak(db, receipt.tenant_id, revision)
                receipt.counts = {**dict(receipt.counts or {}), "not_ready_streak": streak}
    row = connection(db, lock=True)
    if row and row.enabled and row.revision == revision:
        row.last_attempt_at = datetime.now(UTC)
        row.status = "error"
        if error_code == "not_ready":
            streak, first = not_ready_streak(db, row.tenant_id, revision)
            if first is not None and datetime.now(UTC) - first >= NOT_READY_STALL:
                row.message = stalled_message(streak, first, row.statement_date)
            else:
                row.message = (
                    "IBKR aún prepara la PyG del extracto. Conservamos los datos anteriores; "
                    "se reintentará en la próxima sincronización."
                )
        else:
            row.message = "No se pudo sincronizar. Conservamos los datos anteriores; revisa la conexión y vuelve a intentarlo."
    db.commit()

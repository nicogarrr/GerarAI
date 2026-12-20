"""Eventos de resultados e índice de filings por compañía (ficha Quartr-like, Fase 1).

Fuentes gratuitas, todo con fuente y fecha; la ausencia es un estado honesto,
nunca un dato inventado:

- Finnhub ``/calendar/earnings`` (tier gratis): próxima fecha de resultados,
  hora (bmo/amc) y estimaciones de EPS/ingresos.
- Finnhub ``/stock/earnings`` (tier gratis): historial de 4 trimestres con
  EPS real vs estimado y sorpresa.
- SEC EDGAR submissions (data.sec.gov, sin key): índice de filings
  10-K/10-Q/8-K/DEF 14A... con fecha y enlace directo a sec.gov (lo abre el
  navegador del usuario; la VM no descarga el documento).

Nunca lanza por red: cada fuente degrada a ``status="unavailable"`` con el
motivo. La red es inyectable (tests herméticos sin salir a internet).
"""

from __future__ import annotations

import asyncio
import logging
import math
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets
from app.core.tenancy import tenant_filters
from app.models import Company, Document
from app.models.entities import (
    DecisionJournalEntry,
    DividendRecord,
    EarningsDate,
    InsiderTransaction,
    NewsEvent,
    Position,
    ThesisChange,
    ThesisVersion,
)
from app.services.connectors.finnhub import FinnhubClient
from app.services.connectors.sec import SECClient
from app.services.document_visibility import without_archive_duplicates
from app.services.holding_period import current_holding_starts
from app.services.pdmr_monetary_quality import transaction_value
from app.services.timeline_collection import TimelineCollector, TimelineEvents

logger = logging.getLogger(__name__)

FILING_FORMS = (
    "10-K",
    "10-K/A",
    "10-Q",
    "10-Q/A",
    "8-K",
    "8-K/A",
    "DEF 14A",
    "20-F",
    "6-K",
)

CALENDAR_CHUNK_DAYS = 90
# Tope total (cik + submissions + reintentos + EFTS) de la SEC dentro del GET
# /api/companies/{ticker}/filings.
FILINGS_SEC_BUDGET_SECONDS = 4.0
# Memoria corta de "SEC sin respuesta" (misma idea que los plazos 10-Q/10-K del
# calendario): cuando una carga agota el presupuesto esperando a EDGAR, las
# cargas de los siguientes DEADLINE segundos no vuelven a esperar los 4 s para
# acabar sirviendo lo mismo (la base con el estado ``unavailable``). Solo un
# agotamiento del presupuesto la activa: un 404/403 rapido o un ticker sin CIK
# no esperan y no cuentan como SEC caida.
FILINGS_SEC_DOWN_TTL_SECONDS = 120.0
_FAILED_UNTIL: dict[str, float] = {}
_SEC_DOWN_KEY = "sec"
CALENDAR_PAST_DAYS = 400
CALENDAR_FUTURE_DAYS = 120

# Cache en proceso de las llamadas a Finnhub de /events. Cada ficha pide ~7
# llamadas SECUENCIALES (6 trozos de calendario de 90 dias + historial EPS) y el
# pacer global de Finnhub (~50/min) separa cada intento HTTP, asi que paralelizar
# no ayuda y la ruta tarda ~1 s por llamada. Los trozos de calendario son de TODO
# el mercado (no dependen del ticker): una vez traidos sirven a cualquier ficha.
# DECLARADO: la ficha puede mostrar un calendario/historial de hasta
# EVENTS_CACHE_TTL_SECONDS de antiguedad. Solo se cachean respuestas validas
# (nunca "no disponible"/error): un fallo se reintenta en la siguiente peticion.
EVENTS_CACHE_TTL_SECONDS = 3600.0
# Un trozo de calendario o un historial EPS VACIO ([]) es ambiguo: puede ser real
# o un hueco transitorio de Finnhub. Se cachea poco para no fijar una hora un
# "sin resultados" que quiza era un fallo pasajero.
EVENTS_EMPTY_CACHE_TTL_SECONDS = 60.0
EVENTS_CACHE_MAX = 512
_events_cache: dict[tuple[Any, ...], tuple[float, Any, float]] = {}
_events_cache_lock = threading.Lock()


def clear_events_cache() -> None:
    with _events_cache_lock:
        _events_cache.clear()


def _cache_get(key: tuple[Any, ...]) -> Any | None:
    with _events_cache_lock:
        hit = _events_cache.get(key)
    if hit is not None and time.monotonic() - hit[0] < hit[2]:
        return hit[1]
    return None


def _cache_put(key: tuple[Any, ...], value: Any, *, empty: bool = False) -> None:
    ttl = EVENTS_EMPTY_CACHE_TTL_SECONDS if empty else EVENTS_CACHE_TTL_SECONDS
    with _events_cache_lock:
        if len(_events_cache) >= EVENTS_CACHE_MAX:
            _events_cache.clear()
        _events_cache[key] = (time.monotonic(), value, ttl)


# Tipo de los fetchers inyectables: mismas firmas que los métodos reales.
CalendarFetcher = Callable[[str, str], Awaitable[dict[str, Any] | None]]
EpsHistoryFetcher = Callable[[str], Awaitable[list[dict[str, Any]] | None]]
SubmissionsFetcher = Callable[[str], Awaitable[dict[str, Any] | None]]
CikFetcher = Callable[[str, str | None, str | None], Awaitable[str | None]]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _event_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _eps_surprise_percent(actual: float | None, estimate: float | None) -> float | None:
    """Compute from the two-decimal EPS shown in the Events panel (Intl half-expand)."""
    if actual is None or estimate is None or not math.isfinite(actual) or not math.isfinite(estimate):
        return None
    with localcontext() as ctx:
        ctx.prec = 400  # finite float inputs, including large malformed provider magnitudes
        cents = Decimal("0.01")
        actual_eps = Decimal(str(actual)).quantize(cents, rounding=ROUND_HALF_UP)
        expected_eps = Decimal(str(estimate)).quantize(cents, rounding=ROUND_HALF_UP)
        if not expected_eps:
            return None
        surprise = (actual_eps - expected_eps) / abs(expected_eps) * 100
        result = float(surprise.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
        if result == 0:
            return 0.0
        return result if math.isfinite(result) else None


class CompanyEventsService:
    def __init__(
        self,
        db: Session,
        *,
        calendar_fetcher: CalendarFetcher | None = None,
        eps_history_fetcher: EpsHistoryFetcher | None = None,
        submissions_fetcher: SubmissionsFetcher | None = None,
        cik_fetcher: CikFetcher | None = None,
    ) -> None:
        self.db = db
        self._finnhub = FinnhubClient()
        self._sec = SECClient()
        self._calendar_fetcher = calendar_fetcher or self._fetch_calendar_chunk
        self._eps_fetcher = eps_history_fetcher or self._fetch_eps_history
        self._submissions_fetcher = submissions_fetcher or self._fetch_submissions
        self._cik_fetcher = cik_fetcher or self._fetch_cik

    # ------------------------------------------------------------------
    # Fetchers reales (envoltura fina sobre los connectors)
    # ------------------------------------------------------------------
    async def _fetch_calendar_chunk(
        self, from_date: str, to_date: str
    ) -> dict[str, Any] | None:
        if not self._finnhub.configured():
            return None
        key = ("calendar", from_date, to_date)
        cached = _cache_get(key)
        if cached is not None:
            return cached
        try:
            payload = await self._finnhub._get(
                "/calendar/earnings", {"from": from_date, "to": to_date}
            )
        except Exception as exc:  # red, 4xx/5xx, timeout: degradación honesta
            logger.warning("finnhub calendar/earnings %s→%s falló: %s", from_date, to_date, redact_secrets(str(exc)))
            return None
        if not isinstance(payload, dict):
            return None
        rows = payload.get("earningsCalendar")
        if isinstance(rows, list):
            _cache_put(key, payload, empty=not rows)
        return payload

    async def _fetch_eps_history(self, symbol: str) -> list[dict[str, Any]] | None:
        if not self._finnhub.configured():
            return None
        key = ("eps", symbol.strip().upper())
        cached = _cache_get(key)
        if cached is not None:
            return cached
        try:
            payload = await self._finnhub._get("/stock/earnings", {"symbol": symbol})
        except Exception as exc:
            logger.warning("finnhub stock/earnings %s falló: %s", symbol, redact_secrets(str(exc)))
            return None
        if not isinstance(payload, list):
            return None
        _cache_put(key, payload, empty=not payload)
        return payload

    async def _fetch_submissions(self, cik: str) -> dict[str, Any] | None:
        try:
            payload = await self._sec.submissions(cik)
        except Exception as exc:
            logger.warning("EDGAR submissions CIK%s falló: %s", cik, redact_secrets(str(exc)))
            return None
        return payload if isinstance(payload, dict) else None

    async def _fetch_cik(
        self, ticker: str, entity_name: str | None = None, exchange: str | None = None
    ) -> str | None:
        try:
            if entity_name:
                return await self._sec.cik_for_ticker(ticker, entity_name=entity_name, exchange=exchange)
            return await self._sec.cik_for_ticker(ticker)
        except Exception as exc:
            logger.warning("EDGAR cik_for_ticker %s falló: %s", ticker, redact_secrets(str(exc)))
            return None

    # ------------------------------------------------------------------
    # Eventos de resultados
    # ------------------------------------------------------------------
    async def get_events(self, company: Company) -> dict[str, Any]:
        today = _utcnow().date()
        chunks: list[tuple[date, date]] = []
        start = today - timedelta(days=CALENDAR_PAST_DAYS)
        while start < today + timedelta(days=CALENDAR_FUTURE_DAYS):
            end = min(start + timedelta(days=CALENDAR_CHUNK_DAYS - 1),
                      today + timedelta(days=CALENDAR_FUTURE_DAYS))
            chunks.append((start, end))
            start = end + timedelta(days=1)

        calendar_rows: list[dict[str, Any]] = []
        calendar_chunks_ok = 0
        calendar_chunks_usable = 0
        for chunk_start, chunk_end in chunks:
            payload = await self._calendar_fetcher(
                chunk_start.isoformat(), chunk_end.isoformat()
            )
            if not isinstance(payload, dict) or not isinstance(payload.get("earningsCalendar"), list):
                continue
            rows = payload["earningsCalendar"]
            valid_rows = [
                row for row in rows
                if isinstance(row, dict) and self._parse_day(row.get("date")) is not None
            ]
            if len(valid_rows) == len(rows):
                calendar_chunks_ok += 1
                calendar_chunks_usable += 1
            elif valid_rows:
                calendar_chunks_usable += 1
            for row in valid_rows:
                if str(row.get("symbol", "")).upper() == company.ticker.upper():
                    calendar_rows.append(row)

        eps_rows = await self._eps_fetcher(company.ticker)
        eps_status = "ok" if eps_rows is not None else "unavailable"
        if eps_rows is not None:
            usable_eps = [
                row for row in eps_rows
                if isinstance(row, dict)
                and (
                    row.get("symbol") is None
                    or str(row["symbol"]).strip().upper() == company.ticker.strip().upper()
                )
                and (day := self._parse_day(row.get("period"))) is not None
                and day <= today
            ]
            if len(usable_eps) != len(eps_rows):
                eps_status = "partial" if usable_eps else "unavailable"
            eps_rows = usable_eps

        next_event = self._next_event(calendar_rows, today)
        history = self._history(calendar_rows, eps_rows, today)
        calendar_status = (
            "unavailable" if not calendar_chunks_usable else
            "ok" if calendar_chunks_ok == len(chunks) else "partial"
        )
        warnings = []
        if calendar_status == "partial":
            warnings.append(
                f"Calendario de resultados parcial: {calendar_chunks_ok} de {len(chunks)} "
                "rangos consultados. Pueden faltar eventos; una ausencia no confirma que no haya resultados."
            )
        elif calendar_status == "unavailable":
            warnings.append(
                "Calendario de resultados no disponible: Finnhub sin respuesta, sin cobertura "
                "o con filas/fechas no verificables."
            )
        if eps_status == "partial":
            warnings.append(
                "Histórico de BPA parcial: se han omitido filas con periodo ausente, inválido o futuro, o símbolo distinto del solicitado."
            )
        elif eps_status == "unavailable":
            warnings.append("Histórico de BPA no disponible: pueden faltar cifras y sorpresas de resultados.")

        return {
            "ticker": company.ticker,
            "company_name": company.name,
            "as_of": _utcnow().isoformat(),
            "calendar_status": calendar_status,
            "eps_history_status": eps_status,
            "next_event": next_event,
            "history": history,
            "source": "Finnhub (calendar/earnings + stock/earnings, tier gratuito)",
            "note": " ".join(warnings) or None,
        }

    @staticmethod
    def _parse_day(value: Any) -> date | None:
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    def _next_event(
        self, rows: list[dict[str, Any]], today: date
    ) -> dict[str, Any] | None:
        future = [
            row for row in rows
            if (day := self._parse_day(row.get("date"))) is not None and day >= today
        ]
        if not future:
            return None
        row = min(future, key=lambda r: self._parse_day(r.get("date")) or today)
        return {
            "date": row.get("date"),
            "hour": row.get("hour") or None,
            "quarter": row.get("quarter"),
            "year": row.get("year"),
            "eps_estimate": _event_number(row.get("epsEstimate")),
            "revenue_estimate": _event_number(row.get("revenueEstimate")),
            "source": "Finnhub /calendar/earnings",
        }

    def _history(
        self,
        calendar_rows: list[dict[str, Any]],
        eps_rows: list[dict[str, Any]] | None,
        today: date,
    ) -> list[dict[str, Any]]:
        by_period: dict[tuple[str, str, str, str], dict[str, Any]] = {}

        def event_key(period: str, row: dict[str, Any], feed: str) -> tuple[str, str, str, str]:
            quarter = str(row.get("quarter", ""))
            year = str(row.get("year", ""))
            known = quarter in {"1", "2", "3", "4"} and len(year) == 4 and year.isascii() and year.isdigit()
            return period, quarter, year, "" if known else feed

        for row in calendar_rows:
            day = self._parse_day(row.get("date"))
            if day is None or day >= today:
                continue
            period = day.isoformat()
            by_period[event_key(period, row, "calendar")] = {
                "period": period,
                "release_date": period,
                "fiscal_period": None,
                "quarter": row.get("quarter"),
                "year": row.get("year"),
                "eps_estimate": _event_number(row.get("epsEstimate")),
                "eps_actual": _event_number(row.get("epsActual")),
                "revenue_estimate": _event_number(row.get("revenueEstimate")),
                "revenue_actual": _event_number(row.get("revenueActual")),
                "eps_surprise_percent": None,
                "source": "Finnhub /calendar/earnings",
            }
        for row in eps_rows or []:
            day = self._parse_day(row.get("period"))
            if day is None or day > today:
                continue
            period = day.isoformat()
            entry = by_period.setdefault(
                event_key(period, row, "stock"),
                {
                    "period": period,
                    "release_date": None,
                    "fiscal_period": period,
                    "quarter": row.get("quarter"),
                    "year": row.get("year"),
                    "eps_estimate": None,
                    "eps_actual": None,
                    "revenue_estimate": None,
                    "revenue_actual": None,
                    "eps_surprise_percent": None,
                    "source": "Finnhub /stock/earnings",
                },
            )
            entry["fiscal_period"] = period
            contributed = False
            for field, provider_key in (("eps_estimate", "estimate"), ("eps_actual", "actual")):
                if entry[field] is None and (value := _event_number(row.get(provider_key))) is not None:
                    entry[field] = value
                    contributed = True
            if contributed and entry["source"] == "Finnhub /calendar/earnings":
                entry["source"] += " + Finnhub /stock/earnings"
        # La sorpresa se recalcula desde el par mostrado (ver
        # _eps_surprise_percent): el valor del proveedor no cuadra con las
        # cifras redondeadas de la propia tabla.
        for entry in by_period.values():
            entry["eps_surprise_percent"] = _eps_surprise_percent(
                entry["eps_actual"], entry["eps_estimate"]
            )
        return sorted(
            by_period.values(), key=lambda item: item["period"], reverse=True
        )[:8]

    # ------------------------------------------------------------------
    # Índice de filings
    # ------------------------------------------------------------------
    async def get_filings(self, company: Company, *, limit: int = 40) -> dict[str, Any]:
        # Presupuesto TOTAL de red para la SEC dentro del GET: con EDGAR caido,
        # los reintentos con backoff + el fallback EFTS tardaban ~15 s y el
        # usuario esperaba con la pestana colgada. Pasado el presupuesto se
        # sirve lo que ya hay en la base (documentos importados) con estado
        # honesto ``unavailable``.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + FILINGS_SEC_BUDGET_SECONDS
        timed_out = False
        # SEC sin respuesta hace poco: presupuesto ya agotado, misma salida
        # que si se hubiera vuelto a esperar los 4 s.
        sec_down = _FAILED_UNTIL.get(_SEC_DOWN_KEY, 0.0) > time.monotonic()
        if sec_down:
            deadline = loop.time()
        cik: str | None = company.cik
        if not cik:
            try:
                cik = await asyncio.wait_for(
                    self._cik_fetcher(company.ticker, company.name, company.exchange),
                    max(0.0, deadline - loop.time()),
                )
            except TimeoutError:
                timed_out = True
                cik = None
        filings: list[dict[str, Any]] = []
        sec_status = "unavailable"
        note: str | None = None
        partial_source: str | None = None

        if cik:
            try:
                payload = await asyncio.wait_for(
                    self._submissions_fetcher(str(cik).zfill(10)),
                    max(0.0, deadline - loop.time()),
                )
            except TimeoutError:
                timed_out = True
                payload = None
                logger.warning(
                    "EDGAR submissions CIK%s sin respuesta en %.1fs; se sirve la base",
                    cik,
                    FILINGS_SEC_BUDGET_SECONDS,
                )
            if payload is not None:
                filing_index = payload.get("filings") if isinstance(payload, dict) else None
                recent = filing_index.get("recent") if isinstance(filing_index, dict) else None
                columns = ("accessionNumber", "form", "filingDate", "reportDate", "primaryDocument")
                if not isinstance(recent, dict) or any(
                    name in recent and not isinstance(recent[name], list) for name in columns
                ):
                    payload = None
                    note = "Índice SEC no verificable: respuesta sin estructura de filings recientes. Se listan los documentos ya importados."
            if payload is not None:
                fallback = payload.get("_fallback")
                # Origen y estado honestos: una respuesta reconstruida desde
                # EDGAR full-text search es PARCIAL, no "ok" de data.sec.gov.
                sec_status = "partial" if fallback else "ok"
                filings = self._map_submissions(str(cik), payload, company.ticker, limit)
                if fallback:
                    partial_source = "SEC EDGAR full-text search (efts.sec.gov), cobertura parcial"
                    for entry in filings:
                        entry["source"] = "SEC EDGAR (efts.sec.gov)"
                    note = payload.get("_fallback_note") or partial_source
                excluded_dates = self._unverifiable_filing_dates(payload)
                if excluded_dates:
                    sec_status = "partial"
                    date_notice = (
                        f"Se han omitido {len(excluded_dates)} filings con fecha de presentación "
                        "ausente, inválida o futura; el índice mostrado es parcial."
                    )
                    note = f"{note} {date_notice}" if note else date_notice
            elif timed_out:
                note = "SEC EDGAR no respondió a tiempo; se listan los documentos ya importados."
            else:
                note = note or "SEC EDGAR no accesible desde el servidor en este momento."
        elif timed_out:
            note = "SEC EDGAR no respondió a tiempo; se listan los documentos ya importados."
        if timed_out and not sec_down:
            _FAILED_UNTIL[_SEC_DOWN_KEY] = time.monotonic() + FILINGS_SEC_DOWN_TTL_SECONDS
        if not filings:
            db_docs = self._db_documents(company, limit)
            if db_docs:
                note = note or "Sin índice SEC; se listan documentos ya importados."
        return {
            "ticker": company.ticker,
            "company_name": company.name,
            "as_of": _utcnow().isoformat(),
            "sec_status": sec_status,
            "filings": filings,
            "documents": self._db_documents(company, limit),
            "source": (partial_source or "SEC EDGAR (data.sec.gov)") if filings else None,
            "note": note
            or (None if filings else "Sin filings SEC para este ticker (¿compañía no estadounidense?). Documentos ESEF/CNMV llegan en Fase 2."),
        }

    @staticmethod
    def _column(recent: dict[str, Any], name: str, index: int) -> Any:
        values = recent.get(name) or []
        return values[index] if index < len(values) else None

    @staticmethod
    def _items(value: Any) -> str | None:
        """Items del 8-K tal como los da EDGAR (p. ej. "2.02,9.01"); vacío o no texto = None, nunca inventado."""
        text = value.strip() if isinstance(value, str) else ""
        return text or None

    def _unverifiable_filing_dates(self, payload: dict[str, Any]) -> set[int]:
        recent = (payload.get("filings") or {}).get("recent") or {}
        today = _utcnow().date()
        allowed = {form.upper() for form in FILING_FORMS}
        return {
            index for index, _ in enumerate(recent.get("accessionNumber") or [])
            if str(self._column(recent, "form", index)).upper() in allowed
            and ((day := self._parse_day(self._column(recent, "filingDate", index))) is None
                 or day > today)
        }

    def _map_submissions(
        self, cik: str, payload: dict[str, Any], ticker: str, limit: int
    ) -> list[dict[str, Any]]:
        recent = (payload.get("filings") or {}).get("recent") or {}
        accessions = recent.get("accessionNumber") or []
        allowed = {form.upper() for form in FILING_FORMS}
        items: list[dict[str, Any]] = []
        excluded_dates = self._unverifiable_filing_dates(payload)
        for index, accession in enumerate(accessions):
            if index in excluded_dates:
                continue
            form = self._column(recent, "form", index)
            if not form or str(form).upper() not in allowed:
                continue
            primary_document = self._column(recent, "primaryDocument", index)
            try:
                url = (
                    SECClient.filing_document_url(cik, str(accession), str(primary_document))
                    if primary_document
                    else SECClient.filing_index_url(cik, str(accession))
                )
            except ValueError:
                continue
            items.append(
                {
                    "form": str(form),
                    "filed_at": self._column(recent, "filingDate", index),
                    "period": self._column(recent, "reportDate", index),
                    "items": self._items(self._column(recent, "items", index)),
                    "accession": str(accession),
                    "url": url,
                    "source": "SEC EDGAR",
                }
            )
            if len(items) >= limit:
                break
        return items

    def _db_documents(self, company: Company, limit: int) -> list[dict[str, Any]]:
        # F252: hay filas duplicadas del mismo filing de la SEC (re-ingestas
        # historicas con bytes ligeramente distintos). El dedupe se hace en
        # SQL antes del LIMIT para que el limite se aplique sobre las filas
        # ya visibles; sin URL no se deduplica por titulo: dos notas
        # homonimas con contenido distinto son documentos distintos y se
        # muestran ambos, igual que en la vista global.
        rows = self.db.execute(
            without_archive_duplicates(
                select(Document).where(Document.company_id == company.id)
            )
            .order_by(Document.created_at.desc())
            .limit(limit)
        ).scalars().all()
        return [
            {
                "title": row.title,
                "source_type": row.source_type,
                "url": row.source_url,
                "published_at": row.published_at.isoformat() if row.published_at else None,
                "imported_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]



# ---------------------------------------------------------------------------
# Eventos guardados para el gráfico de precio de la ficha («Precio y eventos»).
# Solo tablas propias: resultados (earnings_dates), dividendos (dividend_records),
# filings y noticias (news_events), insiders (insider_transactions) y la posición
# (positions/transactions). Ninguna llamada a proveedores en la petición.
# ---------------------------------------------------------------------------
TIMELINE_INSIDER_MIN_VALUE = 100_000.0
TIMELINE_NEWS_MIN_MATERIALITY = 5
TIMELINE_FILING_TYPES = frozenset({"new_filing", "ownership_disclosure", "sec_filing", "cnmv_oir"})
# Tope de eventos por respuesta: acota memoria y tamaño de la respuesta en rangos
# amplios sin cambiar qué cuenta como evento. Se aplica tras ordenar por fecha
# (desempate por id), así que conserva los más recientes de forma determinista;
# con menos eventos que el tope la respuesta no cambia.
TIMELINE_MAX_EVENTS = 500


def _timeline_float(value: Any) -> float | None:
    try:
        out = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    return out if out is not None and out == out and out not in (float("inf"), float("-inf")) else None


def _timeline_day(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def stored_holding(db: Session, company: Company) -> dict[str, Any] | None:
    """Precio medio ponderado y primera compra de la posición del tenant (None si no la tiene)."""
    positions = db.scalars(select(Position).where(Position.company_id == company.id, *tenant_filters(db, Position))).all()
    quantities = [_timeline_float(p.quantity) for p in positions]
    # The purchase date remains useful even when a cost cannot be compared.
    first_buy = current_holding_starts(db, [company.id]).get(company.id)
    if not positions:
        return None
    start = first_buy.isoformat() if first_buy else None
    notice = "Coste medio no comparable: faltan cantidades/costes válidos o las divisas no coinciden. No se ha inferido un tipo de cambio."
    known_quantities = [q for q in quantities if q is not None]
    if len(known_quantities) != len(quantities):
        # Cantidad incompleta: se rechaza, nunca se suma lo que si hay.
        return {"average_cost": None, "first_buy_date": start, "notice": notice}
    quantities = known_quantities
    qty = sum(quantities)
    if qty <= 0:
        return None
    if any(quantity < 0 for quantity in quantities):
        # Largo + corto no tienen un único precio medio comparable con las
        # velas: ponderar con signo puede dar un coste fuera de ambos
        # costes (o explotar si el neto se acerca a cero), mientras Cartera
        # enseña cada fila por separado. Sin línea, con aviso.
        return {"average_cost": None, "first_buy_date": start, "notice": notice}
    from app.services.portfolio_fx_service import currency_key
    from app.valuation.currency import canonical_currency_code

    expected = canonical_currency_code(company.currency)
    active = [(p, quantity) for p, quantity in zip(positions, quantities, strict=True) if quantity != 0]
    # La misma máscara de conciliación IBKR que Cartera/ficha/export: el
    # gráfico leía Position.average_cost crudo y pintaba «Tu precio medio»
    # como hecho en la misma ficha donde Tu posición dice «en revisión» y
    # Cartera lo etiqueta sin verificar (o enseña la estimación del
    # ledger, otra cifra). Coste en revisión = sin línea, con su aviso.
    ibkr_positions = [p for p, _quantity in active if getattr(p, "source", None) == "ibkr_flex"]
    reviews: dict = {}
    if ibkr_positions:
        from app.services.ibkr_cost_reconciliation import (
            UNKNOWN_MESSAGE,
            cost_review_masks,
            reconcile_ibkr_costs,
        )

        reviews = reconcile_ibkr_costs(db, ibkr_positions)
        masked = [reviews[p.id] for p in ibkr_positions if cost_review_masks(reviews.get(p.id))]
        # La misma estimación etiquetada que Cartera/ficha ya enseñan
        # (cost_unverified de mask_cost_under_review): derivada del ledger
        # si existe, o la del extracto almacenado cuando su unidad de
        # divisa sí está verificada. Antes el gráfico solo aceptaba la
        # derivada: con unidad verificada el panel enseñaba «34,32 sin
        # verificar» y el gráfico, en la misma ficha, ningún coste.
        # Sin ninguna de las dos, ausencia honesta con el motivo.
        def _unverified_estimate(p) -> bool:
            review = reviews.get(p.id) or {}
            if (review.get("cost_derived") or {}).get("average_cost"):
                return True
            stored = _timeline_float(p.average_cost)
            return review.get("cost_unit_verified") is True and stored is not None and stored > 0

        if masked and any(
            not _unverified_estimate(p)
            for p in ibkr_positions
            if cost_review_masks(reviews.get(p.id))
        ):
            return {
                "average_cost": None,
                "first_buy_date": start,
                "notice": masked[0].get("message") or UNKNOWN_MESSAGE,
            }
    def _unit_cost(p) -> float | None:
        review = reviews.get(getattr(p, "id", None)) or {}
        derived = review.get("cost_derived") or {}
        if derived.get("average_cost"):
            if currency_key(derived.get("currency")) != currency_key(p.currency):
                return None
            return _timeline_float(derived["average_cost"])
        return _timeline_float(p.average_cost)
    costs = [_unit_cost(p) for p, _quantity in active]
    comparable = bool(expected) and all(
        canonical_currency_code(p.currency) == expected for p, _quantity in active
    )
    if not comparable or any(cost is None or cost <= 0 for cost in costs):
        return {"average_cost": None, "first_buy_date": start, "notice": notice}
    cost = sum(quantity * unit_cost for (_p, quantity), unit_cost in zip(active, costs, strict=True))
    average = _timeline_float(cost / qty)
    if average is None or average <= 0:
        return {"average_cost": None, "first_buy_date": start, "notice": notice}
    from app.services.ibkr_cost_reconciliation import cost_review_masks as _masks

    estimated_from_trades = False
    unverified_statement = False
    for position, _quantity in active:
        review = reviews.get(getattr(position, "id", None))
        # La procedencia debe describir el valor que entró en _unit_cost.
        if ((review or {}).get("cost_derived") or {}).get("average_cost"):
            estimated_from_trades = True
        elif _masks(review):
            unverified_statement = True
    if estimated_from_trades and unverified_statement:
        return {
            "average_cost": round(average, 4),
            "first_buy_date": start,
            "notice": (
                "Precio medio combinado: incluye operaciones importadas "
                "y coste del extracto IBKR sin verificar."
            ),
        }
    if estimated_from_trades:
        return {
            "average_cost": round(average, 4),
            "first_buy_date": start,
            "notice": (
                "Precio medio estimado desde tus operaciones importadas: "
                "el coste del extracto IBKR está en revisión."
            ),
        }
    if unverified_statement:
        # Estimación del extracto almacenado (unidad verificada, importe
        # en revisión): la misma cifra sin verificar del panel, con su
        # aviso, nunca como precio medio confirmado.
        return {
            "average_cost": round(average, 4),
            "first_buy_date": start,
            "notice": (
                "Precio medio sin verificar del extracto IBKR: "
                "el coste está en revisión."
            ),
        }
    return {"average_cost": round(average, 4), "first_buy_date": start}


def stored_timeline_events(db: Session, company: Company, desde: date, hasta: date) -> TimelineEvents:
    """Eventos fechados y con fuente entre ``desde`` y ``hasta`` (ambos incluidos), más recientes primero."""
    from app.services.earnings_dates_service import STALE_AFTER

    now = _utcnow()
    events = TimelineCollector(TIMELINE_MAX_EVENTS)
    ticker = (company.ticker or "").upper()
    for row in db.scalars(
        select(EarningsDate).where(
            func.upper(EarningsDate.ticker) == ticker,
            EarningsDate.event_date >= desde,
            EarningsDate.event_date <= hasta,
        ).order_by(func.coalesce(EarningsDate.confirmed, False).desc()).execution_options(yield_per=128)
    ):
        source = row.source_label or row.source
        if not source:
            continue
        detail = (
            "Fecha confirmada por la fuente" if row.confirmed is True
            else "Fecha estimada por la fuente; puede cambiar" if row.confirmed is False
            else "La fuente no indica si la fecha está confirmada"
        )
        if row.source != "manual" and row.event_date >= now.date():
            fetched = row.fetched_at
            if fetched is None:
                detail += "\nFecha de consulta no disponible; no se puede verificar la vigencia"
            else:
                fetched = fetched.replace(tzinfo=UTC) if fetched.tzinfo is None else fetched.astimezone(UTC)
                if fetched < now - STALE_AFTER:
                    detail += f"\nDato desactualizado: última consulta {fetched.date().isoformat()}; la fecha puede haber cambiado"
        events.append({
            "id": f"earnings-{row.id}",
            "date": row.event_date.isoformat(),
            "kind": "results",
            "title": f"Resultados {row.fiscal_label}" if row.fiscal_label else "Resultados",
            "detail": detail,
            "source": source,
            "source_url": row.source_url,
        })
    dividend_rows = db.scalars(
        select(DividendRecord).where(
            DividendRecord.company_id == company.id,
            DividendRecord.ex_date >= desde,
            DividendRecord.ex_date <= hasta,
            *tenant_filters(db, DividendRecord),
        )
    ).all()
    from app.services.dividend_records import resolve_yahoo_events

    usable, uncertain = resolve_yahoo_events(dividend_rows)
    for row in usable:
        if not row.source:
            continue
        amount = _timeline_float(row.amount)
        events.append({
            "id": f"dividend-{row.id}",
            "date": row.ex_date.isoformat(),
            "kind": "ex_dividend",
            "title": "Ex-dividendo",
            "detail": f"{amount:g} {row.currency} por acción" if amount else None,
            "source": row.source,
            "source_url": None,
        })
    for group in uncertain:
        events.append({
            "id": f"dividend-uncertain-{group.company_id}-{group.ex_date}-{group.currency}",
            "date": group.ex_date.isoformat(),
            "kind": "ex_dividend",
            "title": "Ex-dividendo",
            "detail": "Importe incierto: la fuente guarda varios importes para esta fecha",
            "source": "yahoo_finance",
            "source_url": None,
        })
    start_dt = datetime.combine(desde, datetime.min.time(), tzinfo=UTC)
    end_dt = datetime.combine(hasta + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    for row in db.scalars(
        select(NewsEvent).where(
            NewsEvent.company_id == company.id,
            NewsEvent.date >= start_dt,
            NewsEvent.date < end_dt,
            *tenant_filters(db, NewsEvent),
        ).order_by(NewsEvent.materiality_score.desc().nullslast()).execution_options(yield_per=128)
    ):
        is_filing = bool(row.sec_filing_identity) or row.event_type in TIMELINE_FILING_TYPES
        if not is_filing and (row.materiality_score or 0) < TIMELINE_NEWS_MIN_MATERIALITY:
            continue
        if not row.source or not row.date or not row.title:
            continue
        events.append({
            "id": f"news-{row.id}",
            "date": row.date.date().isoformat(),
            "kind": "filing" if is_filing else "news",
            "title": row.title,
            "detail": row.summary or None,
            "source": row.source,
            "source_url": row.url,
        })
    for row in db.scalars(
        select(InsiderTransaction).where(
            func.upper(InsiderTransaction.issuer_ticker) == ticker, *tenant_filters(db, InsiderTransaction)
        ).execution_options(yield_per=128)
    ):
        value = _timeline_float(transaction_value(row))
        day = _timeline_day(row.tx_date)
        if day is None or not (desde <= day <= hasta):
            continue
        if row.code not in ("P", "S") or row.is_derivative:
            continue
        sec = row.form in {"4", "4/A", "5", "5/A"}
        if sec and (value is None or value < TIMELINE_INSIDER_MIN_VALUE):
            continue
        quality = row.data_quality if isinstance(row.data_quality, dict) else {}
        currency = quality.get("currency")
        if sec:
            source = "SEC"
            detail = f"Operación de {value:,.0f} $ (formulario {row.form})".replace(",", ".")
        else:
            source = {"PDMR": "tracefour", "CA-INSIDER": "Yahoo Finance (no oficial)"}.get(row.form, "Registro insider")
            if row.form == "PDMR":
                detail = "Precio e importe sin verificar; no se usan para calcular flujos (formulario PDMR)"
            elif isinstance(currency, str) and currency.strip() and value is not None and value >= 0:
                detail = f"Operación de {value:,.0f} {currency.strip()} (formulario {row.form})".replace(",", ".")
            else:
                detail = f"Importe no comparable: divisa o importe no informado (formulario {row.form})"
        events.append({
            "id": f"insider-{row.id}",
            "date": day.isoformat(),
            "kind": "insider",
            "title": f"{row.insider or 'Un directivo'} {'compra' if row.code == 'P' else 'vende'} acciones",
            "detail": detail,
            "source": source,
            "source_url": row.source_url,
        })
    # Anotaciones propias (lo que un gráfico genérico no puede pintar): la tesis
    # publicada, el cambio material de supuestos y la decisión guardada, sobre
    # las mismas velas que resultados/noticias. Solo filas del tenant y solo
    # tesis publicadas: un borrador nunca se anota como si fuera la tesis.
    for row in db.scalars(
        select(ThesisVersion).where(
            ThesisVersion.company_id == company.id,
            ThesisVersion.status == "published",
            ThesisVersion.created_at >= start_dt,
            ThesisVersion.created_at < end_dt,
            *tenant_filters(db, ThesisVersion),
        ).execution_options(yield_per=128)
    ):
        summary = (row.executive_summary or "").strip()
        events.append({
            "id": f"thesis-{row.id}",
            "date": row.created_at.date().isoformat(),
            "kind": "thesis",
            "title": f"Tesis publicada v{row.version}",
            "detail": summary[:240] or None,
            "source": "GerarAI · tesis publicada",
            "source_url": None,
        })
    for row in db.scalars(
        select(ThesisChange).where(
            ThesisChange.company_id == company.id,
            ThesisChange.created_at >= start_dt,
            ThesisChange.created_at < end_dt,
            *tenant_filters(db, ThesisChange),
            # La versión de destino manda. No promocionar un borrador ni
            # un análisis sin versión a evento de la tesis publicada.
            select(ThesisVersion.id).where(
                ThesisVersion.id == func.coalesce(ThesisChange.to_version_id, ThesisChange.from_version_id),
                ThesisVersion.company_id == ThesisChange.company_id,
                ThesisVersion.status == "published",
                *tenant_filters(db, ThesisVersion),
            ).exists(),
        ).execution_options(yield_per=128)
    ):
        if not row.requires_review and (row.materiality_score or 0) < 7:
            continue
        metrics = ", ".join(row.affected_metrics or [])
        events.append({
            "id": f"thesis-change-{row.id}",
            "date": row.created_at.date().isoformat(),
            "kind": "thesis",
            "title": "Cambio de tesis por revisar" if row.requires_review else "Cambio material de tesis",
            "detail": (row.summary or "").strip()[:240]
            + (f"\nSupuestos/métricas afectados: {metrics}" if metrics else "")
            or None,
            "source": "GerarAI · tesis viva",
            "source_url": None,
        })
    for row in db.scalars(
        select(DecisionJournalEntry).where(
            DecisionJournalEntry.company_id == company.id,
            DecisionJournalEntry.decision_date >= desde,
            DecisionJournalEntry.decision_date <= hasta,
            *tenant_filters(db, DecisionJournalEntry),
        ).execution_options(yield_per=128)
    ):
        events.append({
            "id": f"decision-{row.id}",
            "date": row.decision_date.isoformat(),
            "kind": "decision",
            "title": f"Decisión guardada: {row.decision}",
            "detail": (row.rationale or "").strip()[:240] or None,
            "source": "GerarAI · diario de decisiones",
            "source_url": None,
        })
    return events.result()

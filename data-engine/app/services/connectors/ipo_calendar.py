"""Calendario publico de salidas a bolsa (IPOs) de NASDAQ.

Mismo patron que ``earnings_calendar``: lectura del calendario publico
(``api.nasdaq.com/api/ipo/calendar``, mensual) sin API key, con cabeceras de
navegador, cliente asincrono inyectable en tests y degradacion a
``status="unavailable"`` en lugar de excepcion. La respuesta declara su
origen: "Source: EDGAR(R) Online".

Cobertura declarada: solo salidas a bolsa en mercados de EE. UU. (NASDAQ,
NYSE...) que NASDAQ publica; el resto de mercados no aparece y la pagina lo
dice. Las fechas de las salidas proximas son las PREVISTAS por la fuente
(``expectedPriceDate``): pueden moverse y aqui no se corrige ni se estima
nada. ``filed`` (solicitudes sin fecha) y ``withdrawn`` (retiradas) no son
eventos de calendario y no se muestran.
"""

from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Any

import httpx

from app.services.connectors.earnings_calendar import RANGE_DEADLINE_S, _get_json

IPO_URL = "https://api.nasdaq.com/api/ipo/calendar"

# Meses consultados por defecto: el actual y el siguiente (las salidas
# proximas del mes en curso ya pueden haber pasado a mitad de mes).
DEFAULT_MONTHS = 2
MAX_MONTHS = 3

SOURCE_NASDAQ_IPO = "Calendario de IPOs de NASDAQ"


def first_of_month(day: date) -> date:
    return date(day.year, day.month, 1)


def add_months(day: date, months: int) -> date:
    """Primer dia del mes `months` meses despues del mes de `day`."""
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def _parse_us_date(value: Any) -> date | None:
    """NASDAQ entrega las fechas del calendario de IPOs como ``MM/DD/YYYY``."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    try:
        month, day, year = text.split("/")
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def normalize_ipo_row(row: dict[str, Any], status: str) -> dict[str, Any]:
    """Normaliza una fila de salida a bolsa (``upcoming`` o ``priced``).

    Todo va tal cual lo trae la fuente: el precio puede ser un rango
    ("15.00-17.00") en las proximas o el precio final en las fijadas; sin
    ticker propuesto o sin fecha el evento se conserva con None (la fuente
    aun no lo publica) y la pagina lo dice.
    """
    symbol = str(row.get("proposedTickerSymbol") or "").strip().upper()
    date_field = "pricedDate" if status == "priced" else "expectedPriceDate"
    day = _parse_us_date(row.get(date_field))
    return {
        "deal_id": row.get("dealID"),
        "symbol": symbol or None,
        "company": row.get("companyName") or None,
        "exchange": row.get("proposedExchange") or None,
        "date": day.isoformat() if day else None,
        "price": str(row.get("proposedSharePrice") or "").strip() or None,
        "shares": row.get("sharesOffered") or None,
        "offer_amount": row.get("dollarValueOfSharesOffered") or None,
        "status": status,
        "source": SOURCE_NASDAQ_IPO,
    }


def _payload_events(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Filas ``priced`` + ``upcoming`` del mes. ``rows: null`` es "sin
    registros" (la API lo declara con codigo 1002), NO un fallo."""
    data = payload.get("data") or {}
    events = [
        normalize_ipo_row(row, "priced")
        for row in (data.get("priced") or {}).get("rows") or []
        if isinstance(row, dict)
    ]
    upcoming = (data.get("upcoming") or {}).get("upcomingTable") or {}
    events.extend(
        normalize_ipo_row(row, "upcoming")
        for row in upcoming.get("rows") or []
        if isinstance(row, dict)
    )
    return _unique_deals(events)


def _unique_deals(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Una operacion en transicion puede salir en varias listas o meses:
    # gana ``priced`` (fecha y precio reales).
    seen: dict[Any, dict[str, Any]] = {}
    # Sin dealID, la fila ``upcoming`` (fecha PREVISTA) y la ``priced`` (fecha
    # real) de la misma salida no comparten fecha y quedaban las dos: la salida
    # ya fijada (p. ej. RACV) seguia en "proximas" con una fecha pasada. Un
    # ``upcoming`` sin dealID con el mismo simbolo y empresa (no vacia) que un
    # ``priced`` es esa misma salida. Sin empresa no hay prueba de identidad:
    # coincidir solo en simbolo no basta. Entre ``upcoming`` no se funde nada.
    priced_names = {
        (e["symbol"], (e["company"] or "").strip().lower())
        for e in events
        if e.get("status") == "priced" and e["symbol"]
    }
    for event in sorted(events, key=lambda e: 0 if e.get("status") == "priced" else 1):
        company = (event["company"] or "").strip().lower()
        if (
            event.get("status") == "upcoming"
            and not event.get("deal_id")
            and event["symbol"]
            and company
            and (event["symbol"], company) in priced_names
        ):
            continue
        key = event.get("deal_id") or (event["symbol"], event["company"], event["date"])
        seen.setdefault(key, event)
    return list(seen.values())


# Cache de proceso por mes (solo en el camino de produccion, sin cliente
# inyectado): /calendar/ipos pedia los dos meses a NASDAQ (~2 s) en CADA carga
# y, si NASDAQ colgaba, esperaba el timeout de 20 s del cliente. Un mes que
# responde vale una hora (las IPOs del mes cambian poco); uno que falla se
# declara no disponible al momento durante un minuto y luego se reintenta.
_MONTH_CACHE_TTL_S = 3600.0
_MONTH_FAILURE_TTL_S = 60.0
# Stale-while-revalidate: un mes bueno caducado (mas de 1 h, menos de 24 h)
# se sirve al momento y se refresca en segundo plano, como los dias de
# earnings. Si el refresco falla se sigue sirviendo la copia buena.
_MONTH_STALE_MAX_S = 24 * 3600.0
_month_cache: dict[date, tuple[float, dict[str, Any]]] = {}
_month_refresh_failed: dict[date, float] = {}
_month_refreshing: dict[tuple[int, date], asyncio.Task[dict[str, Any]]] = {}


def _store_month(first: date, result: dict[str, Any]) -> None:
    now = time.monotonic()
    hit = _month_cache.get(first)
    if result["status"] != "ok" and hit is not None and hit[1]["status"] == "ok" and now - hit[0] < _MONTH_STALE_MAX_S:
        # Refresco fallido: se conserva la copia buena y se frena el reintento.
        _month_refresh_failed[first] = now
        return
    # Datos publicos de NASDAQ, iguales para todos los usuarios: sin clave
    # de tenant. Se podan los meses viejos para que no crezca.
    for key in [k for k, (ts, _) in _month_cache.items() if now - ts >= _MONTH_STALE_MAX_S]:
        _month_cache.pop(key, None)
    _month_cache[first] = (now, result)
    _month_refresh_failed.pop(first, None)


def _refresh_month(first: date) -> None:
    failed_at = _month_refresh_failed.get(first)
    if failed_at is not None and time.monotonic() - failed_at < _MONTH_FAILURE_TTL_S:
        return
    flight = (id(asyncio.get_running_loop()), first)
    if flight in _month_refreshing:
        return
    task = asyncio.ensure_future(_fetch_ipo_month(first, None))
    _month_refreshing[flight] = task

    def _done(t: asyncio.Task[dict[str, Any]]) -> None:
        _month_refreshing.pop(flight, None)
        if not t.cancelled() and t.exception() is None:
            _store_month(first, t.result())

    task.add_done_callback(_done)


def _stale_month(result: dict[str, Any], age: float) -> dict[str, Any]:
    # Copy, never mutate the good cache or reset its original observation time.
    return {
        **result,
        "status": "partial",
        "stale": True,
        "cache_age_seconds": int(age),
        "errors": [*result["errors"], f"{result['month']}: copia guardada hace más de una hora; actualización pendiente o fallida."],
    }


async def fetch_ipo_month(
    month: date,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Salidas a bolsa de un mes, o ``status="unavailable"`` si NASDAQ no responde."""
    first = first_of_month(month)
    if client is None:
        hit = _month_cache.get(first)
        if hit is not None:
            age = time.monotonic() - hit[0]
            if hit[1]["status"] == "ok":
                if age < _MONTH_CACHE_TTL_S:
                    return hit[1]
                if age < _MONTH_STALE_MAX_S:
                    _refresh_month(first)
                    return _stale_month(hit[1], age)
            elif age < _MONTH_FAILURE_TTL_S:
                return hit[1]
        result = await _fetch_ipo_month(first, None)
        _store_month(first, result)
        cached_at, cached = _month_cache[first]
        age = time.monotonic() - cached_at
        return _stale_month(cached, age) if cached["status"] == "ok" and age >= _MONTH_CACHE_TTL_S else cached
    return await _fetch_ipo_month(first, client)


async def _fetch_ipo_month(first: date, client: httpx.AsyncClient | None) -> dict[str, Any]:
    try:
        # Mismo tope que el resto del calendario: nunca los 20 s del cliente.
        payload = await asyncio.wait_for(
            _get_json(IPO_URL, {"date": f"{first.year:04d}-{first.month:02d}"}, client),
            timeout=RANGE_DEADLINE_S,
        )
    except TimeoutError:
        payload = None
    data = payload.get("data") if isinstance(payload, dict) else None
    has_calendar = isinstance(data, dict) and any(section in data for section in ("priced", "upcoming"))
    if has_calendar and isinstance(data, dict):
        for section in ("priced", "upcoming"):
            if section not in data:
                continue
            table = data[section]
            if section == "upcoming" and isinstance(table, dict):
                table = table.get("upcomingTable")
            if not isinstance(table, dict) or "rows" not in table:
                has_calendar = False
                break
            rows = table["rows"]
            if rows is not None and (
                not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
            ):
                has_calendar = False
                break
    if not has_calendar:
        return {
            "status": "unavailable",
            "month": f"{first.year:04d}-{first.month:02d}",
            "events": [],
            "errors": [f"{first.year:04d}-{first.month:02d}: calendario de IPOs no disponible"],
        }
    events = _payload_events(payload)
    return {
        "status": "ok",
        "month": f"{first.year:04d}-{first.month:02d}",
        "events": events,
        "errors": [],
    }


async def fetch_ipo_calendar(
    months: list[date],
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Agrega varios meses en paralelo; los meses que fallan van a ``errors``.

    Misma semantica que el resto del conector: ``unavailable`` solo si
    ningun mes respondio, ``partial`` si fallaron algunos. Los eventos van
    ordenados por fecha (las filas sin fecha de la fuente, al final).
    """
    unique = sorted({first_of_month(m) for m in months})[:MAX_MONTHS]
    if not unique:
        return {"status": "ok", "months": [], "count": 0, "events": [], "errors": [], "stale_months": []}
    per_month = await asyncio.gather(*(fetch_ipo_month(m, client) for m in unique))
    events: list[dict[str, Any]] = []
    errors: list[str] = []
    for result in per_month:
        events.extend(result["events"])
        errors.extend(result["errors"])
    events = _unique_deals(events)
    events.sort(key=lambda e: (e["date"] is None, e["date"] or "", e["company"] or ""))
    answered = sum(1 for r in per_month if r["status"] in {"ok", "partial"})
    if answered == 0:
        status = "unavailable"
    elif answered < len(per_month) or any(r["status"] == "partial" for r in per_month):
        status = "partial"
    else:
        status = "ok"
    return {
        "status": status,
        "months": [r["month"] for r in per_month],
        "stale_months": [r["month"] for r in per_month if r.get("stale")],
        "count": len(events),
        "events": events,
        "errors": errors,
    }

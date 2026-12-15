"""Calendario macro (FOMC + BLS) con fuente y fecha en cada evento.

Solo publicaciones de alto impacto: reuniones FOMC, IPC, empleo, IPP, JOLTS e
indice de costes laborales. Cada fuente degrada por separado (``partial``).
Cache en memoria de 6 h: los calendarios oficiales cambian muy pocas veces.
Si la recarga vence su plazo o falla, se sirve la copia guardada con su
fecha de lectura y la fuente marcada parcial (``stale``): nunca como
lectura fresca y nunca un vacío teniendo la copia fechada. La recarga
sigue en vuelo (shield) y llena la caché para la siguiente visita; las
peticiones concurrentes comparten una sola recarga por fuente.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.connectors import macro_calendar as connector

CACHE_TTL_SECONDS = 6 * 3600
MAX_RANGE_DAYS = 366
# Plazo de espera de la recarga dentro de la petición: el conector espera
# hasta 30 s por fuente y el cliente corta a los 8 s sin reintento
# (lib/actions/macro-calendar.actions.ts). A los 6 s se declara la copia
# fechada o el vacío honesto; la recarga no se cancela.
SOURCE_WAIT_SECONDS = 6.0

# titulo BLS -> (clave, titulo en español)
BLS_RELEASES: dict[str, tuple[str, str]] = {
    "Consumer Price Index": ("cpi", "IPC de EE. UU. (inflación)"),
    "Employment Situation": ("employment", "Informe de empleo de EE. UU."),
    "Producer Price Index": ("ppi", "IPP de EE. UU. (precios al productor)"),
    "Job Openings and Labor Turnover Survey": ("jolts", "JOLTS: ofertas de empleo"),
    "Employment Cost Index": ("eci", "Índice de costes laborales"),
}

_cache: dict[str, tuple[float, list[dict[str, Any]], str]] = {}
_inflight: dict[str, asyncio.Task] = {}


def clear_cache() -> None:
    _cache.clear()
    for task in _inflight.values():
        task.cancel()
    _inflight.clear()


async def _refresh(key: str, loader) -> tuple[list[dict[str, Any]], str]:
    try:
        value = await loader()
        # A cached calendar retains the actual source read time, not the
        # time of each later API request that happens to reuse it.
        fetched_at = datetime.now(UTC).isoformat()
        # Una respuesta vacía (formato cambiado en la fuente) no se guarda
        # ni pisa la copia buena: guardarla dejaba la fuente «no
        # disponible» las 6 h del TTL aunque se recuperara al minuto.
        if value:
            _cache[key] = (time.monotonic(), value, fetched_at)
        return value, fetched_at
    finally:
        if _inflight.get(key) is asyncio.current_task():
            del _inflight[key]


async def _cached(
    key: str, loader, *, use_cache: bool
) -> tuple[list[dict[str, Any]], str, bool]:
    """(filas, fecha de lectura, es copia guardada vencida)."""
    if not use_cache:
        value = await loader()
        return value, datetime.now(UTC).isoformat(), False
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_TTL_SECONDS:
        return hit[1], hit[2], False
    task = _inflight.get(key)
    if task is None or task.done():
        task = asyncio.ensure_future(_refresh(key, loader))
        _inflight[key] = task
    try:
        value, fetched_at = await asyncio.wait_for(
            asyncio.shield(task), SOURCE_WAIT_SECONDS
        )
    except Exception:
        # Plazo vencido o fuente caída: la copia fechada, declarada
        # parcial por quien llama, antes que un vacío. Sin copia, el
        # fallo se propaga y la fuente se declara no disponible.
        if hit and hit[1]:
            return hit[1], hit[2], True
        raise
    if not value and hit and hit[1]:
        return hit[1], hit[2], True
    return value, fetched_at, False


def _fomc_event(raw: dict[str, Any]) -> dict[str, Any]:
    title = "Reunión del FOMC (decisión de tipos)"
    return {
        "kind": "fomc",
        "date": raw["date"],
        "start_date": raw["start_date"],
        "time_et": None,
        "title": title,
        "detail": "Con proyecciones económicas" if raw["projections"] else None,
        "source": "Reserva Federal",
        "source_url": connector.FOMC_URL,
        "label": "OFICIAL",
    }


def _bls_event(raw: dict[str, Any]) -> dict[str, Any] | None:
    release = BLS_RELEASES.get(raw["title"])
    if release is None:
        return None
    kind, title = release
    return {
        "kind": kind,
        "date": raw["date"],
        "start_date": raw["date"],
        "time_et": raw["time_et"],
        "title": title,
        "detail": None,
        "source": "BLS",
        "source_url": connector.BLS_SCHEDULE_URL,
        "label": "OFICIAL",
    }


async def get_macro_events(
    start: date,
    end: date,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Eventos entre ``start`` y ``end`` (ambos incluidos), ordenados por fecha."""
    if start > end:
        raise ValueError('"desde" no puede ser posterior a "hasta"')
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"rango máximo: {MAX_RANGE_DAYS} días")
    agent = get_settings().sec_user_agent
    use_cache = client is None
    sources: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    fetched_at = datetime.now(UTC).isoformat()

    async def run(name: str, url: str, loader, convert) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        try:
            rows, source_fetched_at, stale = await _cached(name, loader, use_cache=use_cache)
        except (httpx.HTTPError, ValueError, TimeoutError):
            return (
                {"name": name, "url": url, "status": "unavailable", "fetched_at": fetched_at,
                 "covered_until": None, "stale": False},
                [],
            )
        converted = [item for item in (convert(row) for row in rows) if item is not None]
        # Una fuente que responde pero ya no tiene eventos (formato cambiado)
        # no es "sin eventos": es no disponible.
        status = "ready" if converted else "unavailable"
        covered_until = max((row["date"] for row in rows), default=None)
        # El calendario oficial solo llega hasta covered_until: si el rango pedido
        # lo supera, no se puede afirmar que no haya mas eventos de esa fuente.
        # La copia guardada vencida tampoco es cobertura completa: parcial,
        # con su fecha de lectura en fetched_at y stale=True.
        if status == "ready" and (
            stale or (covered_until is not None and end.isoformat() > covered_until)
        ):
            status = "partial"
        return (
            {"name": name, "url": url, "status": status, "fetched_at": source_fetched_at,
             "covered_until": covered_until, "stale": bool(stale and converted)},
            converted,
        )

    # Las dos fuentes en PARALELO (antes en serie: 479 ms medidos en el
    # barrido 2026-10-31 con cache fria por worker). El orden del contrato
    # (FOMC primero, BLS segundo) se conserva al ensamblar, no por llegada.
    results = await asyncio.gather(
        run("Reserva Federal (FOMC)", connector.FOMC_URL,
            lambda: connector.fetch_fomc(agent, client), _fomc_event),
        run("BLS", connector.BLS_SCHEDULE_URL,
            lambda: connector.fetch_bls(agent, client), _bls_event),
    )
    for source, converted in results:
        sources.append(source)
        events.extend(converted)

    low, high = start.isoformat(), end.isoformat()
    inside = sorted(
        (e for e in events if low <= e["date"] <= high),
        key=lambda e: (e["date"], e["time_et"] or "", e["kind"]),
    )
    usable = [s for s in sources if s["status"] != "unavailable"]
    status = ("ready" if all(s["status"] == "ready" for s in sources)
              else ("partial" if usable else "unavailable"))
    return {"status": status, "from": low, "to": high, "total": len(inside),
            "events": inside, "sources": sources}

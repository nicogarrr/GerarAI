"""Public BLS contributions to national CPI-U change, in percentage points."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.services.bls_macro_service import atribucion, period_text
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.bls import BlsClient, BlsError
from app.services.connectors.bls_cpi_effects import (
    BASE_URL,
    BlsCpiEffectsClient,
    CpiEffectsError,
    file_url,
    parse_period,
)

SOURCE = "U.S. Bureau of Labor Statistics, CPI-U, U.S. city average"
NOTE = "Efectos oficiales en puntos porcentuales. Alojamiento forma parte del IPC subyacente; no se suman estas filas."
ET = ZoneInfo("America/New_York")
CACHE_TTL = 3600  # Política declarada, no retraso.
_cache: tuple[date, float, dict] | None = None
# Coalescing de peticiones en vuelo (mismo patrón que analyst_history_service):
# una ráfaga concurrente comparte un único intento upstream; los fallos llegan
# como unavailable a todos los waiters y nunca se cachean.
_inflight: dict[tuple[asyncio.AbstractEventLoop, date], asyncio.Task] = {}
# Generación de invalidación: una tarea creada antes de clear_cache no escribe
# su resultado en caché, y su callback solo retira su propia entrada.
_generation = 0


def clear_cache() -> None:
    global _cache, _generation
    _cache = None
    _generation += 1
    _inflight.clear()


async def get_cpi_effects(
    bls: BlsClient | None = None,
    effects: BlsCpiEffectsClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict:
    today = today or datetime.now(ET).date()
    if _cache and _cache[0] == today and 0 <= monotonic() - _cache[1] < CACHE_TTL:
        return _cache[2]
    flight_key = (asyncio.get_running_loop(), today)
    task = _inflight.get(flight_key)
    if task is None:
        task = asyncio.ensure_future(_fetch_cpi_effects(bls, effects, today, monotonic, _generation))
        _inflight[flight_key] = task

        def _drop(_done: asyncio.Task, key: tuple[asyncio.AbstractEventLoop, date] = flight_key, own: asyncio.Task = task) -> None:
            if _inflight.get(key) is own:
                _inflight.pop(key, None)

        task.add_done_callback(_drop)
    return await asyncio.shield(task)


async def _fetch_cpi_effects(
    bls: BlsClient | None,
    effects: BlsCpiEffectsClient | None,
    today: date,
    monotonic: Callable[[], float],
    generation: int,
) -> dict:
    global _cache
    envelope = {"fuente": SOURCE, "fuente_url": BASE_URL, "atribucion": atribucion(today).replace("API pública", "tablas oficiales 6 y 7 y API pública"), "nota": NOTE}
    try:
        series = await (bls or BlsClient()).series(["CUUR0000SA0"], today.year - 1, today.year)
        published = max((parse_period(p.period) for p in series.get("CUUR0000SA0", []) if p.value is not None), default=None)
        if published is None or published >= today.replace(day=1):
            raise CpiEffectsError("el periodo publicado no ha concluido")
    except (BlsError, UpstreamRateLimited, CpiEffectsError, ValueError):
        return {**envelope, "status": "unavailable", "periodo": None, "stale": None, "tables": [],
                "aviso": "No se puede confirmar el último mes de IPC publicado por el BLS."}
    effects = effects or BlsCpiEffectsClient()

    async def get_table(table: int) -> dict:
        base = {"tabla": table, "horizonte_meses": 1 if table == 6 else 12,
                "ajuste_estacional": table == 6, "fuente_url": file_url(published, table), "unidad": "pp"}
        try:
            result = await effects.for_period(published, table)
        except CpiEffectsError:
            return {**base, "status": "unavailable", "efectos_pp": {}, "aviso": "Tabla oficial no verificable."}
        shown = sum(v is not None for v in result.values())
        return {**base, "status": "ok" if shown == len(result) else "partial" if shown else "unavailable",
                "efectos_pp": {k: str(v) if v is not None else None for k, v in result.items()}, "aviso": None}

    tables = await asyncio.gather(get_table(6), get_table(7))
    states = [t["status"] for t in tables]
    status = "ok" if states == ["ok", "ok"] else "unavailable" if states == ["unavailable", "unavailable"] else "partial"
    iso = published.strftime("%Y-%m")
    old = (today.year - published.year) * 12 + today.month - published.month > 2
    notes = []
    if status == "partial":
        notes.append("Cobertura parcial: solo se muestran los efectos verificados en las tablas del BLS.")
    elif status == "unavailable":
        notes.append("Ninguna tabla de efectos del BLS está disponible con cifras verificables.")
    if old:
        notes.append("El último periodo verificable está desfasado.")
    result = {**envelope, "status": "desfasado" if status == "ok" and old else status, "periodo": iso,
              "periodo_texto": period_text(iso), "stale": old, "tables": tables,
              "aviso": " ".join(notes) or None}
    if status == "ok" and generation == _generation:
        _cache = (today, monotonic(), result)
    return result

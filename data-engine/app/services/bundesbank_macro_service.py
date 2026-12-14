"""Rendimiento del Bund a 10 anos segun el Deutsche Bundesbank (BBSIS).

Serie propia del Bundesbank (estructura temporal de valores federales,
cupon anual, vencimiento residual 10 anos), reutilizable gratis citando la
fuente y sin modificarla. Datos de terceros de la misma API (p. ej. el IPC
de Destatis) quedan fuera: el reuso libre del ESCB no los cubre. Sin dato
o dato viejo: aviso, nunca relleno ni cero inferido.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.bundesbank_sdmx import (
    BundesbankClient,
    BundesbankError,
    BundesbankObservation,
)

FUENTE = "Deutsche Bundesbank"
FUENTE_URL = "https://www.bundesbank.de/en/statistics/time-series-databases"
ATRIBUCION = "Source: Deutsche Bundesbank"
REGISTRY_ID = "bundesbank"
# Serie diaria en dias habiles; medido el 2026-12-14 el ultimo periodo era
# 2026-12-11 (3 dias). 14 dias cubre festivos sin dar por vigente un paro.
MAX_AGE_DAYS = 14
CACHE_TTL_SECONDS = 6 * 3600
_cache: dict[str, tuple[float, list[BundesbankObservation], str]] = {}


def clear_cache() -> None:
    _cache.clear()


def build_indicator(observations: list[BundesbankObservation], today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "bund_10a_bundesbank",
        "nombre": "Rendimiento del Bund a 10 años (estructura temporal, Bundesbank)",
        "unidad": "%",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": "BBSIS",
        "geo": "DE",
        "valor": None,
        "periodo": None,
    }
    usable = [o for o in observations if o.period <= today.isoformat()]
    if not usable:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El Bundesbank no publica valor vigente para esta serie. No se muestra ninguna cifra.",
        }
    last = usable[-1]
    try:
        observed = date.fromisoformat(last.period)
    except ValueError:
        return {**base, "estado": "desfasado", "aviso": f"Dato desfasado: no se reconoce el periodo {last.period}."}
    estado = "ok"
    aviso = None
    if (today - observed).days > MAX_AGE_DAYS:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último periodo publicado es {last.period}."
    return {**base, "valor": last.value, "periodo": last.period, "estado": estado, "aviso": aviso}


def _unavailable() -> dict[str, Any]:
    return {
        "id": "bund_10a_bundesbank",
        "nombre": "Rendimiento del Bund a 10 años (estructura temporal, Bundesbank)",
        "unidad": "%",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": "BBSIS",
        "geo": "DE",
        "valor": None,
        "periodo": None,
        "estado": "no_disponible",
        "aviso": "El Bundesbank no responde ahora mismo. No se muestra ninguna cifra.",
    }


async def get_bundesbank_indicators(
    client: BundesbankClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    client = client or BundesbankClient()
    today = today or local_today()
    hit = _cache.get(REGISTRY_ID)
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        indicator = {**build_indicator(hit[1], today), "consultado_en": hit[2]}
    else:
        try:
            obs = await client.bund_10y()
        except (BundesbankError, UpstreamRateLimited):
            indicator = _unavailable()
        else:
            fetched_at = datetime.now(UTC).isoformat()
            _cache[REGISTRY_ID] = (monotonic(), obs, fetched_at)
            indicator = {**build_indicator(obs, today), "consultado_en": fetched_at}
    status = "ok" if indicator["estado"] == "ok" else ("unavailable" if indicator["valor"] is None else "partial")
    return {"status": status, "atribucion": ATRIBUCION, "indicators": [indicator]}

"""Tipo oficial del Reino Unido (Bank Rate) segun el Bank of England.

Fuente primaria del tipo que el BIS republica con retraso: aqui sale de la
Database del propio Banco (serie IUDBEDR, diaria). Licencia OGL v3.0
citando la fuente; no se sirven series de terceros excluidas de la OGL ni
SONIA (atribucion propia). Sin dato o dato viejo: aviso, nunca relleno.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.boe_iadb import BoeClient, BoeError, BoeObservation

FUENTE = "Bank of England"
FUENTE_URL = "https://www.bankofengland.co.uk/boeapps/database/"
ATRIBUCION = (
    "Contains public sector information licensed under the Open Government "
    "Licence v3.0. Source: Bank of England Database."
)
REGISTRY_ID = "boe"
# Serie diaria en dias habiles; medido el 2026-12-14 el ultimo periodo era
# 2026-12-11 (3 dias). 14 dias cubre festivos sin dar por vigente un paro.
MAX_AGE_DAYS = 14
CACHE_TTL_SECONDS = 6 * 3600
_cache: dict[str, tuple[float, list[BoeObservation], str]] = {}


def clear_cache() -> None:
    _cache.clear()


def build_indicator(observations: list[BoeObservation], today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "tipo_oficial_reino_unido_boe",
        "nombre": "Tipo oficial del Reino Unido (Bank Rate, Bank of England)",
        "unidad": "%",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": "IUDBEDR",
        "geo": "GB",
        "valor": None,
        "periodo": None,
    }
    usable = [o for o in observations if o.period <= today.isoformat()]
    if not usable:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El Bank of England no publica valor vigente para esta serie. No se muestra ninguna cifra.",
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
        "id": "tipo_oficial_reino_unido_boe",
        "nombre": "Tipo oficial del Reino Unido (Bank Rate, Bank of England)",
        "unidad": "%",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": "IUDBEDR",
        "geo": "GB",
        "valor": None,
        "periodo": None,
        "estado": "no_disponible",
        "aviso": "El Bank of England no responde ahora mismo. No se muestra ninguna cifra.",
    }


async def get_boe_indicators(
    client: BoeClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    client = client or BoeClient()
    today = today or local_today()
    hit = _cache.get(REGISTRY_ID)
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        indicator = {**build_indicator(hit[1], today), "consultado_en": hit[2]}
    else:
        try:
            obs = await client.bank_rate(today)
        except (BoeError, UpstreamRateLimited):
            indicator = _unavailable()
        else:
            fetched_at = datetime.now(UTC).isoformat()
            _cache[REGISTRY_ID] = (monotonic(), obs, fetched_at)
            indicator = {**build_indicator(obs, today), "consultado_en": fetched_at}
    status = "ok" if indicator["estado"] == "ok" else ("unavailable" if indicator["valor"] is None else "partial")
    return {"status": status, "atribucion": ATRIBUCION, "indicators": [indicator]}

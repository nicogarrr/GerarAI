"""Tipos oficiales de bancos centrales segun el BIS (WS_CBPOL, diario).

Contraste global del tipo del BCE y cobertura de EE. UU./Reino Unido sin
mezclar definiciones: para la zona euro el BIS usa desde el 2024-09-18 la
facilidad de deposito (antes el MRO), asi que su cifra XM NO es el tipo
principal de financiacion del BCE y el nombre lo declara. Para EE. UU. es
el punto medio del objetivo de la Fed (desde 1985, segun la propia serie).

Licencia [leida 2026-12-14, https://data.bis.org/help/legal]: uso sin
restriccion citando al BIS, sin sugerir respaldo y sin cargo adicional a
los usuarios en un producto comercial. Por esa clausula el panel de
Mercados lo sirve tras flag propio apagado por defecto; el Cerebro lo lee
en vivo citando fuente y periodo. Sin dato o dato viejo: aviso, nunca
relleno ni cero inferido.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.bis_sdmx import BisClient, BisError, BisObservation

FUENTE = "BIS"
FUENTE_URL = "https://data.bis.org/topics/CBPOL"
LICENCIA = (
    "Terminos del BIS (data.bis.org/help/legal): uso sin restriccion citando "
    "al BIS como fuente, sin sugerir respaldo y sin cargo adicional a los "
    "usuarios en un producto comercial."
)
REGISTRY_ID = "bis"
# Umbral de desfase DECLARADO (no medido): serie diaria de fin de periodo;
# medido el 2026-12-14 el ultimo periodo era 2026-12-08 (6 dias). 14 dias
# cubre ese retraso mas festivos sin presentar como vigente un dato parado.
MAX_AGE_DAYS = 14
CACHE_TTL_SECONDS = 6 * 3600
_cache: dict[str, tuple[float, list[BisObservation], str]] = {}


def clear_cache() -> None:
    _cache.clear()


@dataclass(frozen=True)
class BisSpec:
    id: str
    nombre: str
    ref_area: str


SPECS = (
    BisSpec("tipo_oficial_eeuu_bis", "Tipo oficial de EE. UU. (punto medio del objetivo de la Fed, BIS)", "US"),
    BisSpec("tipo_oficial_reino_unido_bis", "Tipo oficial del Reino Unido (BIS)", "GB"),
    BisSpec(
        "tipo_oficial_zona_euro_bis",
        "Tipo oficial de la zona euro segun el BIS (facilidad de deposito desde 2024-09-18, no el MRO)",
        "XM",
    ),
)


def build_indicator(spec: BisSpec, observations: list[BisObservation], today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": "%",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": "WS_CBPOL",
        "geo": spec.ref_area,
        "valor": None,
        "periodo": None,
    }
    usable = [o for o in observations if o.period <= today.isoformat()]
    if not usable:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El BIS no publica valor vigente para esta serie. No se muestra ninguna cifra.",
        }
    last = usable[-1]
    try:
        observed = date.fromisoformat(last.period)
    except ValueError:
        return {
            **base,
            "estado": "desfasado",
            "aviso": f"Dato desfasado: no se reconoce el periodo {last.period}.",
        }
    estado = "ok"
    aviso = None
    if (today - observed).days > MAX_AGE_DAYS:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último periodo publicado es {last.period}."
    return {**base, "valor": last.value, "periodo": last.period, "estado": estado, "aviso": aviso}


def _unavailable(spec: BisSpec) -> dict[str, Any]:
    return {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": "%",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": "WS_CBPOL",
        "geo": spec.ref_area,
        "valor": None,
        "periodo": None,
        "estado": "no_disponible",
        "aviso": "El BIS no responde ahora mismo. No se muestra ninguna cifra.",
    }


async def get_bis_indicators(
    client: BisClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    client = client or BisClient()
    today = today or local_today()

    async def one(spec: BisSpec) -> dict[str, Any]:
        hit = _cache.get(spec.id)
        if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
            return {**build_indicator(spec, hit[1], today), "consultado_en": hit[2]}
        try:
            obs = await client.policy_rates(spec.ref_area)
        except (BisError, UpstreamRateLimited):
            return _unavailable(spec)
        fetched_at = datetime.now(UTC).isoformat()
        _cache[spec.id] = (monotonic(), obs, fetched_at)
        return {**build_indicator(spec, obs, today), "consultado_en": fetched_at}

    indicators = list(await asyncio.gather(*(one(s) for s in SPECS)))
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = (
        "ok" if all(i["estado"] == "ok" for i in indicators) else ("unavailable" if shown == 0 else "partial")
    )
    return {"status": status, "atribucion": "Source: Bank for International Settlements (BIS)", "indicators": indicators}

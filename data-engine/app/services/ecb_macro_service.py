"""Tipos y curva del BCE: facilidad de deposito, subastas principales, Euribor 3M y bono AAA a 10 anos.

La facilidad de deposito (DFR) es el tipo de referencia principal del BCE
para guiar la orientacion monetaria; mostrar solo el MRO dejaba fuera el
tipo que el mercado sigue. Su clave FM es la misma ya verificada en
``brain_policy_rates_tool``.

Cada cifra lleva fuente (BCE), periodo y estado. Sin dato o dato viejo: aviso en
espanol, nunca relleno. Umbrales de desfase DECLARADOS (no medidos).
"""

from __future__ import annotations

import asyncio
import calendar
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.ecb_data import EcbDataClient, EcbDataError, EcbObservation

FUENTE = "BCE"
FUENTE_URL = "https://data.ecb.europa.eu/data/datasets/{flow}"
MAX_AGE_DAYS_DAILY = (
    7  # curva diaria: publica con ~1 dia habil de retraso; 7 cubre fines de semana y festivos
)
# Cache corta DECLARADA (no medida): la curva es diaria y las otras series mas lentas; solo se cachean respuestas buenas.
CACHE_TTL_SECONDS = 6 * 3600
_cache: dict[str, tuple[float, list[EcbObservation], str]] = {}


def clear_cache() -> None:
    _cache.clear()


MAX_AGE_DAYS_MONTHLY = 62  # media mensual del Euribor, ya cerrada a final de mes


@dataclass(frozen=True)
class EcbSpec:
    id: str
    nombre: str
    unidad: str
    flow: str
    key: str
    tipo: str  # "diaria", "mensual" o "cambio" (serie que solo registra la fecha de cada cambio)


SPECS = (
    EcbSpec(
        "tipo_bce_dfr",
        "Tipo de la facilidad de depósito",
        "%",
        "FM",
        "B.U2.EUR.4F.KR.DFR.LEV",
        "cambio",
    ),
    EcbSpec(
        "tipo_bce_mro",
        "Tipo de las operaciones principales de financiación",
        "%",
        "FM",
        "B.U2.EUR.4F.KR.MRR_FR.LEV",
        "cambio",
    ),
    EcbSpec(
        "euribor_3m",
        "Euribor a 3 meses (media mensual)",
        "%",
        "FM",
        "M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA",
        "mensual",
    ),
    EcbSpec(
        "bono_aaa_10a",
        "Rendimiento del bono soberano AAA del euro a 10 años",
        "%",
        "YC",
        "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y",
        "diaria",
    ),
)


def _end_of(period: str) -> date | None:
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
            return date.fromisoformat(period)
        m = re.fullmatch(r"(\d{4})-(\d{2})", period)
        if m:
            y, mo = int(m.group(1)), int(m.group(2))
            return date(y, mo, calendar.monthrange(y, mo)[1])
    except ValueError:
        return None
    return None


def build_indicator(spec: EcbSpec, observations: list[EcbObservation], today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL.format(flow=spec.flow),
        "tipo": spec.tipo,
        "valor": None,
        "periodo": None,
    }
    if spec.tipo == "cambio":
        # El BCE puede publicar por adelantado el nuevo tipo. El periodo de
        # estas series es la fecha efectiva, no la fecha del anuncio.
        observations = [
            item
            for item in observations
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", item.period)
            and (effective := _end_of(item.period)) is not None
            and effective <= today
        ]
    if not observations:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El BCE no publica valor para esta serie. No se muestra ninguna cifra.",
        }
    last = observations[-1]
    end = _end_of(last.period)
    estado = "ok"
    aviso = None
    if end is None:
        estado, aviso = "desfasado", f"Dato desfasado: no se reconoce el periodo {last.period}."
    elif end > today:
        estado, aviso = "desfasado", f"Dato con fecha futura ({last.period}): no es fiable."
    elif spec.tipo != "cambio":
        limit = MAX_AGE_DAYS_DAILY if spec.tipo == "diaria" else MAX_AGE_DAYS_MONTHLY
        if (today - end).days > limit:
            estado, aviso = "desfasado", f"Dato desfasado: el último periodo publicado es {last.period}."
    return {**base, "valor": last.value, "periodo": last.period, "estado": estado, "aviso": aviso}


def _unavailable(spec: EcbSpec) -> dict[str, Any]:
    return {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL.format(flow=spec.flow),
        "tipo": spec.tipo,
        "valor": None,
        "periodo": None,
        "estado": "no_disponible",
        "aviso": "El BCE no responde ahora mismo. No se muestra ninguna cifra.",
    }


async def get_ecb_indicators(
    client: EcbDataClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    *,
    mro_only: bool = False,
) -> dict[str, Any]:
    client = client or EcbDataClient()
    today = today or local_today()

    async def one(spec: EcbSpec) -> dict[str, Any]:
        hit = _cache.get(spec.id)
        if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
            item = build_indicator(spec, hit[1], today)
            return {**item, "consultado_en": hit[2]} if mro_only else item
        try:
            obs = await client.last(spec.flow, spec.key)
        except (EcbDataError, UpstreamRateLimited):
            return _unavailable(spec)
        fetched_at = datetime.now(UTC).isoformat()
        _cache[spec.id] = (monotonic(), obs, fetched_at)
        item = build_indicator(spec, obs, today)
        return {**item, "consultado_en": fetched_at} if mro_only else item

    specs = tuple(s for s in SPECS if s.id == "tipo_bce_mro") if mro_only else SPECS
    indicators = list(await asyncio.gather(*(one(s) for s in specs)))
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = (
        "ok" if all(i["estado"] == "ok" for i in indicators) else ("unavailable" if shown == 0 else "partial")
    )
    return {"status": status, "indicators": indicators}

"""Deuda publica bruta (% del PIB) del FMI WEO via DBnomics, serie verificada.

DBnomics es un espejo: la licencia que manda es la del proveedor original.
Serie verificada una a una (2026-12-14): IMF/WEO GGXWDG_NGDP (deuda bruta
de las administraciones publicas, % del PIB) para ESP y DEU. Ninguna otra
serie de DBnomics se sirve sin verificarla igual.

Terminos del FMI [leidos 2026-12-14, imf.org/en/About/copyright-and-terms,
seccion "The Use of IMF Data", vigente desde 2024-10-11]: los datos
estadisticos publicados (incluida la base WEO) se pueden descargar, copiar,
publicar y distribuir citando "Source: International Monetary Fund,
<database>, <link>", sin alterar su exactitud; el reuso comercial pide
permiso previo (copyright@imf.org). Por eso el panel de Mercados lo sirve
tras flag propio apagado por defecto; el Cerebro lo lee en vivo con cita.

Trampa WEO: la serie incluye estimacion del ano en curso y proyecciones a
5 anos. Solo se muestra el ultimo ano CERRADO (periodo < ano actual):
nunca una proyeccion como si fuera dato observado.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.dbnomics import DbnomicsClient, DbnomicsError, DbnomicsSeries

FUENTE = "FMI (WEO) vía DBnomics"
FUENTE_URL = "https://db.nomics.world/IMF/WEO:latest"
LICENCIA = (
    "Terminos del FMI (imf.org/en/About/copyright-and-terms, datos "
    "estadisticos): reuso con cita 'Source: International Monetary Fund, "
    "World Economic Outlook Database'; el reuso comercial pide permiso "
    "previo. DBnomics es solo el espejo de lectura."
)
REGISTRY_ID = "dbnomics"
PROVIDER = "IMF"
DATASET = "WEO:latest"
# Umbral de desfase DECLARADO (no medido): WEO sale en abril y octubre y el
# ultimo ano cerrado es el anterior; si el ultimo cerrado tiene mas de 2
# anos, el espejo o la serie estan parados.
MAX_AGE_YEARS = 2
CACHE_TTL_SECONDS = 24 * 3600
_cache: dict[str, tuple[float, DbnomicsSeries, str]] = {}


def clear_cache() -> None:
    _cache.clear()


@dataclass(frozen=True)
class DbnomicsSpec:
    id: str
    nombre: str
    geo: str
    series_code: str


SPECS = (
    DbnomicsSpec(
        "deuda_publica_espana_fmi",
        "Deuda pública bruta de España, último año cerrado (FMI WEO)",
        "ESP",
        "ESP.GGXWDG_NGDP",
    ),
    DbnomicsSpec(
        "deuda_publica_alemania_fmi",
        "Deuda pública bruta de Alemania, último año cerrado (FMI WEO)",
        "DEU",
        "DEU.GGXWDG_NGDP",
    ),
)


def _closed_year_observation(series: DbnomicsSeries, today: date) -> tuple[int, float] | None:
    """Ultimo ano cerrado: la estimacion del ano en curso y las proyecciones
    WEO quedan fuera aunque la serie las traiga."""
    best: tuple[int, float] | None = None
    for obs in series.observations:
        if not re.fullmatch(r"\d{4}", obs.period):
            continue
        year = int(obs.period)
        if year < today.year and (best is None or year > best[0]):
            best = (year, obs.value)
    return best


def build_indicator(spec: DbnomicsSpec, series: DbnomicsSeries, today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": "% del PIB",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": series.dataset_code,
        "geo": spec.geo,
        "valor": None,
        "periodo": None,
    }
    closed = _closed_year_observation(series, today)
    if closed is None:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El FMI no publica un año cerrado para esta serie. No se muestra ninguna cifra.",
        }
    year, value = closed
    estado = "ok"
    aviso = None
    if today.year - year > MAX_AGE_YEARS:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último año cerrado publicado es {year}."
    return {**base, "valor": value, "periodo": str(year), "estado": estado, "aviso": aviso}


def _unavailable(spec: DbnomicsSpec) -> dict[str, Any]:
    return {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": "% del PIB",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "dataset": "WEO",
        "geo": spec.geo,
        "valor": None,
        "periodo": None,
        "estado": "no_disponible",
        "aviso": "DBnomics no responde ahora mismo. No se muestra ninguna cifra.",
    }


async def get_dbnomics_indicators(
    client: DbnomicsClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    client = client or DbnomicsClient()
    today = today or local_today()

    async def one(spec: DbnomicsSpec) -> dict[str, Any]:
        hit = _cache.get(spec.id)
        if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
            return {**build_indicator(spec, hit[1], today), "consultado_en": hit[2]}
        try:
            series = await client.series(PROVIDER, DATASET, spec.series_code)
        except (DbnomicsError, UpstreamRateLimited):
            return _unavailable(spec)
        fetched_at = datetime.now(UTC).isoformat()
        _cache[spec.id] = (monotonic(), series, fetched_at)
        return {**build_indicator(spec, series, today), "consultado_en": fetched_at}

    indicators = list(await asyncio.gather(*(one(s) for s in SPECS)))
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = (
        "ok" if all(i["estado"] == "ok" for i in indicators) else ("unavailable" if shown == 0 else "partial")
    )
    return {
        "status": status,
        "atribucion": (
            "Source: International Monetary Fund, World Economic Outlook Database, "
            "https://data.imf.org/en/datasets/IMF.RES:WEO (leído vía DBnomics)"
        ),
        "indicators": indicators,
    }

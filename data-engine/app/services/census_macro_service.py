"""Poblacion, ingresos y vivienda de EE. UU. desde el Census (ACS 1-year).

Regla de veracidad: cada cifra lleva su fuente (US Census Bureau), su periodo
(ano de la estimacion ACS) y la fecha de modificacion del dataset segun el
catalogo de la API. La ACS marca lo ausente con null o "-666666666": ausente =
None, nunca 0. Sin clave (CENSUS_API_KEY) o con la API caida, se avisa y no se
muestra ninguna cifra.

Obligacion de licencia [leida 2026-12-08,
https://www.census.gov/data/developers/about/terms-of-service.html]: la UI
muestra verbatim "This product uses the Census Bureau Data API but is not
endorsed or certified by the Census Bureau."
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.census_acs import AcsRow, CensusClient, CensusError

FUENTE = "US Census Bureau"
FUENTE_URL = "https://data.census.gov/"
LICENCIA = (
    "Datos publicos del Gobierno de EE. UU. Terminos de la API: la UI muestra "
    '"This product uses the Census Bureau Data API but is not endorsed or '
    'certified by the Census Bureau."'
)
DISCLAIMER_EN = (
    "This product uses the Census Bureau Data API but is not endorsed "
    "or certified by the Census Bureau."
)
REGISTRY_ID = "census"
ENV_KEY = "CENSUS_API_KEY"
# Ultimo vintage con datos, medido 2026-12-08 (ACS 1-year 2025; 2026 aun no existe).
ACS_YEAR = "2025"
# Umbral DECLARADO (no medido): la ACS 1-year de un ano se publica en septiembre
# del ano siguiente; 560 dias cubren ese ciclo con holgura.
MAX_AGE_DAYS_ANNUAL = 560
# Cache DECLARADA (no medida): el vintage no cambia una vez publicado.
CACHE_TTL_SECONDS = 24 * 3600
_cache: dict[str, tuple[float, Any]] = {}


def clear_cache() -> None:
    _cache.clear()


@dataclass(frozen=True)
class IndicatorSpec:
    id: str
    nombre: str
    unidad: str
    variable: str


SPECS = (
    IndicatorSpec(
        id="poblacion_usa",
        nombre="Población de EE. UU.",
        unidad="personas (estimación ACS 1 año)",
        variable="B01003_001E",
    ),
    IndicatorSpec(
        id="ingreso_mediano_hogar_usa",
        nombre="Ingreso mediano por hogar en EE. UU.",
        unidad="dólares al año (mediana de hogares)",
        variable="B19013_001E",
    ),
    IndicatorSpec(
        id="valor_mediano_vivienda_usa",
        nombre="Valor mediano de la vivienda en EE. UU.",
        unidad="dólares (mediana, vivienda en propiedad)",
        variable="B25077_001E",
    ),
)


def build_indicator(
    spec: IndicatorSpec, row: AcsRow, modified: str | None, today: date
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": "Estados Unidos",
        "actualizado": modified,
        "valor": None,
        "periodo": row.year,
        "periodo_texto": f"Año {row.year}",
        "aviso": None,
    }
    value = row.values.get(spec.variable)
    if value is None:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El Census no publica valor para esta variable en este año. No se muestra ninguna cifra.",
        }
    estado = "ok"
    aviso = None
    if (today - date(int(row.year), 12, 31)).days > MAX_AGE_DAYS_ANNUAL:
        estado = "desfasado"
        aviso = f"Dato desfasado: la última estimación ACS publicada es la de {row.year}."
    return {**base, "valor": value, "estado": estado, "aviso": aviso}


def _unavailable(spec: IndicatorSpec, reason: str) -> dict[str, Any]:
    return {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": None,
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "estado": "no_disponible",
        "aviso": reason,
    }


async def get_census_indicators(
    client: CensusClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    if client is None:
        api_key = os.environ.get(ENV_KEY)
        if not api_key:
            return {
                "status": "unavailable",
                "reason_code": "source_not_configured",
                "disclaimer": DISCLAIMER_EN,
                "indicators": [
                    _unavailable(
                        spec, "Sin clave del Census configurada en el servidor. No se muestra ninguna cifra."
                    )
                    for spec in SPECS
                ],
            }
        client = CensusClient(api_key=api_key)

    hit = _cache.get("row")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        row, modified = hit[1]
    else:
        variables = tuple(spec.variable for spec in SPECS)
        try:
            row = await client.acs(ACS_YEAR, variables)
        except (CensusError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "disclaimer": DISCLAIMER_EN,
                "indicators": [
                    _unavailable(spec, "El Census no responde ahora mismo. No se muestra ninguna cifra.")
                    for spec in SPECS
                ],
            }
        modified = await client.dataset_modified(ACS_YEAR)
        _cache["row"] = (monotonic(), (row, modified))

    indicators = [build_indicator(spec, row, modified, today) for spec in SPECS]
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = (
        "ok"
        if shown == len(indicators) and all(i["estado"] == "ok" for i in indicators)
        else ("unavailable" if shown == 0 else "partial")
    )
    return {"status": status, "disclaimer": DISCLAIMER_EN, "indicators": indicators}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes macro (macro_source_registry)."""
    fechas = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    revisadas = [i["actualizado"] for i in result["indicators"] if i.get("actualizado")]
    return {
        "id": REGISTRY_ID,
        "nombre": "US Census ACS (población, ingresos y vivienda de EE. UU.)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(fechas) if fechas else None,
        "actualizado": max(revisadas) if revisadas else None,
        "estado": result["status"],
    }

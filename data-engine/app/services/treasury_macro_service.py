"""Curva de tipos del Tesoro de EE. UU. (CSV oficial diario del Treasury).

Regla de veracidad: cada tipo lleva su fuente (US Department of the Treasury),
su fecha (dia de la curva publicada) y se muestra sin redondear. Una celda
vacia en el CSV es dato ausente (None, nunca 0). Si el CSV no responde, se
avisa y no se muestra ninguna cifra.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.treasury_csv import TreasuryClient, TreasuryError, YieldCurveRow

FUENTE = "US Department of the Treasury"
FUENTE_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve"
LICENCIA = (
    "Datos públicos del Gobierno de EE. UU.: uso libre, también comercial, sin "
    "restricción (documentación de Fiscal Data, fiscaldata.treasury.gov/api-documentation)."
)
REGISTRY_ID = "treasury"
# Umbral DECLARADO (no medido): la curva se publica cada dia laborable; 7 dias
# cubren un fin de semana largo con festivo.
MAX_AGE_DAYS_DAILY = 7
# Cache DECLARADA (no medida): publicacion diaria; 1 hora esta muy por debajo.
CACHE_TTL_SECONDS = 3600
_cache: dict[str, tuple[float, Any]] = {}

TENORS = ("3 Mo", "2 Yr", "10 Yr", "30 Yr")


def clear_cache() -> None:
    _cache.clear()


@dataclass(frozen=True)
class IndicatorSpec:
    id: str
    nombre: str
    tenor: str


SPECS = (
    IndicatorSpec(id="treasury_3m", nombre="Letra del Tesoro de EE. UU. a 3 meses", tenor="3 Mo"),
    IndicatorSpec(id="treasury_2y", nombre="Bono del Tesoro de EE. UU. a 2 años", tenor="2 Yr"),
    IndicatorSpec(id="treasury_10y", nombre="Bono del Tesoro de EE. UU. a 10 años", tenor="10 Yr"),
    IndicatorSpec(id="treasury_30y", nombre="Bono del Tesoro de EE. UU. a 30 años", tenor="30 Yr"),
)

UNIDAD = "% anual (tipo nominal)"


def build_indicator(spec: IndicatorSpec, row: YieldCurveRow, today: date) -> dict[str, Any]:
    iso = row.record_date.isoformat()
    base: dict[str, Any] = {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": UNIDAD,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": "Estados Unidos",
        "actualizado": iso,
        "valor": None,
        "periodo": iso,
        "periodo_texto": f"Dato del {iso}",
        "aviso": None,
    }
    value = row.values.get(spec.tenor)
    if value is None:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El Tesoro no publica tipo para este plazo en esta fecha. No se muestra ninguna cifra.",
        }
    estado = "ok"
    aviso = None
    if (today - row.record_date).days > MAX_AGE_DAYS_DAILY:
        estado = "desfasado"
        aviso = f"Dato desfasado: la última curva publicada es del {iso}."
    return {**base, "valor": value, "estado": estado, "aviso": aviso}


def _unavailable(spec: IndicatorSpec, reason: str) -> dict[str, Any]:
    return {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": UNIDAD,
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


async def get_treasury_indicators(
    client: TreasuryClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or TreasuryClient()

    hit = _cache.get("row")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        row = hit[1]
    else:
        try:
            row = await client.latest_curve(today.year, TENORS)
        except (TreasuryError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "indicators": [
                    _unavailable(spec, "El Tesoro no responde ahora mismo. No se muestra ninguna cifra.")
                    for spec in SPECS
                ],
            }
        _cache["row"] = (monotonic(), row)

    if row is None:
        # Ano sin filas todavia (primeras horas de enero): no hay cifra que mostrar.
        return {
            "status": "unavailable",
            "indicators": [
                _unavailable(
                    spec, "El Tesoro aún no ha publicado la curva de este año. No se muestra ninguna cifra."
                )
                for spec in SPECS
            ],
        }

    indicators = [build_indicator(spec, row, today) for spec in SPECS]
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = (
        "ok"
        if shown == len(indicators) and all(i["estado"] == "ok" for i in indicators)
        else ("unavailable" if shown == 0 else "partial")
    )
    return {"status": status, "indicators": indicators}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes macro (macro_source_registry)."""
    fechas = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    return {
        "id": REGISTRY_ID,
        "nombre": "Curva de tipos del Tesoro de EE. UU. (3M, 2Y, 10Y, 30Y)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(fechas) if fechas else None,
        "actualizado": max(fechas) if fechas else None,
        "estado": result["status"],
    }

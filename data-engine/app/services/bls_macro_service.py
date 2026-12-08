"""Indicadores macro de EE. UU. del BLS: paro, empleo no agricola e indice CPI.

Regla de veracidad: cada cifra lleva su fuente (BLS), su mes y la fecha de
consulta. Se muestra el valor TAL COMO LO PUBLICA el BLS: no calculamos
variaciones (el CPI es el nivel del indice, base 1982-84=100). Un mes sin valor
("-") no se rellena: se avisa y se muestra el ultimo mes con valor con su mes.
Un dato marcado preliminar por el BLS lo dice. Si el BLS no responde o agota la
cuota, no se muestra ninguna cifra.

Licencia [leida 2026-12-08, https://www.bls.gov/developers/termsOfService.htm]:
citar la fecha de consulta y declarar que BLS.gov no puede garantizar los datos
ni los analisis derivados una vez recuperados; sin logo del BLS.
"""

from __future__ import annotations

import calendar
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.bls import BlsClient, BlsError, BlsPoint

FUENTE = "U.S. Bureau of Labor Statistics (BLS)"
FUENTE_URL = "https://data.bls.gov/timeseries/{series}"
REGISTRY_ID = "bls"
LICENCIA = (
    "Términos de la API pública del BLS (bls.gov/developers/termsOfService.htm): "
    "citar la fecha de consulta y declarar que BLS.gov no puede garantizar los "
    "datos ni los análisis derivados una vez recuperados; sin logo del BLS."
)
# Cuota v1 sin clave DECLARADA por BLS: 25 consultas/dia. Hacemos UNA por refresco.
CACHE_TTL_SECONDS = 12 * 3600  # DECLARADA (no medida): 2 consultas/dia por proceso.
MAX_AGE_DAYS = 75  # DECLARADO (no medido): paro/empleo ~1 mes, CPI ~1.5 meses; holgura por revisiones.
_cache: dict[str, tuple[float, dict[str, list[BlsPoint]], date]] = {}


def clear_cache() -> None:
    _cache.clear()


_MESES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


@dataclass(frozen=True)
class IndicatorSpec:
    id: str
    nombre: str
    unidad: str
    series: str


SPECS: tuple[IndicatorSpec, ...] = (
    IndicatorSpec("bls_paro", "Tasa de paro, EE. UU.", "% de la población activa", "LNS14000000"),
    IndicatorSpec("bls_empleo", "Empleo no agrícola, EE. UU.", "miles de empleos", "CES0000000001"),
    IndicatorSpec(
        "bls_cpi", "Índice de precios al consumo (CPI-U), EE. UU.", "índice 1982-84 = 100", "CUUR0000SA0"
    ),
)


def period_text(period: str) -> str:
    year, month = period.split("-")
    return f"{_MESES[int(month) - 1]} de {year}"


def _month_end(period: str) -> date:
    y, m = (int(x) for x in period.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1])


def atribucion(fetched: date) -> str:
    return (
        f"Fuente: U.S. Bureau of Labor Statistics (BLS), API pública, datos consultados el "
        f"{fetched.day} de {_MESES[fetched.month - 1]} de {fetched.year}. "
        "BLS.gov no puede garantizar los datos ni los análisis derivados de ellos una vez "
        "recuperados de BLS.gov."
    )


def _base(spec: IndicatorSpec) -> dict[str, Any]:
    return {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL.format(series=spec.series),
        "territorio": "Estados Unidos",
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "aviso": None,
    }


def build_indicator(spec: IndicatorSpec, points: list[BlsPoint], today: date) -> dict[str, Any]:
    base = _base(spec)
    con_valor = [p for p in points if p.value is not None]
    if not con_valor:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El BLS no publica valor para esta serie. No se muestra ninguna cifra.",
        }
    last = con_valor[-1]
    avisos = []
    if points[-1].value is None:
        avisos.append(
            f"El BLS aún no publica {period_text(points[-1].period)}; se muestra {period_text(last.period)}."
        )
    if last.preliminary:
        avisos.append("Dato preliminar según el BLS.")
    estado = "ok"
    if (today - _month_end(last.period)).days > MAX_AGE_DAYS:
        estado = "desfasado"
        avisos.append(f"Dato desfasado: el último mes publicado es {period_text(last.period)}.")
    return {
        **base,
        "actualizado": last.period,
        "valor": last.value,
        "periodo": last.period,
        "periodo_texto": period_text(last.period),
        "estado": estado,
        "aviso": " ".join(avisos) or None,
    }


def _unavailable(spec: IndicatorSpec, reason: str) -> dict[str, Any]:
    return {**_base(spec), "territorio": None, "estado": "no_disponible", "aviso": reason}


async def get_bls_indicators(
    client: BlsClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or BlsClient()
    hit = _cache.get("series")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        _, por_serie, fetched = hit
    else:
        try:
            por_serie = await client.series([s.series for s in SPECS], today.year - 1, today.year)
        except (BlsError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "atribucion": "",
                "indicators": [
                    _unavailable(s, "El BLS no responde ahora mismo. No se muestra ninguna cifra.")
                    for s in SPECS
                ],
            }
        fetched = today
        _cache["series"] = (monotonic(), por_serie, fetched)
    indicators = [build_indicator(s, por_serie.get(s.series, []), today) for s in SPECS]
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    if shown == len(indicators) and all(i["estado"] == "ok" for i in indicators):
        status = "ok"
    elif shown == 0:
        status = "unavailable"
    elif shown == len(indicators):
        status = "desfasado"
    else:
        status = "partial"
    return {"status": status, "atribucion": atribucion(fetched), "indicators": indicators}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    periodos = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    return {
        "id": REGISTRY_ID,
        "nombre": "Paro, empleo y precios de EE. UU. (BLS)",
        "fuente": FUENTE,
        "fuente_url": "https://www.bls.gov/",
        "licencia": LICENCIA,
        "periodo": max(periodos) if periodos else None,
        "actualizado": max(periodos) if periodos else None,
        "estado": result["status"],
    }

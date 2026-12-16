"""PIB de EE. UU. desde la BEA (NIPA): variacion real y nivel nominal.

Regla de veracidad: cada cifra lleva su fuente (BEA), su periodo y la fecha de
ultima revision de la tabla (nota oficial). La BEA publica valores con comas
de miles y "(NA)" para lo ausente: ausente = None, nunca 0. Sin clave
(BEA_API_KEY) o con la tabla caida, se avisa y no se muestra ninguna cifra.
"""

from __future__ import annotations

import asyncio
import calendar
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.bea_nipa import BeaClient, BeaError, BeaSeries

FUENTE = "BEA"
FUENTE_URL = "https://apps.bea.gov/api/signup/"
LICENCIA = "Estadísticas oficiales del Gobierno de EE. UU., copiables citando a la BEA."
REGISTRY_ID = "bea"
ENV_KEY = "BEA_API_KEY"
# Umbral DECLARADO (no medido): la BEA publica el estimador adelantado ~1 mes
# despues del trimestre y luego revisiones; se admite holgura para revisiones.
MAX_AGE_DAYS_QUARTERLY = 160
# Cache corta DECLARADA (no medida): NIPA se revisa como mucho una vez al dia.
CACHE_TTL_SECONDS = 6 * 3600
_cache: dict[str, tuple[float, BeaSeries]] = {}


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

_MESES_EN = {
    "January": 1,
    "February": 2,
    "March": 3,
    "April": 4,
    "May": 5,
    "June": 6,
    "July": 7,
    "August": 8,
    "September": 9,
    "October": 10,
    "November": 11,
    "December": 12,
}


@dataclass(frozen=True)
class IndicatorSpec:
    id: str
    nombre: str
    unidad: str
    table: str
    line: str
    series: str
    years: str


SPECS = (
    IndicatorSpec(
        id="pib_usa_var",
        nombre="PIB de EE. UU. (variación trimestral, tasa anual)",
        unidad="% (PIB real, tasa anualizada)",
        table="T10101",
        line="1",
        series="A191RL",
        years="2024,2025,2026",
    ),
    IndicatorSpec(
        id="pib_usa_nivel",
        # Trampa medida 2026-12-08: la nota oficial de T10105 dice "Billions of
        # dollars" pero la API devuelve el valor con UNIT_MULT=6 (millones):
        # "33,056,203" son millones. La unidad declarada sigue al VALOR de la API.
        nombre="PIB de EE. UU. (nivel trimestral)",
        unidad="millones de dólares corrientes, tasa anual ajustada",
        table="T10105",
        line="1",
        series="A191RC",
        years="2025,2026",
    ),
)


def period_text(period: str) -> str:
    m = re.fullmatch(r"(\d{4})-?Q([1-4])", period)
    if m:
        return f"{m.group(2)}.º trimestre de {m.group(1)}"
    if re.fullmatch(r"\d{4}", period):
        return period
    return period


def _period_end(period: str) -> date | None:
    m = re.fullmatch(r"(\d{4})-?Q([1-4])", period)
    if m:
        y, q = int(m.group(1)), int(m.group(2))
        mo = q * 3
        return date(y, mo, calendar.monthrange(y, mo)[1])
    if re.fullmatch(r"\d{4}", period):
        return date(int(period), 12, 31)
    return None


def _revised_date(revised: str | None) -> str | None:
    """"November 25, 2026" -> "2026-11-25"; ilegible -> None (no se inventa)."""
    if not revised:
        return None
    m = re.fullmatch(r"(\w+) (\d{1,2}), (\d{4})", revised)
    if not m or m.group(1) not in _MESES_EN:
        return None
    try:
        return date(int(m.group(3)), _MESES_EN[m.group(1)], int(m.group(2))).isoformat()
    except ValueError:
        return None


def build_indicator(spec: IndicatorSpec, series: BeaSeries, today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": "Estados Unidos",
        "actualizado": _revised_date(series.revised),
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
    }
    dated = [(end, p) for p in series.points if (end := _period_end(p.period)) is not None]
    eligible = sorted(((end, p) for end, p in dated if end <= today), key=lambda item: item[0])
    future_values = [(end, p) for end, p in dated if end > today and p.value is not None]
    with_value = [(end, p) for end, p in eligible if p.value is not None]
    if not with_value:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": (
                "La BEA no tiene un valor elegible a la fecha de corte. No se muestra ninguna cifra."
                if future_values else
                "La BEA no publica valor para esta serie en este periodo. No se muestra ninguna cifra."
            ),
        }
    end, last = with_value[-1]
    periodo = last.period.replace("Q", "-Q") if "Q" in last.period else last.period
    avisos = []
    estado = "ok"
    _, newest = eligible[-1]
    if newest.value is None:
        avisos.append(
            f"La BEA aún no publica {period_text(newest.period)}; se muestra {period_text(last.period)}."
        )
    if future_values:
        _, future = max(future_values, key=lambda item: item[0])
        avisos.append(f"Se excluye {period_text(future.period)} porque no ha terminado en la fecha de corte.")
    if (today - end).days > MAX_AGE_DAYS_QUARTERLY:
        estado = "desfasado"
        avisos.append(f"Dato desfasado: el último periodo publicado es {period_text(last.period)}.")
    return {
        **base,
        "valor": last.value,
        "periodo": periodo,
        "periodo_texto": period_text(last.period),
        "estado": estado,
        "aviso": " ".join(avisos) or None,
    }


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


async def get_bea_indicators(
    client: BeaClient | None = None,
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
                "indicators": [
                    _unavailable(spec, "Sin clave de la BEA configurada en el servidor. No se muestra ninguna cifra.")
                    for spec in SPECS
                ],
            }
        client = BeaClient(api_key=api_key)

    async def one(spec: IndicatorSpec) -> dict[str, Any]:
        hit = _cache.get(spec.id)
        if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
            return build_indicator(spec, hit[1], today)
        try:
            series = await client.nipa(
                spec.table, line=spec.line, series=spec.series, frequency="Q", years=spec.years
            )
        except (BeaError, UpstreamRateLimited):
            return _unavailable(spec, "La BEA no responde ahora mismo. No se muestra ninguna cifra.")
        _cache[spec.id] = (monotonic(), series)
        return build_indicator(spec, series, today)

    indicators = list(await asyncio.gather(*(one(s) for s in SPECS)))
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
    revisadas = [i["actualizado"] for i in result["indicators"] if i.get("actualizado")]
    return {
        "id": REGISTRY_ID,
        "nombre": "BEA NIPA (PIB de EE. UU.)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(fechas) if fechas else None,
        "actualizado": max(revisadas) if revisadas else None,
        "estado": result["status"],
    }

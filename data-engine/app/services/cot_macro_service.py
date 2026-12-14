"""Posicionamiento COT de la CFTC (informe semanal "Legacy - Futures Only").

Regla de veracidad: cada cifra lleva su fuente (CFTC), su fecha de informe y
aviso si falta o esta desfasada. La neta no comercial es largos menos cortos,
los dos publicados; si falta cualquiera de los dos NO se calcula nada (None,
nunca 0). La variacion semanal es la diferencia con el informe anterior, y
solo se muestra si ambos informes traen largos y cortos.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.cot_cftc import CotCftcClient, CotCftcError, CotRecord

FUENTE = "CFTC"
FUENTE_URL = "https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm"
LICENCIA = "Información pública del Gobierno de EE. UU.; la CFTC pide citarla como fuente."
REGISTRY_ID = "cot_cftc"
# Umbral DECLARADO (no medido): el informe es semanal (se publica el viernes
# 15:30 ET con las posiciones del martes); 14 dias cubre semanas con fiesta.
MAX_AGE_DAYS = 14
# Cache corta DECLARADA (no medida): el dataset cambia como mucho una vez por
# semana y cada carga de pagina haria 1 llamada. Solo se guardan respuestas
# buenas; un fallo no se cachea.
CACHE_TTL_SECONDS = 6 * 3600
_cache: dict[str, tuple[float, list[CotRecord]]] = {}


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
class MarketSpec:
    id: str
    nombre: str
    code: str  # cftc_contract_market_code, verificado contra el informe 2026-12-01


SPECS = (
    MarketSpec(id="sp500", nombre="S&P 500 (futuros)", code="13874+"),
    MarketSpec(id="nasdaq100", nombre="Nasdaq 100 (futuros)", code="20974+"),
    MarketSpec(id="bono_usa_10a", nombre="Nota del Tesoro de EE. UU. a 10 años (futuros)", code="043602"),
    MarketSpec(id="oro", nombre="Oro (futuros)", code="088691"),
    MarketSpec(id="petroleo_wti", nombre="Petróleo WTI (futuros)", code="067651"),
    MarketSpec(id="euro_dolar", nombre="Euro/dólar (futuros)", code="099741"),
)

UNIDAD = "contratos netos no comerciales (largos menos cortos)"


def period_text(day: date) -> str:
    return f"{day.day} de {_MESES[day.month - 1]} de {day.year}"


def _exchange(market_name: str) -> str | None:
    """"GOLD - COMMODITY EXCHANGE INC." -> "COMMODITY EXCHANGE INC.", tal cual."""
    if " - " not in market_name:
        return market_name or None
    return market_name.rsplit(" - ", 1)[1]


def _neta(record: CotRecord) -> int | None:
    if record.nc_long is None or record.nc_short is None:
        return None
    return record.nc_long - record.nc_short


def build_indicator(spec: MarketSpec, records: list[CotRecord], today: date) -> dict[str, Any]:
    """Una neta por mercado y variación solo entre semanas de informe consecutivas."""
    base: dict[str, Any] = {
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
        "largos": None,
        "cortos": None,
        "interes_abierto": None,
        "variacion_semanal": None,
    }
    if not records:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "La CFTC no trae este mercado en su último informe. No se muestra ninguna cifra.",
        }
    # Filas idénticas no forman un segundo informe; dos versiones distintas
    # de una misma fecha no son una observación fiable sin sello de revisión.
    by_day: dict[date, set[CotRecord]] = {}
    for record in records:
        by_day.setdefault(record.report_date, set()).add(record)
    days = sorted(by_day, reverse=True)
    latest_day = days[0]
    if latest_day > today or len(by_day[latest_day]) != 1:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "La CFTC devolvió una fecha futura o filas contradictorias para este mercado. No se muestra ninguna cifra.",
        }
    current = next(iter(by_day[latest_day]))
    base.update(
        territorio=_exchange(current.market_name),
        periodo=current.report_date.isoformat(),
        periodo_texto=period_text(current.report_date),
        largos=current.nc_long,
        cortos=current.nc_short,
        interes_abierto=current.open_interest,
    )
    neta = _neta(current)
    if neta is None:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "La CFTC no publica largos y cortos completos para este mercado en el último informe. No se muestra la neta.",
        }
    base["valor"] = neta
    if len(days) > 1:
        previous_day = days[1]
        latest_week = latest_day - timedelta(days=latest_day.weekday())
        previous_week = previous_day - timedelta(days=previous_day.weekday())
        if latest_week - previous_week == timedelta(days=7) and len(by_day[previous_day]) == 1:
            prev = _neta(next(iter(by_day[previous_day])))
            if prev is not None:
                base["variacion_semanal"] = neta - prev
    estado = "ok"
    aviso = None
    if (today - current.report_date).days > MAX_AGE_DAYS:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último informe publicado es del {period_text(current.report_date)}."
    return {**base, "estado": estado, "aviso": aviso}


def _unavailable(spec: MarketSpec, reason: str) -> dict[str, Any]:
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
        "largos": None,
        "cortos": None,
        "interes_abierto": None,
        "variacion_semanal": None,
        "estado": "no_disponible",
        "aviso": reason,
    }


async def get_cot_indicators(
    client: CotCftcClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    client = client or CotCftcClient()
    today = today or local_today()
    hit = _cache.get(REGISTRY_ID)
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        records = hit[1]
    else:
        try:
            records = await client.latest(tuple(spec.code for spec in SPECS))
        except (CotCftcError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "indicators": [
                    _unavailable(spec, "La CFTC no responde ahora mismo. No se muestra ninguna cifra.")
                    for spec in SPECS
                ],
            }
        _cache[REGISTRY_ID] = (monotonic(), records)
    by_code: dict[str, list[CotRecord]] = {spec.code: [] for spec in SPECS}
    for record in records:
        if record.market_code in by_code:
            by_code[record.market_code].append(record)
    indicators = [build_indicator(spec, by_code[spec.code], today) for spec in SPECS]
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = (
        "ok"
        if shown == len(indicators) and all(i["estado"] == "ok" for i in indicators)
        else ("unavailable" if shown == 0 else "partial")
    )
    return {"status": status, "indicators": indicators}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes macro (macro_source_registry).

    Hueco reservado hasta que ese registro llegue a gate: el exec cerebro
    consume esta fila sin cablear nada especifico del COT.
    """
    fechas = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    return {
        "id": REGISTRY_ID,
        "nombre": "CFTC COT (posicionamiento en futuros)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(fechas) if fechas else None,
        "actualizado": None,
        "estado": result["status"],
    }

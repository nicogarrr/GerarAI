"""Indicadores macro de Eurostat: paro y PIB del area euro y de Espana.

Comparativa Espana vs area euro con una sola metodologia (informe APIs
gratuitas 2026-12-12): mismos datasets y filtros, geo=ES frente a
geo=EA21, para que Cerebro/tesis contrasten sin mezclar definiciones.
Cada indicador lleva procedencia (dataset + geo) y vintage (fecha de
actualizacion del dataset en Eurostat, que no versiona: la foto con su
fecha es nuestra). Regla de veracidad: si Eurostat no trae valor, o el
ultimo es mas viejo que el umbral DECLARADO (no medido), se avisa en
espanol: nunca se esconde ni se rellena. HICP/IPC no se muestra aqui:
prc_hicp_* se queda en 2025-12 y EA21 viene vacio (medido 2026-12-07),
sin dataset vigente confirmado; el IPC espanol es del INE (conector
tras flag, PR #8244) y no se mezcla con el HICP.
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
from app.services.connectors.eurostat import EurostatClient, EurostatError, EurostatSeries

FUENTE = "Eurostat"
FUENTE_URL = "https://ec.europa.eu/eurostat/databrowser/view/{dataset}/default/table"
# Umbrales DECLARADOS (no medidos): paro publica ~1 mes y medio despues del mes,
# PIB trimestral ~2 meses despues del trimestre; se admite holgura para revisiones.
MAX_AGE_DAYS_MONTHLY = 100
MAX_AGE_DAYS_QUARTERLY = 160
# Cache corta DECLARADA (no medida): Eurostat actualiza paro y PIB como mucho una vez al dia,
# y cada carga de la pagina hacia 2 llamadas. Solo se guardan respuestas buenas; un fallo no.
CACHE_TTL_SECONDS = 6 * 3600
_cache: dict[str, tuple[float, EurostatSeries, str]] = {}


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
    dataset: str
    geo: str
    since: str
    filters: dict[str, str]
    frecuencia: str  # "M" o "Q"


SPECS = (
    IndicatorSpec(
        id="paro_area_euro",
        nombre="Tasa de paro, área euro",
        unidad="% de la población activa",
        dataset="une_rt_m",
        geo="EA21",
        since="2025-01",
        frecuencia="M",
        filters={"s_adj": "SA", "age": "TOTAL", "unit": "PC_ACT", "sex": "T"},
    ),
    IndicatorSpec(
        id="paro_espana",
        nombre="Tasa de paro, España",
        unidad="% de la población activa",
        dataset="une_rt_m",
        geo="ES",
        since="2025-01",
        frecuencia="M",
        filters={"s_adj": "SA", "age": "TOTAL", "unit": "PC_ACT", "sex": "T"},
    ),
    IndicatorSpec(
        id="pib_area_euro",
        nombre="PIB, área euro (variación trimestral)",
        unidad="% sobre el trimestre anterior",
        dataset="namq_10_gdp",
        geo="EA21",
        since="2025-Q1",
        frecuencia="Q",
        filters={"na_item": "B1GQ", "unit": "CLV_PCH_PRE", "s_adj": "SCA"},
    ),
    IndicatorSpec(
        id="pib_espana",
        nombre="PIB, España (variación trimestral)",
        unidad="% sobre el trimestre anterior",
        dataset="namq_10_gdp",
        geo="ES",
        since="2025-Q1",
        frecuencia="Q",
        filters={"na_item": "B1GQ", "unit": "CLV_PCH_PRE", "s_adj": "SCA"},
    ),
)


def _period_end(period: str) -> date | None:
    m = re.fullmatch(r"(\d{4})-(\d{2})", period)
    if m and 1 <= int(m.group(2)) <= 12:
        y, mo = int(m.group(1)), int(m.group(2))
        return date(y, mo, calendar.monthrange(y, mo)[1])
    m = re.fullmatch(r"(\d{4})-Q([1-4])", period)
    if m:
        y, q = int(m.group(1)), int(m.group(2))
        mo = q * 3
        return date(y, mo, calendar.monthrange(y, mo)[1])
    return None


def period_text(period: str) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})", period)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{_MESES[int(m.group(2)) - 1]} de {m.group(1)}"
    m = re.fullmatch(r"(\d{4})-Q([1-4])", period)
    if m:
        return f"{m.group(2)}.º trimestre de {m.group(1)}"
    return period


def _updated_date(updated: str | None) -> str | None:
    if not updated:
        return None
    try:
        return datetime.fromisoformat(updated.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def build_indicator(spec: IndicatorSpec, series: EurostatSeries, today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL.format(dataset=spec.dataset),
        "dataset": spec.dataset,
        "geo": spec.geo,
        "territorio": series.geo_label,
        "actualizado": _updated_date(series.updated),
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
    }
    with_value = [p for p in series.points if p.value is not None]
    if not with_value:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": f"Eurostat no publica valor para {series.geo_label} en este periodo. No se muestra ninguna cifra.",
        }
    last = with_value[-1]
    end = _period_end(last.period)
    limit = MAX_AGE_DAYS_QUARTERLY if spec.frecuencia == "Q" else MAX_AGE_DAYS_MONTHLY
    avisos = []
    estado = "ok"
    newest = series.points[-1]
    if newest.value is None:
        avisos.append(
            f"Eurostat aún no publica {period_text(newest.period)}; se muestra {period_text(last.period)}."
        )
    if end is None or end > today or (today - end).days > limit:
        estado = "desfasado"
        avisos.append(f"Dato desfasado: el último periodo publicado es {period_text(last.period)}.")
    return {
        **base,
        "valor": last.value,
        "periodo": last.period,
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
        "fuente_url": FUENTE_URL.format(dataset=spec.dataset),
        "dataset": spec.dataset,
        "geo": spec.geo,
        "territorio": None,
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "estado": "no_disponible",
        "aviso": reason,
    }


async def get_eurostat_indicators(
    client: EurostatClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    *,
    unemployment_only: bool = False,
) -> dict[str, Any]:
    client = client or EurostatClient()
    today = today or local_today()

    async def one(spec: IndicatorSpec) -> dict[str, Any]:
        hit = _cache.get(spec.id)
        if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
            item = build_indicator(spec, hit[1], today)
            return {**item, "consultado_en": hit[2]} if unemployment_only else item
        try:
            series = await client.series(spec.dataset, geo=spec.geo, since=spec.since, filters=spec.filters)
        except (EurostatError, UpstreamRateLimited):
            return _unavailable(spec, "Eurostat no responde ahora mismo. No se muestra ninguna cifra.")
        fetched_at = datetime.now(UTC).isoformat()
        _cache[spec.id] = (monotonic(), series, fetched_at)
        item = build_indicator(spec, series, today)
        return {**item, "consultado_en": fetched_at} if unemployment_only else item

    specs = tuple(s for s in SPECS if s.dataset == "une_rt_m") if unemployment_only else SPECS
    indicators = list(await asyncio.gather(*(one(s) for s in specs)))
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = (
        "ok"
        if shown == len(indicators) and all(i["estado"] == "ok" for i in indicators)
        else ("unavailable" if shown == 0 else "partial")
    )
    return {"status": status, "indicators": indicators}

"""Tasa de paro armonizada de la OCDE (DF_IALFS_UNE_M, mensual).

Regla de veracidad: cada indicador lleva su fuente (OCDE), el mes del dato
publicado y la cita exigida por los terminos (OECD (año), dataset, fuente,
fecha de consulta). Un valor null es dato ausente (None, nunca 0). Si la OCDE
no responde, se avisa y no se muestra ninguna cifra.

Licencia [leida 2026-12-08, https://www.oecd.org/en/about/terms-conditions.html,
seccion 3 Data]: cualquier uso, tambien comercial, con cita.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.oecd_sdmx import OecdClient, OecdError, OecdRow

FUENTE = "OCDE (SDMX)"
FUENTE_URL = "https://data-explorer.oecd.org/"
LICENCIA = (
    "Términos de la OCDE, sección Data (oecd.org/en/about/terms-conditions.html): "
    "cualquier uso, también comercial, con cita OECD (año), dataset, fuente y "
    "fecha de consulta."
)
REGISTRY_ID = "oecd"
DATASET = "Monthly unemployment rates (OECD.SDD.TPS, DSD_LFS@DF_IALFS_UNE_M)"
DATASET_URL = "https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M"

COUNTRIES: tuple[tuple[str, str], ...] = (
    ("ESP", "España"),
    ("USA", "Estados Unidos"),
    ("DEU", "Alemania"),
    ("FRA", "Francia"),
    ("GBR", "Reino Unido"),
    ("MEX", "México"),
)

FLOW = "OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M"
# Clave: REF_AREA.MEASURE.UNIT_MEASURE.TRANSFORMATION.ADJUSTMENT.SEX.AGE.ACTIVITY.FREQ
# Titular: desestacionalizada (Y), ambos sexos (_T), 15+ años (Y_GE15), mensual (M).
KEY = "+".join(iso3 for iso3, _ in COUNTRIES) + "....Y._T.Y_GE15..M"
UNIDAD = "% de la población activa"
NOMBRE = "Tasa de paro (desestacionalizada)"
# Umbral de desfase DECLARADO (no medido): serie mensual; cada pais publica
# con retraso distinto [medido 2026-12-08: USA 2026-11 vs GBR 2026-08].
# Mas de 6 meses sin dato nuevo ya es anormal.
MAX_AGE_MONTHS = 6
LAST_N = 4
# Cache DECLARADA (no medida): serie mensual; 24 h sobra.
CACHE_TTL_SECONDS = 86400
_cache: dict[str, tuple[float, Any]] = {}


def clear_cache() -> None:
    _cache.clear()


def _meses(fecha: date, periodo: str) -> int:
    """Meses completos entre el periodo AAAA-MM y hoy (periodo posterior = 0)."""
    y, m = int(periodo[:4]), int(periodo[5:7])
    return max(0, (fecha.year - y) * 12 + (fecha.month - m))


def _ultimo_no_nulo(rows: list[OecdRow], iso3: str) -> OecdRow | None:
    candidatos = [r for r in rows if r.iso3 == iso3 and r.value is not None]
    return max(candidatos, key=lambda r: r.period) if candidatos else None


def build_indicator(iso3: str, pais: str, row: OecdRow | None, today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": f"oecd_paro_{iso3.lower()}",
        "nombre": f"{NOMBRE} · {pais}",
        "unidad": UNIDAD,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": pais,
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "aviso": None,
    }
    if row is None:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "La OCDE no publica este dato ahora mismo. No se muestra ninguna cifra.",
        }
    estado = "ok"
    aviso = None
    if _meses(today, row.period) > MAX_AGE_MONTHS:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último dato publicado es de {row.period}."
    return {
        **base,
        "actualizado": row.period,
        "valor": row.value,
        "periodo": row.period,
        "periodo_texto": f"Dato de {row.period}",
        "estado": estado,
        "aviso": aviso,
    }


def _unavailable(iso3: str, pais: str, reason: str) -> dict[str, Any]:
    return {
        "id": f"oecd_paro_{iso3.lower()}",
        "nombre": f"{NOMBRE} · {pais}",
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


def cita(today: date) -> str:
    """Cita exigida por los terminos: OECD (año), dataset, fuente, fecha de consulta."""
    return f"OECD ({today.year}), {DATASET}, {DATASET_URL} (consultado el {today.isoformat()})."


async def get_oecd_indicators(
    client: OecdClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or OecdClient()

    hit = _cache.get("rows")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        rows = hit[1]
    else:
        try:
            rows = await client.latest_rows(FLOW, KEY, LAST_N)
        except (OecdError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "atribucion": cita(today),
                "indicators": [
                    _unavailable(iso3, pais, "La OCDE no responde ahora mismo. No se muestra ninguna cifra.")
                    for iso3, pais in COUNTRIES
                ],
            }
        _cache["rows"] = (monotonic(), rows)

    indicators = [build_indicator(iso3, pais, _ultimo_no_nulo(rows, iso3), today) for iso3, pais in COUNTRIES]
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    if shown == len(indicators) and all(i["estado"] == "ok" for i in indicators):
        status = "ok"
    elif shown == 0:
        status = "unavailable"
    elif shown == len(indicators):
        status = "desfasado"
    else:
        status = "partial"
    return {"status": status, "atribucion": cita(today), "indicators": indicators}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes macro (macro_source_registry)."""
    periodos = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    return {
        "id": REGISTRY_ID,
        "nombre": "Tasa de paro armonizada (OCDE)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(periodos) if periodos else None,
        "actualizado": max(periodos) if periodos else None,
        "estado": result["status"],
    }

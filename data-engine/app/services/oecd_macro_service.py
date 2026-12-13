"""Indicadores armonizados de la OCDE (API SDMX, JSON publico, sin clave).

Hoy dos datasets de coyuntura mensual para ESP/USA/DEU/FRA/GBR/MEX:

- Paro: tasa de paro desestacionalizada (DF_IALFS_UNE_M).
- IPC: inflacion interanual, todos los articulos, metodologia nacional
  (DF_PRICES_ALL, clave M.N.CPI.PA._T.N.GY).

Regla de veracidad: cada indicador lleva su fuente (OCDE), el mes del dato
publicado y la cita exigida por los terminos (OECD (año), dataset, fuente,
fecha de consulta). Un valor null es dato ausente (None, nunca 0). Si la OCDE
no responde, se avisa y no se muestra ninguna cifra.

Licencia [leida 2026-12-08 y re-verificada 2026-12-14,
https://www.oecd.org/en/about/terms-conditions.html, seccion 3 Data]:
cualquier uso, tambien comercial, con cita. Solo datos producidos por la
OCDE; si un dato fuese de un tercero habria que pedir permiso al dueño.

Trampas medidas el 2026-12-14 que este servicio NO esconde:
- Cada pais publica a su ritmo y el retraso cambia por dataset: en el IPC,
  USA llega a 2026-11 y MEX solo a 2024-07; en el paro, GBR iba por 2026-08.
- En el IPC de USA falta un mes intermedio [medido: 2026-10 no viene entre
  2026-09 y 2026-11]: el ultimo dato es por PERIODO maximo no nulo, no por
  orden de llegada ni por contiguidad de meses.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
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

COUNTRIES: tuple[tuple[str, str], ...] = (
    ("ESP", "España"),
    ("USA", "Estados Unidos"),
    ("DEU", "Alemania"),
    ("FRA", "Francia"),
    ("GBR", "Reino Unido"),
    ("MEX", "México"),
)


@dataclass(frozen=True)
class DatasetSpec:
    """Un dataflow de la OCDE con la clave exacta del titular medido."""

    id: str
    nombre: str
    unidad: str
    flow: str
    key: str
    #: Nombre del dataset para la cita exigida por los terminos.
    dataset: str
    dataset_url: str


_ISO3S = "+".join(iso3 for iso3, _ in COUNTRIES)

PARO = DatasetSpec(
    id="paro",
    nombre="Tasa de paro (desestacionalizada)",
    unidad="% de la población activa",
    flow="OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M",
    # Clave: REF_AREA.MEASURE.UNIT_MEASURE.TRANSFORMATION.ADJUSTMENT.SEX.AGE.ACTIVITY.FREQ
    # Titular: desestacionalizada (Y), ambos sexos (_T), 15+ años (Y_GE15), mensual (M).
    key=_ISO3S + "....Y._T.Y_GE15..M",
    dataset="Monthly unemployment rates (OECD.SDD.TPS, DSD_LFS@DF_IALFS_UNE_M)",
    dataset_url="https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M",
)
IPC = DatasetSpec(
    id="ipc",
    nombre="Inflación IPC (interanual)",
    unidad="% interanual",
    flow="OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL",
    # Clave [medida 2026-12-14]: REF_AREA.FREQ.METHODOLOGY.MEASURE.UNIT_MEASURE.
    # EXPENDITURE.ADJUSTMENT.TRANSFORMATION = mensual (M), metodologia nacional
    # (N), CPI, porcentaje (PA), todos los articulos (_T), sin ajuste (N),
    # crecimiento interanual (GY). La HICP (METHODOLOGY=HICP) NO es esta serie.
    key=_ISO3S + ".M.N.CPI.PA._T.N.GY",
    dataset="Consumer price indices (CPIs, HICPs), COICOP 1999 (OECD.SDD.TPS, DSD_PRICES@DF_PRICES_ALL)",
    dataset_url="https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL",
)
DATASETS: tuple[DatasetSpec, ...] = (PARO, IPC)

# Alias del primer dataset (paro), compatibles con el contrato anterior.
FLOW = PARO.flow
KEY = PARO.key
DATASET = PARO.dataset
DATASET_URL = PARO.dataset_url
NOMBRE = PARO.nombre
UNIDAD = PARO.unidad

# Umbral de desfase DECLARADO (no medido): serie mensual; cada pais publica
# con retraso distinto [medido 2026-12-08: USA 2026-11 vs GBR 2026-08 en el
# paro; medido 2026-12-14: MEX 2024-07 en el IPC]. Mas de 6 meses sin dato
# nuevo ya es anormal.
MAX_AGE_MONTHS = 6
LAST_N = 4
# Cache DECLARADA (no medida): series mensuales; 24 h sobra.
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


def build_indicator(
    spec: DatasetSpec, iso3: str, pais: str, row: OecdRow | None, today: date
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": f"oecd_{spec.id}_{iso3.lower()}",
        "nombre": f"{spec.nombre} · {pais}",
        "unidad": spec.unidad,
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


def _unavailable(spec: DatasetSpec, iso3: str, pais: str, reason: str) -> dict[str, Any]:
    return {
        "id": f"oecd_{spec.id}_{iso3.lower()}",
        "nombre": f"{spec.nombre} · {pais}",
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


def cita(today: date) -> str:
    """Cita exigida por los terminos, una por dataset: OECD (año), dataset,
    fuente y fecha de consulta."""
    return " ".join(
        f"OECD ({today.year}), {spec.dataset}, {spec.dataset_url} (consultado el {today.isoformat()})."
        for spec in DATASETS
    )


async def get_oecd_indicators(
    client: OecdClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or OecdClient()

    hit = _cache.get("rows")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        por_dataset = hit[1]
    else:
        try:
            por_dataset: dict[str, list[OecdRow]] = {}
            for spec in DATASETS:
                por_dataset[spec.id] = await client.latest_rows(spec.flow, spec.key, LAST_N)
        except (OecdError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "atribucion": cita(today),
                "indicators": [
                    _unavailable(
                        spec, iso3, pais, "La OCDE no responde ahora mismo. No se muestra ninguna cifra."
                    )
                    for spec in DATASETS
                    for iso3, pais in COUNTRIES
                ],
            }
        _cache["rows"] = (monotonic(), por_dataset)

    indicators = [
        build_indicator(spec, iso3, pais, _ultimo_no_nulo(por_dataset[spec.id], iso3), today)
        for spec in DATASETS
        for iso3, pais in COUNTRIES
    ]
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
        "nombre": "Paro e inflación armonizados (OCDE)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(periodos) if periodos else None,
        "actualizado": max(periodos) if periodos else None,
        "estado": result["status"],
    }

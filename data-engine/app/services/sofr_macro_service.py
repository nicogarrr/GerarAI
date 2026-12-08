"""SOFR y medias SOFR (30/90/180 dias) de la Reserva Federal de Nueva York.

Regla de veracidad: cada tipo lleva su fuente (Federal Reserve Bank of New
York), su fecha (dia del dato publicado) y se muestra sin redondear ni
modificar (la licencia exige contenido sin alterar). Un campo ausente en el
JSON es dato ausente (None, nunca 0). Si el NY Fed no responde, se avisa y no
se muestra ninguna cifra.

Licencia [leida 2026-12-08, https://www.newyorkfed.org/privacy/termsofuse]:
uso, copia y distribucion permitidos con atribucion. Para Reference Rates los
terminos exigen un aviso especifico (AVISO_NYFED_EN, verbatim, sin año) y el
aviso de DTCC Solutions (AVISO_DTCC_EN, verbatim); la UI muestra ambos.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.nyfed_sofr import NyfedClient, NyfedError

FUENTE = "Federal Reserve Bank of New York"
FUENTE_URL = "https://www.newyorkfed.org/markets/reference-rates/sofr/"
LICENCIA = (
    "Licencia no exclusiva de uso, copia y distribución con atribución, datos "
    "sin modificar y sin implicar respaldo del NY Fed "
    "(newyorkfed.org/privacy/termsofuse)."
)
# Aviso especifico de Reference Rates [leido 2026-12-08, verbatim de
# newyorkfed.org/privacy/termsofuse, con los corchetes cumplimentados]: los
# terminos exigen ESTA forma para SOFR; la atribucion generica con (c) y año
# solo aplica "if the Terms ... provide a specific form of attribution ...
# Otherwise". Este aviso no lleva año.
AVISO_NYFED_EN = (
    "The SOFR data and SOFR Averages data is subject to the Terms of Use "
    "posted at newyorkfed.org. The New York Fed is not responsible for "
    "publication of the SOFR data and SOFR Averages data by GerarAI, does "
    "not sanction or endorse any particular republication, and has no "
    "liability for your use."
)
# Aviso DTCC Solutions, verbatim de la misma pagina (los espacios dobles del
# HTML se colapsan como hace el navegador al renderizar).
AVISO_DTCC_EN = (
    "The Secured Overnight Financing Rate (SOFR) Data and Broad General "
    "Collateral Rate (BGCR) Data are calculated using data provided under a "
    "license granted to the New York Fed by DTCC Solutions LLC (“Solutions”), "
    "an affiliate of The Depository Trust & Clearing Corporation. Solutions, "
    "its affiliates, and third parties from which they obtained data have no "
    "liability for the content of this material."
)
REGISTRY_ID = "nyfed"
# Umbral DECLARADO (no medido): se publica cada dia laborable; 7 dias cubren
# un fin de semana largo con festivo.
MAX_AGE_DAYS_DAILY = 7
# Cache DECLARADA (no medida): publicacion diaria; 1 hora esta muy por debajo.
CACHE_TTL_SECONDS = 3600
_cache: dict[str, tuple[float, Any]] = {}


def clear_cache() -> None:
    _cache.clear()


@dataclass(frozen=True)
class IndicatorSpec:
    id: str
    nombre: str
    campo: str  # clave del snapshot


SPECS = (
    IndicatorSpec(id="sofr", nombre="SOFR (tipo overnight garantizado)", campo="sofr_rate"),
    IndicatorSpec(id="sofr_media_30", nombre="SOFR, media a 30 días", campo="average_30"),
    IndicatorSpec(id="sofr_media_90", nombre="SOFR, media a 90 días", campo="average_90"),
    IndicatorSpec(id="sofr_media_180", nombre="SOFR, media a 180 días", campo="average_180"),
)

UNIDAD = "% anual"


def build_indicator(spec: IndicatorSpec, snap: dict[str, Any], today: date) -> dict[str, Any]:
    value = snap.get(spec.campo)
    fecha = snap["sofr_date"] if spec.campo == "sofr_rate" else snap["averages_date"]
    iso = fecha.isoformat() if fecha else None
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
        "periodo_texto": f"Dato del {iso}" if iso else None,
        "aviso": None,
    }
    if value is None or fecha is None:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "El NY Fed no publica este dato ahora mismo. No se muestra ninguna cifra.",
        }
    estado = "ok"
    aviso = None
    if (today - fecha).days > MAX_AGE_DAYS_DAILY:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último dato publicado es del {iso}."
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


async def get_sofr_indicators(
    client: NyfedClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or NyfedClient()

    hit = _cache.get("snap")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        snap = hit[1]
    else:
        try:
            sofr_date, sofr_rate = await client.latest_sofr(today)
            averages_date, avg30, avg90, avg180 = await client.latest_averages()
        except (NyfedError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "atribucion": AVISO_NYFED_EN,
                "aviso_dtcc": AVISO_DTCC_EN,
                "indicators": [
                    _unavailable(spec, "El NY Fed no responde ahora mismo. No se muestra ninguna cifra.")
                    for spec in SPECS
                ],
            }
        snap = {
            "sofr_date": sofr_date,
            "sofr_rate": sofr_rate,
            "averages_date": averages_date,
            "average_30": avg30,
            "average_90": avg90,
            "average_180": avg180,
        }
        _cache["snap"] = (monotonic(), snap)

    indicators = [build_indicator(spec, snap, today) for spec in SPECS]
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    if shown == len(indicators) and all(i["estado"] == "ok" for i in indicators):
        status = "ok"
    elif shown == 0:
        status = "unavailable"
    elif shown == len(indicators) and all(i["estado"] == "desfasado" for i in indicators):
        # Todo se muestra pero todo esta desfasado: no es "parcial", es viejo.
        status = "desfasado"
    else:
        status = "partial"
    return {
        "status": status,
        "atribucion": AVISO_NYFED_EN,
        "aviso_dtcc": AVISO_DTCC_EN,
        "indicators": indicators,
    }


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes macro (macro_source_registry)."""
    fechas = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    return {
        "id": REGISTRY_ID,
        "nombre": "SOFR y medias SOFR (Reserva Federal de Nueva York)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(fechas) if fechas else None,
        "actualizado": max(fechas) if fechas else None,
        "estado": result["status"],
    }

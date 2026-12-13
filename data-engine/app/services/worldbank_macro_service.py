"""Indicadores macro por pais del Banco Mundial (World Development Indicators).

Regla de veracidad: cada indicador lleva su fuente (Banco Mundial, WDI) y
el año del dato publicado. La API sirve los valores tal como los publica el
Banco Mundial; la UI los redondea para su visualizacion (CC BY 4.0 exige
indicar los cambios: la atribucion lo declara). Un value null del API es dato
ausente (None, nunca 0) y se salta al año anterior disponible; si no hay
ningun año con dato, el indicador queda sin_datos sin cifra. Si el Banco
Mundial no responde, se avisa y no se muestra ninguna cifra.

Licencia [leida 2026-12-08, https://datacatalog.worldbank.org/public-licenses]:
CC BY 4.0: cualquier uso, tambien comercial, con atribucion, enlace a la
licencia e indicacion de cambios. La UI muestra ATRIBUCION.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.worldbank import WbRow, WorldBankClient, WorldBankError

FUENTE = "Banco Mundial (World Development Indicators)"
FUENTE_URL = "https://data.worldbank.org/"
LICENCIA = (
    "CC BY 4.0 (datacatalog.worldbank.org/public-licenses): cualquier uso, "
    "también comercial, con atribución, enlace a la licencia e indicación de "
    "cambios; la API sirve los valores publicados y la UI los redondea para "
    "su visualización (indicado en la atribución)."
)
# Atribucion exigida por CC BY 4.0: credito, enlace a la licencia y aviso de
# cambios (la UI redondea para su visualizacion y la atribucion lo declara).
ATRIBUCION = (
    "Fuente: Banco Mundial, World Development Indicators "
    "(data.worldbank.org), licencia CC BY 4.0 "
    "(creativecommons.org/licenses/by/4.0/). "
    "Datos redondeados para su visualización."
)
REGISTRY_ID = "worldbank"

# Paises del bloque (codigo ISO3 del API, nombre en español).
COUNTRIES: tuple[tuple[str, str], ...] = (
    ("ESP", "España"),
    ("USA", "Estados Unidos"),
    ("DEU", "Alemania"),
    ("FRA", "Francia"),
    ("GBR", "Reino Unido"),
    ("MEX", "México"),
)


@dataclass(frozen=True)
class IndicatorSpec:
    id: str
    nombre: str
    code: str  # indicador WDI
    unidad: str


# [medido 2026-12-14] NY.GDP.MKTP.KD.ZG (crecimiento real del PIB) llega en
# la misma llamada multi-pais: ESP 2025=2,82 %, USA 2025=2,16 %; el año en
# curso aun no existe (ultimo año con dato: 2025).
SPECS: tuple[IndicatorSpec, ...] = (
    IndicatorSpec("wb_pib", "PIB (US$ corrientes)", "NY.GDP.MKTP.CD", "USD corrientes"),
    IndicatorSpec("wb_crecimiento", "Crecimiento del PIB", "NY.GDP.MKTP.KD.ZG", "% anual"),
    IndicatorSpec("wb_comercio", "Comercio exterior", "NE.TRD.GNFS.ZS", "% del PIB"),
    IndicatorSpec("wb_precios", "Inflación, precios al consumo", "FP.CPI.TOTL.ZG", "% anual"),
    IndicatorSpec("wb_poblacion", "Población total", "SP.POP.TOTL", "habitantes"),
)

# Ventana DECLARADA: 4 años (el dato anual se publica con ~1 año de retraso;
# [medido 2026-12-08] el año en curso no existe y el anterior puede ser null).
VENTANA_ANOS = 4
# Umbral de desfase DECLARADO (no medido): un dato anual cuyo año es el mas
# antiguo de la ventana (o anterior) va marcado como desfasado.
CACHE_TTL_SECONDS = 86400  # DECLARADA (no medida): serie anual; 24 h sobra.
_cache: dict[str, tuple[float, Any]] = {}


def clear_cache() -> None:
    _cache.clear()


def _ultimo_no_nulo(rows: list[WbRow], iso3: str) -> WbRow | None:
    """El año mas reciente CON dato de un pais [medido: el ultimo año puede ser null]."""
    candidatos = [r for r in rows if r.iso3 == iso3 and r.value is not None]
    return max(candidatos, key=lambda r: r.year) if candidatos else None


def build_indicator(
    spec: IndicatorSpec, iso3: str, pais: str, row: WbRow | None, today: date
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": f"{spec.id}_{iso3.lower()}",
        "nombre": f"{spec.nombre} · {pais}",
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": f"https://data.worldbank.org/indicator/{spec.code}",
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
            "aviso": "El Banco Mundial no publica este dato ahora mismo. No se muestra ninguna cifra.",
        }
    periodo = str(row.year)
    estado = "ok"
    aviso = None
    if row.year <= today.year - VENTANA_ANOS + 1:  # el año mas antiguo de la ventana ya es viejo
        estado = "desfasado"
        aviso = f"Dato desfasado: el último dato publicado es de {row.year}."
    return {
        **base,
        "actualizado": periodo,
        "valor": row.value,
        "periodo": periodo,
        "periodo_texto": f"Dato de {row.year}",
        "estado": estado,
        "aviso": aviso,
    }


def _unavailable(spec: IndicatorSpec, iso3: str, pais: str, reason: str) -> dict[str, Any]:
    return {
        "id": f"{spec.id}_{iso3.lower()}",
        "nombre": f"{spec.nombre} · {pais}",
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": f"https://data.worldbank.org/indicator/{spec.code}",
        "territorio": None,
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "estado": "no_disponible",
        "aviso": reason,
    }


async def get_worldbank_indicators(
    client: WorldBankClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or WorldBankClient()

    hit = _cache.get("rows")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        por_indicador = hit[1]
    else:
        iso3s = tuple(iso3 for iso3, _ in COUNTRIES)
        start_year = today.year - VENTANA_ANOS + 1
        por_indicador: dict[str, list[WbRow]] = {}
        try:
            for spec in SPECS:
                por_indicador[spec.id] = await client.latest_rows(spec.code, iso3s, start_year, today.year)
        except (WorldBankError, UpstreamRateLimited):
            return {
                "status": "unavailable",
                "atribucion": ATRIBUCION,
                "indicators": [
                    _unavailable(
                        spec,
                        iso3,
                        pais,
                        "El Banco Mundial no responde ahora mismo. No se muestra ninguna cifra.",
                    )
                    for spec in SPECS
                    for iso3, pais in COUNTRIES
                ],
            }
        _cache["rows"] = (monotonic(), por_indicador)

    indicators = [
        build_indicator(spec, iso3, pais, _ultimo_no_nulo(por_indicador[spec.id], iso3), today)
        for spec in SPECS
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
    return {"status": status, "atribucion": ATRIBUCION, "indicators": indicators}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes macro (macro_source_registry)."""
    periodos = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    return {
        "id": REGISTRY_ID,
        "nombre": "Indicadores macro por país (Banco Mundial, WDI)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(periodos) if periodos else None,
        "actualizado": max(periodos) if periodos else None,
        "estado": result["status"],
    }

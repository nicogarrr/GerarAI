"""Sentimiento cripto: Fear & Greed Index de alternative.me.

Regla de veracidad: el indice lleva su fuente (alternative.me), su dia y la
clasificacion tal como la publica la API (en ingles; la UI la traduce). Si la
API no responde o el dato esta desfasado, se avisa y no se muestra ninguna
cifra.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.fng_alternative import FngClient, FngError, FngPoint

FUENTE = "alternative.me"
FUENTE_URL = "https://alternative.me/crypto/fear-and-greed-index/"
LICENCIA = (
    "Uso comercial permitido con atribución obligatoria, destacada y pegada al "
    "dato mostrado; prohibido suplantar al proveedor "
    "(alternative.me/crypto/fear-and-greed-index/). La UI cumple: enlace "
    "visible en el mismo bloque que la cifra."
)
REGISTRY_ID = "fng_alternative"
# Umbral DECLARADO (no medido): el indice es diario; 3 dias cubren un fin de
# semana o un fallo de actualizacion de un dia.
MAX_AGE_DAYS_DAILY = 3
# Cache DECLARADA (no medida): la API se actualiza cada 5 minutos y limita a
# 60 peticiones/minuto [leido 2026-12-08]; 1 hora queda muy por debajo.
CACHE_TTL_SECONDS = 3600
LIMIT = 10
_cache: dict[str, tuple[float, list[FngPoint]]] = {}


def clear_cache() -> None:
    _cache.clear()


INDICATOR_ID = "fng_cripto"
INDICATOR_NOMBRE = "Índice Fear & Greed (cripto)"
INDICATOR_UNIDAD = "índice de 0 (miedo extremo) a 100 (codicia extrema)"


def build_indicator(points: list[FngPoint], today: date) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": INDICATOR_ID,
        "nombre": INDICATOR_NOMBRE,
        "unidad": INDICATOR_UNIDAD,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": "Global",
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "clasificacion": None,
        "aviso": None,
    }
    if not points:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "alternative.me no devuelve valores del índice. No se muestra ninguna cifra.",
        }
    last = points[-1]
    estado = "ok"
    aviso = None
    # Una fecha FUTURA (reloj o dato raro) no es un dato al dia: se avisa igual que uno viejo.
    if not 0 <= (today - last.dia).days <= MAX_AGE_DAYS_DAILY:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último valor publicado es del {last.dia.isoformat()}."
    return {
        **base,
        "valor": last.value,
        "periodo": last.dia.isoformat(),
        "periodo_texto": last.dia.isoformat(),
        "actualizado": last.dia.isoformat(),
        "clasificacion": last.classification,
        "estado": estado,
        "aviso": aviso,
    }


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "id": INDICATOR_ID,
        "nombre": INDICATOR_NOMBRE,
        "unidad": INDICATOR_UNIDAD,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": None,
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "clasificacion": None,
        "estado": "no_disponible",
        "aviso": reason,
    }


async def get_fng_indicator(
    client: FngClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or FngClient()
    hit = _cache.get("fng")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        points = hit[1]
    else:
        try:
            points = await client.fng(LIMIT)
        except (FngError, UpstreamRateLimited):
            ind = _unavailable("alternative.me no responde ahora mismo. No se muestra ninguna cifra.")
            return {"status": "unavailable", "indicators": [ind]}
        _cache["fng"] = (monotonic(), points)
    ind = build_indicator(points, today)
    return {
        "status": "ok"
        if ind["estado"] == "ok"
        else ("partial" if ind["estado"] == "desfasado" else "unavailable"),
        "indicators": [ind],
    }


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes (macro_source_registry)."""
    fechas = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    return {
        "id": REGISTRY_ID,
        "nombre": "Fear & Greed Index cripto (alternative.me)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(fechas) if fechas else None,
        "actualizado": max(fechas) if fechas else None,
        "estado": result["status"],
    }

"""Indice de miedo y codicia del mercado cripto (Alternative.me).

Regla de veracidad: se muestra el valor 0-100 TAL COMO LO PUBLICA Alternative.me,
con su dia y su clasificacion traducida al español (la original en ingles viaja
en ``clasificacion_original``). Si el ultimo dato es mas viejo que el umbral
DECLARADO, se avisa; si la fuente no responde, no se muestra ninguna cifra.

Licencia [leida 2026-12-08, https://alternative.me/crypto/fear-and-greed-index/]:
atribucion destacada JUNTO al dato, no suplantar ni confundirse con su servicio.
La UI pone la atribucion pegada a la cifra.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.fng import FngClient, FngError, FngPoint

FUENTE = "Alternative.me (Crypto Fear & Greed Index)"
FUENTE_URL = "https://alternative.me/crypto/fear-and-greed-index/"
REGISTRY_ID = "fng"
ATRIBUCION = (
    "Fuente: Alternative.me, Crypto Fear & Greed Index (alternative.me/crypto/fear-and-greed-index/). "
    "GerarAI no es Alternative.me ni está afiliado a ellos."
)
LICENCIA = (
    "Alternative.me (alternative.me/crypto/fear-and-greed-index/): uso comercial permitido con "
    "la atribución junto al dato; no suplantar ni crear un servicio que se confunda con el suyo."
)
CACHE_TTL_SECONDS = 3600  # DECLARADA (no medida): el indice cambia una vez al dia; limite 60/min.
MAX_AGE_DAYS = 3  # DECLARADO (no medido): dato diario; holgura de fin de semana.
_cache: dict[str, tuple[float, list[FngPoint]]] = {}

_CLASES = {
    "Extreme Fear": "Miedo extremo",
    "Fear": "Miedo",
    "Neutral": "Neutral",
    "Greed": "Codicia",
    "Extreme Greed": "Codicia extrema",
}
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


def clear_cache() -> None:
    _cache.clear()


def _base() -> dict[str, Any]:
    return {
        "id": "fng_cripto",
        "nombre": "Índice de miedo y codicia, mercado cripto",
        "unidad": "0 (miedo extremo) a 100 (codicia extrema)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": None,
        "actualizado": None,
        "valor": None,
        "periodo": None,
        "periodo_texto": None,
        "clasificacion": None,
        "clasificacion_original": None,
        "aviso": None,
    }


def build_indicator(points: list[FngPoint], today: date) -> dict[str, Any]:
    base = _base()
    if not points:
        return {
            **base,
            "estado": "sin_datos",
            "aviso": "Alternative.me no publica valor ahora mismo. No se muestra ninguna cifra.",
        }
    last = points[0]
    estado = "ok"
    aviso = None
    if not 0 <= (today - last.day).days <= MAX_AGE_DAYS:
        estado = "desfasado"
        aviso = f"Dato desfasado: el último dato publicado es del {last.day.day} de {_MESES[last.day.month - 1]} de {last.day.year}."
    return {
        **base,
        "actualizado": last.day.isoformat(),
        "valor": last.value,
        "periodo": last.day.isoformat(),
        "periodo_texto": f"{last.day.day} de {_MESES[last.day.month - 1]} de {last.day.year}",
        "clasificacion": _CLASES.get(last.classification, last.classification),
        "clasificacion_original": last.classification,
        "estado": estado,
        "aviso": aviso,
    }


async def get_fng_indicators(
    client: FngClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or FngClient()
    hit = _cache.get("latest")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        points = hit[1]
    else:
        try:
            points = await client.latest()
        except (FngError, UpstreamRateLimited):
            ind = {
                **_base(),
                "estado": "no_disponible",
                "aviso": "Alternative.me no responde ahora mismo. No se muestra ninguna cifra.",
            }
            return {"status": "unavailable", "atribucion": ATRIBUCION, "indicators": [ind]}
        _cache["latest"] = (monotonic(), points)
    ind = build_indicator(points, today)
    status = {"ok": "ok", "desfasado": "desfasado"}.get(ind["estado"], "unavailable")
    return {"status": status, "atribucion": ATRIBUCION, "indicators": [ind]}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    ind = result["indicators"][0]
    return {
        "id": REGISTRY_ID,
        "nombre": "Índice de miedo y codicia cripto (Alternative.me)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": ind.get("periodo"),
        "actualizado": ind.get("actualizado"),
        "estado": result["status"],
    }

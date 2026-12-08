"""Crypto Fear & Greed Index de Alternative.me (API publica, sin clave).

Licencia [leida 2026-12-08, https://alternative.me/crypto/fear-and-greed-index/,
seccion "Fear and Greed Index API"]: no se puede usar el dato para suplantarles
ni para crear un servicio que se confunda con el suyo; hay que reconocer la
fuente de forma destacada; el uso comercial se permite "as long as the
attribution is given right next to the display of the data". Aplica a todo el
dato del indice, no solo a la API. Limite publicado: 60 peticiones/min en
ventana de 10 min (https://alternative.me/crypto/api/).

Formato medido el 2026-12-08: value es un STRING, timestamp es unixtime UTC de
medianoche del dia del dato, y "time_until_update" solo viene en el ultimo.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "fng"
URL = "https://api.alternative.me/fng/"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


class FngError(Exception):
    """Respuesta inutilizable (formato, error declarado por la API, valor fuera de 0-100)."""


@dataclass(frozen=True)
class FngPoint:
    day: date  # dia UTC del dato
    value: int  # 0-100, tal como lo publica
    classification: str  # tal como lo publica (ingles)


def parse(payload: Any) -> list[FngPoint]:
    """Puntos del mas reciente al mas antiguo, como los sirve la API."""
    if not isinstance(payload, dict):
        raise FngError("formato inesperado de Alternative.me")
    meta = payload.get("metadata")
    if isinstance(meta, dict) and meta.get("error"):
        raise FngError(f"Alternative.me declara un error: {meta['error']}")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise FngError("formato inesperado de Alternative.me (sin data)")
    out = []
    for row in rows:
        try:
            value = int(str(row["value"]).strip())
            day = datetime.fromtimestamp(int(str(row["timestamp"])), UTC).date()
            cls = str(row["value_classification"])
        except (KeyError, TypeError, ValueError) as exc:
            raise FngError("fila incompleta o ilegible de Alternative.me") from exc
        if not 0 <= value <= 100:
            raise FngError(f"valor fuera de 0-100: {value}")
        out.append(FngPoint(day, value, cls))
    return out


class FngClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def latest(self) -> list[FngPoint]:
        params = {"limit": 2, "format": "json"}
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(URL, params=params, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(URL, params=params))
            if response.status_code != 200:
                registry.record_failure(REGISTRY_KEY, f"HTTP {response.status_code}")
                raise FngError(f"HTTP {response.status_code}")
            points = parse(response.json())
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise FngError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise FngError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise FngError("respuesta no JSON") from exc
        except FngError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return points

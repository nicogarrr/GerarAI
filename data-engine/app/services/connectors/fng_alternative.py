"""Fear & Greed Index cripto (alternative.me, API publica sin clave).

Licencia [leida 2026-12-08, pagina oficial del indice
https://alternative.me/crypto/fear-and-greed-index/]: uso comercial PERMITIDO
siempre que la atribucion aparezca justo junto al dato mostrado ("Commercial
use is allowed as long as the attribution is given right next to the display
of the data"); hay que reconocer la fuente y referenciarla de forma destacada,
y esta prohibido suplantarles o crear un servicio confundible con el suyo. La
regla aplica a TODOS sus datos de fear & greed, no solo a la API. La UI lleva
la atribucion visible en el mismo bloque que la cifra. Limites [leidos]:
60 peticiones/minuto en ventana de 10 minutos y los endpoints se actualizan
cada 5 minutos; el servicio cachea 1 hora, muy por debajo.

Trampas medidas el 2026-12-08 que este conector NO esconde:
- ``value`` y ``timestamp`` llegan como STRINGS ("7", "1796688000"): hay que
  convertirlos; un valor no numerico es error, no un cero.
- ``value_classification`` llega en ingles ("Extreme Fear"): la traduccion es
  cosa de la UI; el backend pasa el texto tal cual.
- ``time_until_update`` solo aparece en el ultimo punto.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "fng_alternative"
BASE_URL = "https://api.alternative.me/fng/"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


class FngError(Exception):
    """Respuesta de alternative.me inutilizable (formato, red, no JSON)."""


@dataclass(frozen=True)
class FngPoint:
    dia: date  # dia del timestamp unix (UTC), tal como lo publica la API
    value: int  # 0-100
    classification: str  # "Extreme Fear"... en ingles, tal cual llega


def parse_fng(payload: dict[str, Any]) -> list[FngPoint]:
    """JSON de /fng/ -> puntos ordenados por dia; formato raro = error, nunca 0."""
    if not isinstance(payload, dict):
        raise FngError("formato /fng/ inesperado")
    data = payload.get("data")
    if not isinstance(data, list):
        raise FngError("sin lista data")
    points: list[FngPoint] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        try:
            value = int(str(row["value"]))
            dia = datetime.fromtimestamp(int(str(row["timestamp"])), UTC).date()
            classification = str(row["value_classification"])
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise FngError(f"punto /fng/ invalido: {row!r}") from exc
        if not 0 <= value <= 100:
            raise FngError(f"valor /fng/ fuera de 0-100: {value}")
        points.append(FngPoint(dia=dia, value=value, classification=classification))
    points.sort(key=lambda p: p.dia)
    return points


class FngClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def fng(self, limit: int) -> list[FngPoint]:
        params = {"limit": str(limit)}
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(
                    lambda: self.client.get(BASE_URL, params=params, headers=_HEADERS)
                )
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(BASE_URL, params=params))
            result = parse_fng(response.json())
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
        return result

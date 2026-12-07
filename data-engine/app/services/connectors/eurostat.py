"""Eurostat (API de difusion JSON-stat, sin clave): series macro del area euro.

Licencia [leida 2026-12-08, https://ec.europa.eu/eurostat/web/main/help/copyright-notice]:
"Reuse of statistical data... for commercial or non-commercial purposes is
authorised provided the source is acknowledged". La UI cita "Eurostat".

Dos trampas medidas el 2026-12-07 que este conector NO esconde:
- La composicion del area euro cambia (EA20 -> EA21 en 2026): con ``geo=EA`` el
  paro de 2026 viene VACIO. El geo se fija por serie y se comprueba que la
  respuesta lo trae.
- Un periodo sin valor no se rellena con el anterior: se devuelve tal cual.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "eurostat"
BASE_URL = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
_HEADERS = {"User-Agent": "GerarAI/0.1 (+mailto:contact@example.com)", "Accept": "application/json"}


class EurostatError(Exception):
    """Respuesta de Eurostat inutilizable (formato, geo ausente, asincrona)."""


@dataclass(frozen=True)
class EurostatPoint:
    period: str  # "2026-10" o "2026-Q3", tal como lo publica Eurostat
    value: float | None


@dataclass(frozen=True)
class EurostatSeries:
    dataset: str
    geo: str
    geo_label: str
    updated: str | None  # marca "updated" del dataset, tal cual
    points: list[EurostatPoint]  # orden cronologico


def parse_jsonstat(payload: dict[str, Any], *, dataset: str, geo: str) -> EurostatSeries:
    """JSON-stat de UNA serie (todas las dimensiones fijadas salvo el tiempo)."""
    try:
        dims = payload["id"]
        sizes = payload["size"]
        time_index = payload["dimension"]["time"]["category"]["index"]
        geo_cat = payload["dimension"]["geo"]["category"]
    except (KeyError, TypeError) as exc:
        raise EurostatError(f"{dataset}: formato JSON-stat inesperado") from exc
    if geo not in geo_cat.get("index", {}):
        raise EurostatError(f"{dataset}: la respuesta no trae geo={geo}")
    if dims[-1] != "time" or any(s != 1 for d, s in zip(dims, sizes, strict=True) if d != "time"):
        raise EurostatError(f"{dataset}: la consulta no fija una sola serie")
    values = payload.get("value") or {}
    if isinstance(values, list):
        values = {str(i): v for i, v in enumerate(values) if v is not None}
    ordered = sorted(time_index.items(), key=lambda kv: kv[1])
    points = []
    for period, pos in ordered:
        raw = values.get(str(pos))
        points.append(EurostatPoint(period=period, value=float(raw) if raw is not None else None))
    return EurostatSeries(
        dataset=dataset,
        geo=geo,
        geo_label=str(geo_cat.get("label", {}).get(geo, geo)),
        updated=payload.get("updated"),
        points=points,
    )


class EurostatClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def series(self, dataset: str, *, geo: str, since: str, filters: dict[str, str]) -> EurostatSeries:
        params = {"format": "JSON", "lang": "EN", "geo": geo, "sinceTimePeriod": since, **filters}
        url = f"{BASE_URL}/{dataset}"
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(url, params=params, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(url, params=params))
            payload = response.json()
            series = parse_jsonstat(payload, dataset=dataset, geo=geo)
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            # 413 = "ASYNCHRONOUS_RESPONSE" (consulta demasiado grande): no es dato.
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise EurostatError(f"{dataset}: HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise EurostatError(f"{dataset}: error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise EurostatError(f"{dataset}: respuesta no JSON") from exc
        except EurostatError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return series

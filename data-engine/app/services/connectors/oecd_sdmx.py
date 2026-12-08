"""API SDMX 3.0 de la OCDE (JSON publico, sin clave).

Licencia [leida 2026-12-08, https://www.oecd.org/en/about/terms-conditions.html,
seccion 3 Data]: "you can extract from, download, copy, adapt, print,
distribute, share and embed Data for any purpose, even for commercial use".
Obligacion: cita con formato OECD (año), (dataset), (fuente) DOI o URL
(accessed on (fecha)); la UI lleva esa cita. Si un dato es de un tercero hay
que pedir permiso al dueño: aqui solo se usan datos producidos por la OCDE.

Trampas medidas el 2026-12-08 que este conector NO esconde:
- Accept debe ser application/vnd.sdmx.data+json;version=2.0.0; con otra cosa
  (o con el parametro dimension_at_observation en snake_case) devuelve 403.
- El parametro es dimensionAtObservation (camelCase); el snake_case da 403.
- Sin clave de dimensiones en la URL la respuesta son ~1,2 MB con TODAS las
  combinaciones; con clave (paises y filtros en el path) son ~24 KB.
- Un id de dataflow equivocado devuelve 404 (no un JSON de error).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "oecd"
BASE_URL = "https://sdmx.oecd.org/public/rest/v1"
_HEADERS = {
    "User-Agent": "GerarAI-macro/1.0",
    "Accept": "application/vnd.sdmx.data+json;version=2.0.0",
}


class OecdError(Exception):
    """Respuesta de la OCDE inutilizable (HTTP, no JSON, formato)."""


@dataclass(frozen=True)
class OecdRow:
    """Una observacion: pais, periodo (p. ej. 2026-10) y valor (None = sin dato)."""

    iso3: str
    period: str
    value: float | None


def _num(raw: Any) -> float | None:
    """Numero -> float; null -> None, nunca 0; no numerico -> error."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    try:
        return float(str(raw))
    except (TypeError, ValueError) as exc:
        raise OecdError(f"valor no numerico de la OCDE: {raw!r}") from exc


def parse_observations(payload: Any) -> list[OecdRow]:
    """SDMX-JSON data 2.0 con dimensionAtObservation=AllDimensions -> filas."""
    try:
        ds = payload["data"]["dataSets"][0]
        dims = payload["data"]["structures"][0]["dimensions"]["observation"]
    except (TypeError, KeyError, IndexError) as exc:
        raise OecdError("formato inesperado de la OCDE (estructura SDMX)") from exc
    values = [[v["id"] for v in d.get("values", [])] for d in dims]
    names = [d["id"] for d in dims]
    if "REF_AREA" not in names or "TIME_PERIOD" not in names:
        raise OecdError("formato inesperado de la OCDE (faltan REF_AREA o TIME_PERIOD)")
    observations = ds.get("observations")
    if not isinstance(observations, dict):
        raise OecdError("formato inesperado de la OCDE (observations)")
    out = []
    for key, obs in observations.items():
        try:
            idx = [int(x) for x in key.split(":")]
            rec = dict(zip(names, [values[i][j] for i, j in enumerate(idx)], strict=True))
        except (ValueError, IndexError) as exc:
            raise OecdError(f"observacion ilegible de la OCDE: {key!r}") from exc
        if not isinstance(obs, list) or not obs:
            raise OecdError(f"observacion sin valor de la OCDE: {key!r}")
        out.append(OecdRow(iso3=str(rec["REF_AREA"]), period=str(rec["TIME_PERIOD"]), value=_num(obs[0])))
    return out


class OecdClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def _get(self, url: str, params: dict[str, Any]) -> Any:
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(url, params=params, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(url, params=params))
            if response.status_code != 200:
                registry.record_failure(REGISTRY_KEY, f"HTTP {response.status_code}")
                raise OecdError(f"HTTP {response.status_code}")
            payload = response.json()
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise OecdError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise OecdError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise OecdError("respuesta no JSON") from exc
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return payload

    async def latest_rows(self, flow: str, key: str, last_n: int) -> list[OecdRow]:
        """Ultimas N observaciones de un dataflow para la clave dada."""
        params = {"lastNObservations": last_n, "dimensionAtObservation": "AllDimensions"}
        payload = await self._get(f"{BASE_URL}/data/{flow}/{key}", params)
        return parse_observations(payload)

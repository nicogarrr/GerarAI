"""US Census Bureau (API ACS 1-year, clave por variable de entorno CENSUS_API_KEY).

Licencia [leida 2026-12-08]: terminos en
https://www.census.gov/data/developers/about/terms-of-service.html. La UI DEBE
mostrar verbatim: "This product uses the Census Bureau Data API but is not
endorsed or certified by the Census Bureau."

Trampas medidas el 2026-12-08 que este conector NO esconde:
- Sin clave responde HTTP 302 a /data/missing_key.html (no un JSON de error):
  un 3xx es error, no un dato.
- La respuesta es un array de arrays (cabecera + fila), no objetos: hay que
  mapear por nombre de variable.
- Los valores ausentes llegan como null o "-666666666": ausente = None, nunca 0.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "census"
BASE_URL = "https://api.census.gov/data"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}

_MISSING = "-666666666"  # codigo oficial de la ACS para "no disponible"


class CensusError(Exception):
    """Respuesta del Census inutilizable (3xx, error de texto, formato)."""


@dataclass(frozen=True)
class AcsRow:
    year: str
    values: dict[str, float | None]  # variable -> valor; ausente = None


def _valor(raw: Any) -> float | None:
    """"341784859" -> 341784859.0; null, "-666666666" o ausente -> None, nunca 0."""
    if raw is None:
        return None
    text = str(raw).replace(",", "").strip()
    if text in ("", _MISSING):
        return None
    try:
        value = float(text)
    except ValueError as exc:
        raise CensusError(f"valor ACS no numerico: {raw!r}") from exc
    return None if value < 0 else value


def parse_acs(payload: Any, *, year: str, variables: tuple[str, ...]) -> AcsRow:
    """JSON ACS (array de arrays) -> una fila {variable: valor}; nunca inventa."""
    if not isinstance(payload, list) or len(payload) < 2:
        raise CensusError("formato ACS inesperado (se esperaba cabecera + fila)")
    header = payload[0]
    if not isinstance(header, list):
        raise CensusError("cabecera ACS inesperada")
    values: dict[str, float | None] = {}
    for var in variables:
        if var not in header:
            raise CensusError(f"la respuesta no trae la variable {var}")
    row = payload[1]
    if not isinstance(row, list) or len(row) != len(header):
        raise CensusError("fila ACS inesperada")
    col = {name: i for i, name in enumerate(header)}
    for var in variables:
        values[var] = _valor(row[col[var]])
    return AcsRow(year=year, values=values)


def parse_dataset_modified(payload: Any) -> str | None:
    """JSON del dataset -> 'modified' como fecha ISO; ilegible -> None (no se inventa)."""
    try:
        modified = payload["dataset"][0]["modified"]
    except (KeyError, IndexError, TypeError):
        return None
    text = str(modified).strip()
    return text[:10] if len(text) >= 10 else None


class CensusClient:
    def __init__(self, client: httpx.AsyncClient | None = None, api_key: str | None = None) -> None:
        self.client = client
        self.api_key = api_key

    async def acs(self, year: str, variables: tuple[str, ...]) -> AcsRow:
        params = {"get": ",".join(("NAME",) + variables), "for": "us:1", "key": self.api_key or ""}
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            url = f"{BASE_URL}/{year}/acs/acs1"
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(url, params=params, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(url, params=params))
            if response.status_code != 200:
                # Medido 2026-12-08: sin clave responde 302 a missing_key.html.
                registry.record_failure(REGISTRY_KEY, f"HTTP {response.status_code}")
                raise CensusError(f"HTTP {response.status_code} (sin clave o clave invalida)")
            result = parse_acs(response.json(), year=year, variables=variables)
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise CensusError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise CensusError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise CensusError("respuesta no JSON") from exc
        except CensusError as exc:
            if not str(exc).startswith("HTTP"):
                registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return result

    async def dataset_modified(self, year: str) -> str | None:
        """Fecha 'modified' del dataset en el catalogo; error -> None (no bloquea)."""
        url = f"{BASE_URL}/{year}/acs/acs1.json"
        try:
            if self.client is not None:
                response = await self.client.get(url, headers=_HEADERS)
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await client.get(url)
            if response.status_code != 200:
                return None
            return parse_dataset_modified(response.json())
        except (httpx.HTTPError, ValueError):
            return None

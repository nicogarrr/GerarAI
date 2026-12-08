"""World Development Indicators del Banco Mundial (JSON publico, sin clave).

Licencia [leida 2026-12-08, https://datacatalog.worldbank.org/public-licenses]:
CC BY 4.0 por defecto en los datasets producidos por el Banco Mundial: copia,
modificacion y distribucion para cualquier fin, tambien comercial, con
atribucion e indicando si hubo cambios. La API sirve los valores publicados;
la UI los redondea para su visualizacion y la atribucion lo declara, con
enlace a la licencia.

Trampas medidas el 2026-12-08 que este conector NO esconde:
- El año mas reciente puede venir con value=null (p. ej. IPC de USA 2025):
  hay que quedarse con el año mas reciente NO nulo, no con el primero.
- Sin rango de fechas la respuesta pagina decadas de historia: pedir siempre
  date=AAAA:AAAA y comprobar que pages==1 (no truncar en silencio).
- Cuando no hay datos en el rango, la posicion 1 de la respuesta es None.
- Errores de parametro llegan como {"message": [...]} (no como datos).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "worldbank"
BASE_URL = "https://api.worldbank.org/v2"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


class WorldBankError(Exception):
    """Respuesta del Banco Mundial inutilizable (HTTP, no JSON, formato)."""


@dataclass(frozen=True)
class WbRow:
    """Un dato anual de un indicador para un pais; value None = no publicado."""

    iso3: str
    year: int
    value: float | None


def _num(raw: Any) -> float | None:
    """Numero JSON -> float; null -> None, nunca 0; no numerico -> error."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    try:
        return float(str(raw))
    except (TypeError, ValueError) as exc:
        raise WorldBankError(f"valor no numerico del Banco Mundial: {raw!r}") from exc


def parse_rows(payload: Any) -> list[WbRow]:
    """[meta, filas] del API v2 -> filas; [] cuando el rango no tiene datos."""
    if not isinstance(payload, list) or len(payload) != 2:
        raise WorldBankError("formato inesperado del Banco Mundial (no es [meta, filas])")
    meta, rows = payload
    if not isinstance(meta, dict) or "message" in meta or "total" not in meta:
        raise WorldBankError("el Banco Mundial devolvio un mensaje de error, no datos")
    if meta.get("pages") != 1:
        raise WorldBankError(f"respuesta paginada (pages={meta.get('pages')}): rango demasiado amplio")
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise WorldBankError("formato inesperado del Banco Mundial (filas no lista)")
    out = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("countryiso3code") or not r.get("date"):
            raise WorldBankError(f"fila incompleta del Banco Mundial: {r!r}")
        out.append(
            WbRow(iso3=str(r["countryiso3code"]), year=int(str(r["date"])), value=_num(r.get("value")))
        )
    return out


class WorldBankClient:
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
                raise WorldBankError(f"HTTP {response.status_code}")
            payload = response.json()
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise WorldBankError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise WorldBankError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise WorldBankError("respuesta no JSON") from exc
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return payload

    async def latest_rows(
        self, indicator: str, countries: tuple[str, ...], start_year: int, end_year: int
    ) -> list[WbRow]:
        """Filas anuales de UN indicador para varios paises en una sola llamada.

        [medido] /country/ESP;USA;.../indicator/X?format=json&per_page=100&
        date=AAAA:AAAA devuelve todos los paises en una pagina.
        """
        params = {
            "format": "json",
            "per_page": 100,
            "date": f"{start_year}:{end_year}",
        }
        payload = await self._get(f"{BASE_URL}/country/{';'.join(countries)}/indicator/{indicator}", params)
        return parse_rows(payload)

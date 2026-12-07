"""BCE Data Portal (API SDMX, CSV, sin clave): tipos y curva del euro.

Condiciones del BCE [leidas 2026-12-08, https://www.ecb.europa.eu/services/disclaimer/html/index.en.html]:
uso libre si el dato se reproduce fielmente, se cita al BCE como fuente y se
indica si el usuario lo modifica (p. ej. un crecimiento calculado). Este
conector devuelve el valor publicado sin calcular nada.
"""

from __future__ import annotations

import csv
import io
import time
from dataclasses import dataclass

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "ecb_data"
BASE_URL = "https://data-api.ecb.europa.eu/service/data"
_HEADERS = {"User-Agent": "GerarAI/0.1 (+mailto:contact@example.com)", "Accept": "text/csv"}


class EcbDataError(Exception):
    """Respuesta del BCE inutilizable (CSV sin columnas, clave distinta, valor ilegible)."""


@dataclass(frozen=True)
class EcbObservation:
    key: str
    period: str  # "2026-12-04" (diaria), "2026-11" (mensual) o fecha del cambio
    value: float
    status: str | None


def parse_csv(text: str, *, key: str) -> list[EcbObservation]:
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or not {"KEY", "TIME_PERIOD", "OBS_VALUE"} <= set(rows[0]):
        raise EcbDataError(f"{key}: CSV sin las columnas esperadas")
    out = []
    for row in rows:
        if row["KEY"] != key:
            raise EcbDataError(f"{key}: la respuesta trae otra serie ({row['KEY']})")
        raw = (row["OBS_VALUE"] or "").strip()
        if not raw:
            continue  # observacion sin valor: no existe, no se rellena
        try:
            value = float(raw)
        except ValueError as exc:
            raise EcbDataError(f"{key}: valor ilegible") from exc
        out.append(EcbObservation(key, row["TIME_PERIOD"], value, row.get("OBS_STATUS") or None))
    out.sort(key=lambda o: o.period)
    return out


class EcbDataClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def last(self, flow: str, series_key: str, n: int = 3) -> list[EcbObservation]:
        url = f"{BASE_URL}/{flow}/{series_key}"
        params = {"lastNObservations": str(n), "format": "csvdata"}
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(url, params=params, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(url, params=params))
            observations = parse_csv(response.text, key=f"{flow}.{series_key}")
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise EcbDataError(f"{flow}: HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise EcbDataError(f"{flow}: error de red") from exc
        except EcbDataError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return observations

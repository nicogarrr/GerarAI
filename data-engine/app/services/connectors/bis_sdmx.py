"""BIS Data Portal (API SDMX v2, CSV, sin clave): tipos oficiales WS_CBPOL.

Terminos del BIS [leidos 2026-12-14, https://data.bis.org/help/legal]:
uso de las estadisticas sin restriccion si se cita al BIS como fuente, no
se sugiere respaldo, las traducciones se declaran no oficiales y, en un
producto comercial, su inclusion no supone cargo adicional a los usuarios.
Por esa clausula comercial el panel de Mercados lo sirve tras flag propio
apagado por defecto (FREE_SOURCES_BIS_POLICY_RATES_ENABLED); este conector
solo devuelve el valor publicado, sin calcular nada.

Forma medida el 2026-12-14 contra la API publica (D.US,
lastNObservations=5, format=csv): columnas FREQ, REF_AREA, UNIT_MEASURE,
..., TIME_PERIOD, OBS_VALUE, OBS_STATUS; ultimo periodo 2026-12-08.
Con Accept generico la API devuelve SDMX-ML; format=csv fija el CSV.
"""

from __future__ import annotations

import csv
import io
import time
from dataclasses import dataclass

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "bis"
BASE_URL = "https://stats.bis.org/api/v2/data/dataflow/BIS"
FLOW = "WS_CBPOL"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "text/csv"}


class BisError(Exception):
    """Respuesta del BIS inutilizable (HTTP, CSV sin columnas, otra area, valor ilegible)."""


@dataclass(frozen=True)
class BisObservation:
    ref_area: str
    period: str  # "2026-12-08" (diaria, fin de periodo)
    value: float
    status: str | None


def parse_csv(text: str, *, ref_area: str) -> list[BisObservation]:
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or not {"FREQ", "REF_AREA", "TIME_PERIOD", "OBS_VALUE"} <= set(rows[0]):
        raise BisError(f"{ref_area}: CSV sin las columnas esperadas")
    out = []
    for row in rows:
        if row["FREQ"] != "D" or row["REF_AREA"] != ref_area:
            raise BisError(f"{ref_area}: la respuesta trae otra serie ({row['FREQ']}.{row['REF_AREA']})")
        raw = (row["OBS_VALUE"] or "").strip()
        if not raw:
            continue  # observacion sin valor: no existe, no se rellena
        try:
            value = float(raw)
        except ValueError as exc:
            raise BisError(f"{ref_area}: valor ilegible") from exc
        out.append(BisObservation(ref_area, row["TIME_PERIOD"], value, row.get("OBS_STATUS") or None))
    out.sort(key=lambda o: o.period)
    return out


class BisClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def policy_rates(self, ref_area: str, n: int = 5) -> list[BisObservation]:
        """Ultimas N observaciones diarias del tipo oficial de un area."""
        url = f"{BASE_URL}/{FLOW}/1.0/D.{ref_area}"
        params = {"lastNObservations": str(n), "format": "csv"}
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(
                    lambda: self.client.get(url, params=params, headers=_HEADERS)
                )
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(url, params=params))
            if response.status_code != 200:
                raise BisError(f"{ref_area}: HTTP {response.status_code}")
            observations = parse_csv(response.text, ref_area=ref_area)
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise BisError(f"{ref_area}: HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise BisError(f"{ref_area}: error de red") from exc
        except BisError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return observations

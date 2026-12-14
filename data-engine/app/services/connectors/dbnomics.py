"""DBnomics Web API v22 (JSON publico, sin clave): espejo de proveedores.

DBnomics no concede derechos sobre las series: cada una conserva los
terminos de su proveedor original. Por eso este conector solo lee series
verificadas una a una (hoy: FMI WEO, ver dbnomics_macro_service) y valida
que la respuesta es exactamente el proveedor/dataset/serie pedidos; una
serie distinta es error, nunca un sustituto silencioso.

Contrato medido en la documentacion publica (docs.db.nomics.world/web-api,
leida 2026-12-14): GET /v22/series/{provider}/{dataset}/{series_code}
?observations=1&metadata=0 devuelve {"series": {"docs": [{provider_code,
dataset_code, series_code, period: [...], value: [...], indexed_at}]}}.
El dataset admite el codigo reservado "latest" (WEO:latest), que la API
resuelve con una redireccion temporal al vintage vigente: hay que seguirla.
Los valores ausentes llegan como "NA", nunca como cero.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "dbnomics"
BASE_URL = "https://api.db.nomics.world/v22"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


class DbnomicsError(Exception):
    """Respuesta de DBnomics inutilizable (HTTP, no JSON, otra serie, formato)."""


@dataclass(frozen=True)
class DbnomicsObservation:
    period: str  # "2025" (anual en WEO)
    value: float


@dataclass(frozen=True)
class DbnomicsSeries:
    provider_code: str
    dataset_code: str
    series_code: str
    indexed_at: str | None
    observations: tuple[DbnomicsObservation, ...]


def _num(raw: Any) -> float | None:
    """Numero -> float; "NA"/null -> None (ausente, nunca 0); resto -> error."""
    if raw is None or raw == "NA":
        return None
    if isinstance(raw, bool):
        raise DbnomicsError(f"valor no numerico de DBnomics: {raw!r}")
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        try:
            value = float(str(raw))
        except (TypeError, ValueError) as exc:
            raise DbnomicsError(f"valor no numerico de DBnomics: {raw!r}") from exc
    if not math.isfinite(value):
        raise DbnomicsError(f"valor no finito de DBnomics: {raw!r}")
    return value


def parse_series(payload: Any, *, provider: str, dataset_prefix: str, series_code: str) -> DbnomicsSeries:
    try:
        docs = payload["series"]["docs"]
    except (TypeError, KeyError) as exc:
        raise DbnomicsError("formato inesperado de DBnomics (series.docs)") from exc
    if not isinstance(docs, list) or len(docs) != 1 or not isinstance(docs[0], dict):
        raise DbnomicsError("DBnomics no devuelve exactamente una serie")
    doc = docs[0]
    if doc.get("provider_code") != provider:
        raise DbnomicsError(f"otro proveedor: {doc.get('provider_code')!r}")
    dataset_code = doc.get("dataset_code")
    if not isinstance(dataset_code, str) or not (
        dataset_code == dataset_prefix or dataset_code.startswith(dataset_prefix + ":")
    ):
        raise DbnomicsError(f"otro dataset: {dataset_code!r}")
    returned_code = doc.get("series_code")
    # El codigo devuelto puede llevar sufijo de unidad (p. ej. .pcent_gdp).
    if not isinstance(returned_code, str) or not (
        returned_code == series_code or returned_code.startswith(series_code + ".")
    ):
        raise DbnomicsError(f"otra serie: {returned_code!r}")
    periods, values = doc.get("period"), doc.get("value")
    if not isinstance(periods, list) or not isinstance(values, list) or len(periods) != len(values):
        raise DbnomicsError("periodos y valores de DBnomics no cuadran")
    observations = []
    for period, raw in zip(periods, values, strict=True):
        value = _num(raw)
        if value is None:
            continue  # ausente declarado: no existe, no se rellena
        observations.append(DbnomicsObservation(str(period), value))
    observations.sort(key=lambda o: o.period)
    indexed_at = doc.get("indexed_at")
    return DbnomicsSeries(
        provider_code=provider,
        dataset_code=dataset_code,
        series_code=returned_code,
        indexed_at=indexed_at if isinstance(indexed_at, str) else None,
        observations=tuple(observations),
    )


class DbnomicsClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def series(self, provider: str, dataset: str, series_code: str) -> DbnomicsSeries:
        """Una serie exacta; dataset puede ser "WEO:latest" (sigue la redireccion)."""
        url = f"{BASE_URL}/series/{provider}/{dataset}/{series_code}"
        params = {"observations": "1", "metadata": "0"}
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(
                    lambda: self.client.get(
                        url, params=params, headers=_HEADERS, follow_redirects=True
                    )
                )
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(
                        lambda: client.get(url, params=params, follow_redirects=True)
                    )
            if response.status_code != 200:
                raise DbnomicsError(f"{series_code}: HTTP {response.status_code}")
            payload = response.json()
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise DbnomicsError(f"{series_code}: HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise DbnomicsError(f"{series_code}: error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise DbnomicsError(f"{series_code}: respuesta no JSON") from exc
        try:
            series = parse_series(
                payload,
                provider=provider,
                dataset_prefix=dataset.split(":")[0],
                series_code=series_code,
            )
        except DbnomicsError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return series

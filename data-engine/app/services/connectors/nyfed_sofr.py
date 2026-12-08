"""SOFR y medias SOFR de la Reserva Federal de Nueva York (JSON publico, sin clave).

Licencia [leida 2026-12-08, https://www.newyorkfed.org/privacy/termsofuse]:
licencia no exclusiva "to use, copy, and distribute Content for your personal
or business purposes" (incluye datos via API). Condiciones: atribucion con el
formato oficial, contenido sin modificar, sin implicar respaldo del NY Fed y
sin usar su nombre con fines comerciales. La UI lleva la atribucion verbatim.

Trampas medidas el 2026-12-08 que este conector NO esconde:
- /sofr/search.json SIN startDate/endDate devuelve {"refRates": []} (no un
  error): pedir siempre rango de fechas explicito.
- /sofrai/search.json si acepta limit=N sin fechas.
- Los tipos llegan como numeros JSON; un campo que falta es ausente (None),
  nunca 0.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "nyfed"
BASE_URL = "https://markets.newyorkfed.org/api/rates/secured"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


class NyfedError(Exception):
    """Respuesta del NY Fed inutilizable (HTTP, no JSON, formato)."""


@dataclass(frozen=True)
class SofrSnapshot:
    """Ultimo dato publicado: tipo SOFR diario y medias SOFRAI 30/90/180."""

    sofr_date: date | None
    sofr_rate: float | None
    averages_date: date | None
    average_30: float | None
    average_90: float | None
    average_180: float | None


def _num(raw: Any) -> float | None:
    """Numero JSON -> float; ausente/null -> None, nunca 0; no numerico -> error."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    try:
        return float(str(raw))
    except (TypeError, ValueError) as exc:
        raise NyfedError(f"tipo no numerico del NY Fed: {raw!r}") from exc


def _fecha(raw: Any) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError as exc:
        raise NyfedError(f"fecha ilegible del NY Fed: {raw!r}") from exc


def _ultimo(payload: Any, type_esperado: str) -> dict[str, Any] | None:
    """{"refRates": [...]} -> la entrada de fecha maxima del tipo pedido."""
    if not isinstance(payload, dict) or not isinstance(payload.get("refRates"), list):
        raise NyfedError("formato inesperado del NY Fed (falta refRates)")
    entries = [e for e in payload["refRates"] if isinstance(e, dict) and e.get("type") == type_esperado]
    if not entries:
        return None
    return max(entries, key=lambda e: str(e.get("effectiveDate", "")))


class NyfedClient:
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
                raise NyfedError(f"HTTP {response.status_code}")
            payload = response.json()
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise NyfedError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise NyfedError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise NyfedError("respuesta no JSON") from exc
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return payload

    async def latest_sofr(self, today: date) -> tuple[date | None, float | None]:
        """Ultimo SOFR diario; siempre con rango explicito [medido: sin rango, vacio]."""
        params = {
            "startDate": (today - timedelta(days=10)).isoformat(),
            "endDate": today.isoformat(),
            "type": "rate",
        }
        entry = _ultimo(await self._get(f"{BASE_URL}/sofr/search.json", params), "SOFR")
        if entry is None:
            return None, None
        return _fecha(entry.get("effectiveDate")), _num(entry.get("percentRate"))

    async def latest_averages(self) -> tuple[date | None, float | None, float | None, float | None]:
        """Ultimas medias SOFRAI 30/90/180 (limit=5 cubre un fin de semana largo)."""
        entry = _ultimo(
            await self._get(f"{BASE_URL}/sofrai/search.json", {"type": "rate", "limit": 5}), "SOFRAI"
        )
        if entry is None:
            return None, None, None, None
        return (
            _fecha(entry.get("effectiveDate")),
            _num(entry.get("average30day")),
            _num(entry.get("average90day")),
            _num(entry.get("average180day")),
        )

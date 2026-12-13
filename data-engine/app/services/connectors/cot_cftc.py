"""CFTC COT (dataset Socrata 6dca-aqww, "Legacy - Futures Only", sin clave).

Licencia [leida 2026-12-08, https://www.cftc.gov/WebPolicy/index.htm]: la
informacion que publica la CFTC es informacion publica del Gobierno de
EE. UU. y puede copiarse y distribuirse; la CFTC pide que se la reconozca
como fuente. La UI cita "CFTC".

Calendario [leido 2026-12-08, https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm]:
el informe COT se publica cada viernes a las 15:30 ET con las posiciones del
martes de esa semana.

Medido 2026-12-08 contra el dataset en vivo:
- Ultimo informe: 2026-12-01, 383 mercados.
- Los numeros llegan como TEXTO JSON ("282034"); un valor ausente llega SIN la
  clave, no como null ni como 0.
- ``cftc_contract_market_code`` distingue mercados que comparten nombre
  comercial (p. ej. WTI fisico NYMEX 067651 frente a WTI financiero 06765A);
  por eso la seleccion es por codigo, nunca por nombre.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "cot_cftc"
RESOURCE_URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}

_SELECT = (
    "report_date_as_yyyy_mm_dd,cftc_contract_market_code,market_and_exchange_names,"
    "open_interest_all,noncomm_positions_long_all,noncomm_positions_short_all"
)


class CotCftcError(Exception):
    """Respuesta de la CFTC inutilizable (formato, codigo ausente, no JSON)."""


@dataclass(frozen=True)
class CotRecord:
    """Una fila del informe: un mercado en una fecha de informe (martes)."""

    market_code: str
    market_name: str  # tal como lo publica la CFTC, en ingles y mayusculas
    report_date: date
    open_interest: int | None
    nc_long: int | None  # largos no comerciales, en contratos
    nc_short: int | None  # cortos no comerciales, en contratos


def _numero(row: dict[str, Any], key: str) -> int | None:
    """Un numero publicado como texto; ausente = None, nunca 0 inventado."""
    raw = row.get(key)
    if raw is None:
        return None
    if type(raw) is int and raw >= 0:
        return raw
    if isinstance(raw, str) and re.fullmatch(r"[0-9]+", raw):
        try:
            return int(raw)
        except ValueError:
            pass
    raise CotCftcError(f"{key} no es un entero no negativo")


def parse_records(payload: Any) -> list[CotRecord]:
    """Lista de filas Socrata -> registros. Cualquier otra forma es error."""
    if not isinstance(payload, list):
        raise CotCftcError("la respuesta no es una lista de filas")
    records = []
    for row in payload:
        if not isinstance(row, dict):
            raise CotCftcError("fila que no es un objeto")
        code = row.get("cftc_contract_market_code")
        raw_date = row.get("report_date_as_yyyy_mm_dd")
        if not code or not raw_date:
            raise CotCftcError("fila sin codigo de mercado o fecha de informe")
        try:
            day = date.fromisoformat(str(raw_date)[:10])
        except ValueError as exc:
            raise CotCftcError(f"fecha de informe ilegible: {raw_date!r}") from exc
        records.append(
            CotRecord(
                market_code=str(code),
                market_name=str(row.get("market_and_exchange_names") or ""),
                report_date=day,
                open_interest=_numero(row, "open_interest_all"),
                nc_long=_numero(row, "noncomm_positions_long_all"),
                nc_short=_numero(row, "noncomm_positions_short_all"),
            )
        )
    return records


class CotCftcClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def latest(self, market_codes: tuple[str, ...], *, limit: int = 100) -> list[CotRecord]:
        """Ultimas filas de los mercados pedidos, de informe mas reciente a mas antiguo."""
        codes = ",".join(f"'{code}'" for code in market_codes)
        params = {
            "$select": _SELECT,
            "$where": f"cftc_contract_market_code in({codes})",
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": str(limit),
        }
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(RESOURCE_URL, params=params, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(RESOURCE_URL, params=params))
            records = parse_records(response.json())
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise CotCftcError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise CotCftcError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise CotCftcError("respuesta no JSON") from exc
        except CotCftcError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return records

"""BEA (API NIPA, clave por variable de entorno BEA_API_KEY).

Licencia [leida 2026-12-08]: estadisticas oficiales del Gobierno de EE. UU.,
copiables con cita (pagina "about" de bea.gov, leida en la revision de
fuentes del 2026-12-08); la API y sus datasets se describen en
https://apps.bea.gov/api/signup/. La UI cita "BEA".

Dos trampas medidas el 2026-12-08 que este conector NO esconde:
- El parametro LineNumber se IGNORA: la API devuelve TODA la tabla con varias
  metricas por linea. La serie hay que fijar por LineNumber + SeriesCode en
  cliente (p. ej. T10101 linea 1 A191RL = variacion del PIB real).
- Sin clave (o clave invalida) responde HTTP 200 con CUERPO VACIO, no un 403
  ni un JSON de error: un cuerpo vacio es error, no un dato.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "bea"
BASE_URL = "https://apps.bea.gov/api/data/"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


class BeaError(Exception):
    """Respuesta de la BEA inutilizable (vacia, con nodo Error, formato)."""


@dataclass(frozen=True)
class BeaPoint:
    period: str  # "2026Q3" o "2024", tal como lo publica la BEA
    value: float | None


@dataclass(frozen=True)
class BeaSeries:
    table: str
    line: str
    series: str
    revised: str | None  # "November 25, 2026", de la nota oficial de la tabla
    points: list[BeaPoint]  # orden cronologico


def _valor(raw: Any) -> float | None:
    """"33,056,203" -> 33056203.0; "(NA)", "-" o ausente -> None, nunca 0."""
    if raw is None:
        return None
    text = str(raw).replace(",", "").strip()
    if text in ("", "(NA)", "-", "--"):
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise BeaError(f"DataValue no numerico: {raw!r}") from exc


def _orden_periodo(period: str) -> tuple[int, int]:
    p = period.replace("-", "")
    if "Q" in p:
        y, q = p.split("Q")
        return (int(y), int(q))
    return (int(p), 0)


def parse_nipa(payload: dict[str, Any], *, table: str, line: str, series: str) -> BeaSeries:
    """JSON NIPA -> UNA serie (linea + SeriesCode); el resto de filas se ignoran."""
    try:
        results = payload["BEAAPI"]["Results"]
    except (KeyError, TypeError) as exc:
        raise BeaError("formato BEAAPI inesperado") from exc
    error = results.get("Error") if isinstance(results, dict) else None
    if error:
        raise BeaError(f"la API devuelve Error: {error}")
    rows = results.get("Data")
    if not isinstance(rows, list):
        raise BeaError("sin lista Data")
    revised = None
    for note in results.get("Notes") or []:
        if isinstance(note, dict) and note.get("NoteRef") == table:
            text = str(note.get("NoteText") or "")
            if "LastRevised:" in text:
                revised = text.rsplit("LastRevised:", 1)[1].strip()
    points = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("LineNumber")) != line or row.get("SeriesCode") != series:
            continue
        period = row.get("TimePeriod")
        if not period:
            raise BeaError("fila sin TimePeriod")
        points.append(BeaPoint(period=str(period), value=_valor(row.get("DataValue"))))
    points.sort(key=lambda p: _orden_periodo(p.period))
    return BeaSeries(table=table, line=line, series=series, revised=revised, points=points)


class BeaClient:
    def __init__(self, client: httpx.AsyncClient | None = None, api_key: str | None = None) -> None:
        self.client = client
        self.api_key = api_key

    async def nipa(self, table: str, *, line: str, series: str, frequency: str, years: str) -> BeaSeries:
        params = {
            "UserID": self.api_key or "",
            "method": "GetData",
            "datasetname": "NIPA",
            "TableName": table,
            "Frequency": frequency,
            "Year": years,
            "ResultFormat": "JSON",
        }
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(BASE_URL, params=params, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(BASE_URL, params=params))
            if not response.content:
                # Medido 2026-12-08: sin clave valida responde 200 con cuerpo vacio.
                raise BeaError("respuesta vacia (sin clave o clave invalida)")
            result = parse_nipa(response.json(), table=table, line=line, series=series)
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise BeaError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise BeaError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise BeaError("respuesta no JSON") from exc
        except BeaError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return result

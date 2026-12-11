"""BLS Public Data API v1 (sin clave): CPI, paro y empleo no agricola de EE. UU.

Licencia [leida 2026-12-08, https://www.bls.gov/developers/termsOfService.htm]:
uso libre con tres condiciones que la UI cumple: citar la FECHA DE CONSULTA,
declarar que "BLS.gov cannot vouch for the data or analyses derived from these
data after the data have been retrieved from BLS.gov", y no usar el logo ni
modificar el contenido citando a BLS como fuente.

Trampas medidas el 2026-12-08 que este conector NO esconde:
- Cuota v1 sin clave: 25 consultas al dia (la API responde HTTP 200 con
  status REQUEST_NOT_PROCESSED al agotarla): es un error, no un dato.
- Un mes sin valor se publica como "-" (p. ej. cierre de gobierno): es dato
  ausente (None), nunca 0, y no se rellena con el mes anterior.
- period "M13" es la media anual, no un mes: se descarta.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "bls"
BASE_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


class BlsError(Exception):
    """Respuesta de BLS inutilizable (cuota, formato, estado distinto de REQUEST_SUCCEEDED)."""


@dataclass(frozen=True)
class BlsPoint:
    period: str  # "2026-10"
    value: float | None
    preliminary: bool  # nota "P" de BLS (dato preliminar)


def _num(raw: Any) -> float | None:
    """Numero publicado o None. nan/inf NO son datos: se tratan como ausentes."""
    try:
        value = float(str(raw).strip().replace(",", ""))
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def parse_series(payload: Any) -> dict[str, list[BlsPoint]]:
    """{seriesID: puntos en orden cronologico}; levanta BlsError si no es REQUEST_SUCCEEDED."""
    if not isinstance(payload, dict) or payload.get("status") != "REQUEST_SUCCEEDED":
        msg = payload.get("message") if isinstance(payload, dict) else None
        raise BlsError(f"BLS no proceso la consulta: {msg or 'formato inesperado'}")
    try:
        series = payload["Results"]["series"]
    except (KeyError, TypeError) as exc:
        raise BlsError("formato inesperado de BLS (sin Results.series)") from exc
    # El estado puede ser válido con carga malformada (series null, elementos
    # que no son objetos): se normaliza a BlsError, nunca se rompe la ruta.
    if not isinstance(series, list):
        raise BlsError("formato inesperado de BLS (Results.series no es una lista)")
    out: dict[str, list[BlsPoint]] = {}
    for s in series:
        if not isinstance(s, dict) or not isinstance(s.get("data"), list) or s.get("seriesID") is None:
            raise BlsError("formato inesperado de BLS (serie malformada)")
        points = []
        for row in s["data"]:
            if not isinstance(row, dict) or row.get("year") is None:
                continue  # fila irreconocible: se ignora, nunca se rompe la ruta
            m = re.fullmatch(r"M(0[1-9]|1[0-2])", str(row.get("period", "")))
            if not m:  # M13 = media anual, S01... = semestres: no es un mes
                continue
            notes = row.get("footnotes")
            if notes is None:
                notes = []
            elif not isinstance(notes, list):
                # 0, false, "", {} u otro tipo: esquema sospechoso, fail-closed;
                # aceptarlos marcaría el punto como no preliminar en silencio.
                raise BlsError("formato inesperado de BLS (footnotes no es una lista)")
            prelim = any(isinstance(n, dict) and n.get("code") == "P" for n in notes)
            points.append(BlsPoint(f"{row['year']}-{m.group(1)}", _num(row.get("value")), prelim))
        out[str(s["seriesID"])] = sorted(points, key=lambda p: p.period)
    return out


class BlsClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def series(
        self, series_ids: list[str], start_year: int, end_year: int
    ) -> dict[str, list[BlsPoint]]:
        body = {"seriesid": series_ids, "startyear": str(start_year), "endyear": str(end_year)}
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(
                    lambda: self.client.post(BASE_URL, json=body, headers=_HEADERS)
                )
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.post(BASE_URL, json=body))
            if response.status_code != 200:
                registry.record_failure(REGISTRY_KEY, f"HTTP {response.status_code}")
                raise BlsError(f"HTTP {response.status_code}")
            parsed = parse_series(response.json())
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise BlsError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise BlsError("error de red") from exc
        except ValueError as exc:
            registry.record_failure(REGISTRY_KEY, "respuesta no JSON")
            raise BlsError("respuesta no JSON") from exc
        except BlsError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return parsed

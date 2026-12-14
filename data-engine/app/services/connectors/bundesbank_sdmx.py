"""Deutsche Bundesbank (API SDMX REST sin clave): rendimiento del Bund 10a.

Licencia [comprobada 2026-12-14]: las estadisticas publicas del ESCB se
reutilizan gratis citando la fuente y sin modificar estadisticas ni
metadatos; el reuso libre NO cubre datos de terceros sin permiso del
originador. Por eso solo se sirve una serie propia del Bundesbank (BBSIS,
rendimiento derivado de la estructura temporal de valores federales); el
IPC aleman de la misma API es dato de Destatis (BBK_COMM_SRC) y queda
fuera hasta acreditar ese permiso.

Forma medida el 2026-12-14 contra api.statistiken.bundesbank.de
(format=sdmx_csv, lastNObservations=5): CSV con ``;``, BOM, columnas
TIME_PERIOD/OBS_VALUE/BBK_ID/BBK_UNIT; ultimo periodo 2026-12-11, 3,18 %
(BBK_UNIT=PROZENT). Sin clave ni registro.
"""

from __future__ import annotations

import csv
import io
import time
from dataclasses import dataclass

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "bundesbank"
BASE_URL = "https://api.statistiken.bundesbank.de/rest/data"
FLOW_BUND_10Y = "BBSIS"
KEY_BUND_10Y = "D.I.ZAR.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "text/csv"}


class BundesbankError(Exception):
    """Respuesta del Bundesbank inutilizable (HTTP, otra serie, valor ilegible)."""


@dataclass(frozen=True)
class BundesbankObservation:
    series_id: str
    period: str  # "2026-12-11" (diaria)
    value: float


def parse_csv(text: str, *, flow: str = FLOW_BUND_10Y, key: str = KEY_BUND_10Y) -> list[BundesbankObservation]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=";"))
    expected_id = f"{flow}.{key}"
    if not rows or not {"TIME_PERIOD", "OBS_VALUE", "BBK_ID", "BBK_UNIT"} <= set(rows[0]):
        raise BundesbankError(f"{expected_id}: CSV sin las columnas esperadas")
    out = []
    for row in rows:
        if row["BBK_ID"] != expected_id:
            raise BundesbankError(f"{expected_id}: la respuesta trae otra serie ({row['BBK_ID']})")
        if row["BBK_UNIT"] != "PROZENT":
            raise BundesbankError(f"{expected_id}: unidad inesperada ({row['BBK_UNIT']})")
        raw = (row["OBS_VALUE"] or "").strip()
        if not raw:
            continue  # observacion sin valor: no existe, no se rellena
        try:
            value = float(raw)
        except ValueError as exc:
            raise BundesbankError(f"{expected_id}: valor ilegible") from exc
        out.append(BundesbankObservation(expected_id, row["TIME_PERIOD"], value))
    out.sort(key=lambda o: o.period)
    return out


class BundesbankClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def bund_10y(self, n: int = 10) -> list[BundesbankObservation]:
        """Ultimas N observaciones diarias del rendimiento del Bund a 10 anos."""
        url = f"{BASE_URL}/{FLOW_BUND_10Y}/{KEY_BUND_10Y}"
        params = {"format": "sdmx_csv", "lastNObservations": str(n)}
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
                raise BundesbankError(f"Bund 10a: HTTP {response.status_code}")
            observations = parse_csv(response.text)
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise BundesbankError(f"Bund 10a: HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise BundesbankError("Bund 10a: error de red") from exc
        except BundesbankError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return observations

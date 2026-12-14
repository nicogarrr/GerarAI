"""Bank of England Database (IADB, CSV sin clave): Bank Rate oficial IUDBEDR.

Licencia [comprobada 2026-12-14]: los datos de la Database se reproducen
bajo la UK Open Government Licence v3.0 citando la fuente («Contains public
sector information licensed under the Open Government Licence v3.0. Source:
Bank of England Database.»). Excepciones que NO se sirven aqui: series de
tipo de cambio de terceros excluidas de la OGL y SONIA, que exige la linea
de atribucion propia del Banco. Solo se pide IUDBEDR (tipo oficial, dato
propio del Banco).

Forma medida el 2026-12-14 contra el endpoint publico (csv.x=yes,
CSVF=TN, UsingCodes=Y): cabecera ``DATE,IUDBEDR`` y filas
``01 Dec 2026,4`` (ultimo periodo 2026-12-11, 4 %). Sin clave ni registro.
"""

from __future__ import annotations

import csv
import io
import time
from dataclasses import dataclass
from datetime import date, timedelta

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "boe"
BASE_URL = "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
SERIES_BANK_RATE = "IUDBEDR"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "text/csv"}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MONTH_NUM = {name: i + 1 for i, name in enumerate(_MONTHS)}


class BoeError(Exception):
    """Respuesta del BoE inutilizable (HTTP, CSV sin la serie, valor ilegible)."""


@dataclass(frozen=True)
class BoeObservation:
    series: str
    period: str  # "2026-12-11" (diaria)
    value: float


def _parse_period(raw: str) -> str:
    parts = raw.strip().split()
    if len(parts) != 3 or parts[1] not in _MONTH_NUM:
        raise BoeError(f"periodo ilegible: {raw!r}")
    try:
        return date(int(parts[2]), _MONTH_NUM[parts[1]], int(parts[0])).isoformat()
    except ValueError as exc:
        raise BoeError(f"periodo ilegible: {raw!r}") from exc


def parse_csv(text: str, *, series: str = SERIES_BANK_RATE) -> list[BoeObservation]:
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows or not {"DATE", series} <= set(rows[0]):
        raise BoeError(f"{series}: CSV sin las columnas esperadas")
    out = []
    for row in rows:
        raw = (row[series] or "").strip()
        if not raw:
            continue  # observacion sin valor: no existe, no se rellena
        try:
            value = float(raw)
        except ValueError as exc:
            raise BoeError(f"{series}: valor ilegible") from exc
        out.append(BoeObservation(series, _parse_period(row["DATE"] or ""), value))
    out.sort(key=lambda o: o.period)
    return out


class BoeClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def bank_rate(self, today: date, days: int = 45) -> list[BoeObservation]:
        """Bank Rate diario de los ultimos ``days`` dias (ventana acotada)."""
        start = today - timedelta(days=days)
        params = {
            "csv.x": "yes",
            "Datefrom": f"{start.day:02d}/{_MONTHS[start.month - 1]}/{start.year}",
            "Dateto": "now",
            "SeriesCodes": SERIES_BANK_RATE,
            "CSVF": "TN",
            "UsingCodes": "Y",
            "VPD": "Y",
            "VFD": "N",
        }
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(
                    lambda: self.client.get(BASE_URL, params=params, headers=_HEADERS)
                )
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(BASE_URL, params=params))
            if response.status_code != 200:
                raise BoeError(f"{SERIES_BANK_RATE}: HTTP {response.status_code}")
            observations = parse_csv(response.text)
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise BoeError(f"{SERIES_BANK_RATE}: HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise BoeError(f"{SERIES_BANK_RATE}: error de red") from exc
        except BoeError as exc:
            registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return observations

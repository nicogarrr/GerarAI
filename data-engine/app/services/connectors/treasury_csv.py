"""Curva de tipos del Tesoro de EE. UU. (CSV oficial diario, sin clave).

Licencia [leida 2026-12-08]: datos publicos del Gobierno de EE. UU.; la
documentacion de Fiscal Data declara los datos "free, without restriction ...
for non-commercial or commercial purposes"
(https://fiscaldata.treasury.gov/api-documentation/). El CSV se publica en
https://home.treasury.gov/resource-center/data-chart-center/interest-rates/
(daily_treasury_yield_curve).

Trampas medidas el 2026-12-08 que este conector NO esconde:
- El CSV es por ANO en la URL (field_tdr_date_value): un ano sin datos no es
  error de red, es curva vacia.
- El orden es descendente (ultima fecha primero) pero NO se asume: se toma la
  fila de fecha maxima.
- Cabecera con nombres de plazo ("10 Yr", "1.5 Month"): se mapea por nombre
  exacto; una cabecera distinta es error, no un cero.
- Fechas en formato US MM/DD/YYYY y celdas vacias = dato ausente (None, no 0).
"""

from __future__ import annotations

import csv
import time
from dataclasses import dataclass
from datetime import date
from io import StringIO

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

REGISTRY_KEY = "treasury"
_CSV_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
    "&field_tdr_date_value={year}&page&_format=csv"
)
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "text/csv"}


class TreasuryError(Exception):
    """CSV del Tesoro inutilizable (HTTP, no CSV, cabecera o formato)."""


@dataclass(frozen=True)
class YieldCurveRow:
    record_date: date
    values: dict[str, float | None]  # plazo ("10 Yr") -> tipo %; ausente = None


def _valor(raw: str) -> float | None:
    """ "5.01" -> 5.01; celda vacia -> None, nunca 0."""
    text = (raw or "").strip()
    if text == "":
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise TreasuryError(f"tipo no numerico en el CSV: {raw!r}") from exc


def parse_curve(text: str, tenors: tuple[str, ...]) -> YieldCurveRow | None:
    """CSV oficial -> la fila mas reciente; None si el ano no tiene filas."""
    rows = list(csv.reader(StringIO(text.lstrip("\ufeff"))))
    if not rows:
        raise TreasuryError("respuesta vacia (no CSV)")
    header = [column.strip() for column in rows[0]]
    if not header or header[0] != "Date":
        raise TreasuryError("cabecera del CSV inesperada (falta 'Date')")
    for tenor in tenors:
        if tenor not in header:
            raise TreasuryError(f"la respuesta no trae el plazo {tenor}")
    col = {name: i for i, name in enumerate(header)}
    best: YieldCurveRow | None = None
    for row in rows[1:]:
        if len(row) != len(header):
            continue  # fila corta/larga: no es una curva valida, se ignora
        try:
            month, day, year = row[0].split("/")
            row_date = date(int(year), int(month), int(day))
        except (ValueError, IndexError):
            continue  # fecha ilegible: no se inventa
        values = {tenor: _valor(row[col[tenor]]) for tenor in tenors}
        if best is None or row_date > best.record_date:
            best = YieldCurveRow(record_date=row_date, values=values)
    return best


class TreasuryClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def latest_curve(self, year: int, tenors: tuple[str, ...]) -> YieldCurveRow | None:
        """Ultima curva del ano; None si el ano aun no tiene datos."""
        url = _CSV_URL.format(year=year)
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(url, headers=_HEADERS))
            else:
                async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
                    response = await get_with_retry(lambda: client.get(url))
            if response.status_code != 200:
                registry.record_failure(REGISTRY_KEY, f"HTTP {response.status_code}")
                raise TreasuryError(f"HTTP {response.status_code}")
            result = parse_curve(response.text, tenors)
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            # get_with_retry convierte 4xx/5xx en excepcion ANTES del parseo:
            # un error HTTP jamas es un dato.
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise TreasuryError(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise TreasuryError("error de red") from exc
        except TreasuryError as exc:
            if not str(exc).startswith("HTTP"):
                registry.record_failure(REGISTRY_KEY, str(exc))
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return result

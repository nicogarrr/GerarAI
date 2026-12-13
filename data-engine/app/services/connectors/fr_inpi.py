"""Balances consolidados abiertos DGE/RNCS–INPI, solo evidencia por SIREN.

https://www.data.gouv.fr/datasets/ratios-financiers-bce-inpi
https://www.data.gouv.fr/pages/legal/licences/etalab-2-0
Importes en EUR. K = consolidado (INPI, documentación de cuentas anuales);
no sustituir por C/S ni mezclar matriz y grupo. Sin promoción a FinancialFact.
"""

from __future__ import annotations

import math
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from threading import Lock
from typing import Any, Literal

import httpx

FLAG = "GERARAI_FR_INPI_ENABLED"
DATASET = "ratios_inpi_bce"
API = f"https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/{DATASET}"
LICENSE = "Licence Ouverte v2.0 (Etalab)"
TTL = 6 * 3600


@dataclass(frozen=True)
class Amount:
    raw_eur: int | None
    status: Literal["reported", "unverified_zero", "missing", "null"]


@dataclass(frozen=True)
class Evidence:
    siren: str
    period_end: date
    dataset_modified: datetime
    retrieved_at: datetime
    url: str
    revenue: Amount
    net_income: Amount
    source: str = "Ministères économiques et financiers (DGE), RNCS / INPI"
    license: str = LICENSE
    license_url: str = "https://www.data.gouv.fr/pages/legal/licences/etalab-2-0"
    type_bilan: str = "K"


@dataclass(frozen=True)
class Result:
    status: Literal["disabled", "invalid_siren", "reported", "no_data", "rate_limited", "unavailable", "invalid_data"]
    evidence: Evidence | None = None
    retry_after_seconds: int | None = None


def _valid_siren(siren: str) -> bool:
    # Nueve dígitos, incluido el control Luhn. Nunca convertir a entero ni buscar por nombre.
    if not re.fullmatch(r"[0-9]{9}", siren) or siren == "000000000":
        return False
    digits = [int(c) * (1 + i % 2) for i, c in enumerate(siren)]
    return sum(d - 9 if d > 9 else d for d in digits) % 10 == 0


def _amount(row: dict[str, Any], key: str) -> Amount:
    if key not in row:
        return Amount(None, "missing")
    value = row[key]
    if value is None:
        return Amount(None, "null")
    if type(value) is not int:
        raise ValueError("importe no entero")
    # Hay ceros ambiguos en el conjunto. Conservar el original, no certificarlos.
    return Amount(value, "unverified_zero" if value == 0 else "reported")


def _dataset_date(payload: dict[str, Any], now: datetime) -> datetime:
    meta = payload["metas"]["default"]
    if payload["dataset_id"] != DATASET or meta["license"] != LICENSE or meta["publisher"] != "DGE":
        raise ValueError("conjunto o licencia no reconocidos")
    modified = datetime.fromisoformat(meta["modified"])
    if modified.tzinfo is None or modified > now:
        raise ValueError("fecha de actualización no acreditada")
    return modified


def _parse(siren: str, response: httpx.Response, modified: datetime, now: datetime) -> Result:
    body = response.json()
    count, rows = body["total_count"], body["results"]
    if type(count) is not int or count < 0 or not isinstance(rows, list) or len(rows) != min(2, count):
        raise ValueError("respuesta incompleta")
    if count == 0:
        return Result("no_data")
    periods = []
    for row in rows:
        if row["siren"] != siren or row["type_bilan"] != "K" or row["confidentiality"] != "Public":
            raise ValueError("identidad, perímetro o publicidad no verificados")
        period = date.fromisoformat(row["date_cloture_exercice"])
        if period > modified.date() or (periods and period >= periods[-1]):
            raise ValueError("cierre futuro, ambiguo o desordenado")
        periods.append(period)
    evidence = Evidence(
        siren, periods[0], modified, now, str(response.url),
        _amount(rows[0], "chiffre_d_affaires"), _amount(rows[0], "resultat_net"),
    )
    if evidence.revenue.raw_eur is None and evidence.net_income.raw_eur is None:
        return Result("no_data", evidence)
    return Result("reported", evidence)


def _delay(headers: httpx.Headers, now: datetime) -> int:
    """No reintentar en línea. El dominio devuelve X-RateLimit-Reset en UTC."""
    value = headers.get("Retry-After", "")
    if value.isascii() and value.isdigit() and len(value) < 11:
        return int(value)
    try:
        until = parsedate_to_datetime(value) if value else datetime.fromisoformat(headers["X-RateLimit-Reset"])
        return max(0, math.ceil((until - now).total_seconds()))
    except (KeyError, TypeError, ValueError, OverflowError):
        return 0


class InpiClient:
    """Reutilizar por proceso. Caché acotada y espera común, sin servir datos caducados."""

    def __init__(
        self, *, transport: httpx.BaseTransport | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._transport = transport
        self._clock = clock
        self._cache: dict[str, tuple[float, Result]] = {}
        self._lock = Lock()
        self._failures = 0
        self._blocked_until = 0.0
        self._limited = False

    def latest(self, siren: str) -> Result:
        if os.getenv(FLAG, "").strip().lower() not in {"1", "true", "on", "yes"}:
            return Result("disabled")
        if not _valid_siren(siren):
            return Result("invalid_siren")
        with self._lock:
            tick = self._clock()
            cached = self._cache.get(siren)
            if cached and tick < cached[0]:
                return cached[1]
            if tick < self._blocked_until:
                return self._paused()
            try:
                result = self._fetch(siren)
            except (httpx.HTTPError, ImportError) as error:
                # HTTPX también puede carecer del transporte del proxy configurado.
                response = error.response if isinstance(error, httpx.HTTPStatusError) else None
                self._limited = response is not None and response.status_code == 429
                wait = 0
                if response is not None and (self._limited or "Retry-After" in response.headers):
                    wait = _delay(response.headers, datetime.now(UTC))
                self._failures = min(self._failures + 1, 7)
                self._blocked_until = self._clock() + max(wait, 30 * 2 ** (self._failures - 1))
                return self._paused()
            except (ValueError, KeyError, TypeError):
                result = Result("invalid_data")
            self._failures = 0
            if len(self._cache) >= 128:
                self._cache.pop(next(iter(self._cache)))
            ttl = TTL if result.status == "reported" else 900
            self._cache[siren] = (self._clock() + ttl, result)
            return result

    def _paused(self) -> Result:
        return Result(
            "rate_limited" if self._limited else "unavailable",
            retry_after_seconds=max(1, math.ceil(self._blocked_until - self._clock())),
        )

    def _fetch(self, siren: str) -> Result:
        with httpx.Client(
            transport=self._transport, timeout=6, follow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "GerarAI/1.0"},
        ) as client:
            metadata = client.get(API).raise_for_status().json()
            modified = _dataset_date(metadata, datetime.now(UTC))
            # Dos filas permiten detectar duplicados del último cierre. No caer al año anterior.
            params = {
                "where": f"siren = '{siren}' and type_bilan = 'K' and confidentiality = 'Public'",
                "select": "siren,date_cloture_exercice,type_bilan,confidentiality,chiffre_d_affaires,resultat_net",
                "order_by": "date_cloture_exercice DESC",
                "limit": 2,
            }
            response = client.get(f"{API}/records", params=params).raise_for_status()
            return _parse(siren, response, modified, datetime.now(UTC))

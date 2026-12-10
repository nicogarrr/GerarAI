"""Derivados cripto: velas OHLC de Kraken y funding/open interest de OKX.

Ambas son APIs publicas sin clave. Terminos leidos y citados en
docs/cripto-terminos.md (2026-12-10): OKX API Agreement §9.4 limita el Market
Data a "personal, non-commercial trading and account management purposes" y
prohibe redistribuirlo; el candado de tenant de cripto_market_service aplica.
Sondeadas desde una IP que NO es la VM de produccion: el comportamiento desde
la VM se verifica en staging/deploy.

Trampas medidas el 2026-12-10 que este conector NO esconde:
- Kraken OHLC devuelve las velas bajo la clave "legacy" del par (XBTUSD ->
  XXBTZUSD), igual que Ticker, y anade una clave "last" que NO es una vela.
- Kraken ``error`` no vacio con HTTP 200 es un fallo, no un dato.
- Los precios y el volumen de las velas llegan como strings; el tiempo es
  epoch en segundos (lo publica Kraken: es la hora de APERTURA de la vela).
- OKX devuelve HTTP 200 con ``code`` distinto de "0" en los errores: un 200
  no es un dato.
- OKX ``fundingRate`` puede ser negativa (medido: -0,0000337 en BTC) y
  ``nextFundingRate`` llega a veces como "" (sin estimacion): None, no 0.
- OKX publica la hora del dato (``ts``, milisegundos) en funding y OI: se
  conserva como ``ts_dato``; ``leido`` es la hora de la peticion.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.connectors.cripto_spot import (
    KRAKEN_KEY,
    Coin,
    CriptoSpotError,
)
from app.services.data_source_health import get_data_source_registry

OKX_KEY = "okx_derivados"
OKX_FUENTE = "OKX"
OKX_FUENTE_URL = "https://www.okx.com/trade-swap/btc-usdt-swap"
OKX_LICENCIA = (
    "OKX API Agreement (28 jul 2026) §9.4: Market Data solo para uso personal "
    "y no comercial; prohibido redistribuir (docs/cripto-terminos.md)."
)

KRAKEN_OHLC_URL = "https://api.kraken.com/0/public/OHLC"
OKX_FUNDING_URL = "https://www.okx.com/api/v5/public/funding-rate"
OKX_OI_URL = "https://www.okx.com/api/v5/public/open-interest"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}

# Intervalo de vela DECLARADO para el escaner (PR 5-6): 1 h. Parametro
# ``interval`` de Kraken OHLC, en minutos.
INTERVALO_VELA_MINUTOS = 60


def okx_inst(simbolo: str) -> str:
    """Instrumento perpetuo USDT-SWAP de OKX para una moneda del universo."""
    return f"{simbolo}-USDT-SWAP"


@dataclass(frozen=True)
class Candle:
    simbolo: str
    ts: datetime  # apertura de la vela, UTC (lo publica Kraken)
    apertura: float
    maximo: float
    minimo: float
    cierre: float
    volumen: float  # moneda base; puede ser 0 en una hora muerta


@dataclass(frozen=True)
class FundingRate:
    simbolo: str
    tasa: float  # tanto por uno del periodo; puede ser negativa o 0
    proxima_tasa: float | None  # OKX la devuelve "" cuando no hay estimacion
    ts_funding: datetime  # hora del cobro (fundingTime, lo publica OKX)
    ts_dato: datetime  # hora del dato (ts, lo publica OKX)
    leido: datetime  # hora de la peticion


@dataclass(frozen=True)
class OpenInterest:
    simbolo: str
    contratos: float  # oi, en contratos
    usd: float  # oiUsd, valor nocional en USD
    ts_dato: datetime  # hora del dato (ts, lo publica OKX)
    leido: datetime  # hora de la peticion


def _numero(raw: Any, what: str, *, positivo: bool = False) -> float:
    try:
        value = float(str(raw))
    except (TypeError, ValueError) as exc:
        raise CriptoSpotError(f"{what} no numerico: {raw!r}") from exc
    if not math.isfinite(value):
        raise CriptoSpotError(f"{what} no finito: {value}")
    if positivo and not value > 0:
        raise CriptoSpotError(f"{what} no positivo: {value}")
    return value


def _ms(raw: Any, what: str) -> datetime:
    ms = _numero(raw, what, positivo=True)
    return datetime.fromtimestamp(ms / 1000, UTC)


def _okx_row(payload: Any, inst: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise CriptoSpotError("formato OKX inesperado")
    if payload.get("code") != "0":
        raise CriptoSpotError(f"OKX error: {payload.get('code')!r} {payload.get('msg')!r}")
    data = payload.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise CriptoSpotError("OKX sin data")
    row = data[0]
    if row.get("instId") != inst:
        raise CriptoSpotError(f"OKX instId inesperado: {row.get('instId')!r} != {inst!r}")
    return row


# Una vela esta CERRADA cuando ts + intervalo <= now; la ultima que devuelve
# Kraken suele venir aun en formacion y NO debe alimentar indicadores (spec).
_INTERVALO_VELA = timedelta(minutes=INTERVALO_VELA_MINUTOS)


def parse_kraken_ohlc(payload: Any, coin: Coin, *, now: datetime) -> list[Candle]:
    """JSON de OHLC -> velas CERRADAS ordenadas. La clave "last" NO es una vela.

    Descarta cualquier vela aun en formacion (ts + intervalo > now): un RSI o
    un volumen relativo calculado con la hora parcial parpadea dentro de la
    hora y dispara senales fantasma."""
    if not isinstance(payload, dict):
        raise CriptoSpotError("formato OHLC inesperado")
    if payload.get("error"):
        raise CriptoSpotError(f"Kraken error: {payload['error']!r}")
    result = payload.get("result")
    if not isinstance(result, dict):
        raise CriptoSpotError("sin result")
    rows = next((result[k] for k in coin.kraken_keys if k in result), None)
    if not isinstance(rows, list):
        raise CriptoSpotError(f"sin velas para {coin.simbolo}")
    velas: list[Candle] = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 8:
            raise CriptoSpotError(f"vela invalida para {coin.simbolo}: {row!r}")
        ts = datetime.fromtimestamp(_numero(row[0], "tiempo", positivo=True), UTC)
        if ts + _INTERVALO_VELA > now:
            continue  # vela aun abierta: fuera de indicadores y de la dedup
        velas.append(
            Candle(
                simbolo=coin.simbolo,
                ts=ts,
                apertura=_numero(row[1], "apertura", positivo=True),
                maximo=_numero(row[2], "maximo", positivo=True),
                minimo=_numero(row[3], "minimo", positivo=True),
                cierre=_numero(row[4], "cierre", positivo=True),
                volumen=_numero(row[6], "volumen"),
            )
        )
    return velas


def parse_okx_funding(payload: Any, simbolo: str, leido: datetime) -> FundingRate:
    """JSON de funding-rate -> FundingRate. ``nextFundingRate`` "" es None, no 0."""
    row = _okx_row(payload, okx_inst(simbolo))
    proxima_raw = row.get("nextFundingRate")
    proxima = None if proxima_raw in (None, "") else _numero(proxima_raw, "nextFundingRate")
    return FundingRate(
        simbolo=simbolo,
        tasa=_numero(row.get("fundingRate"), "fundingRate"),
        proxima_tasa=proxima,
        ts_funding=_ms(row.get("fundingTime"), "fundingTime"),
        ts_dato=_ms(row.get("ts"), "ts"),
        leido=leido,
    )


def parse_okx_oi(payload: Any, simbolo: str, leido: datetime) -> OpenInterest:
    """JSON de open-interest -> OpenInterest (nocional en USD lo publica OKX)."""
    row = _okx_row(payload, okx_inst(simbolo))
    return OpenInterest(
        simbolo=simbolo,
        contratos=_numero(row.get("oi"), "oi", positivo=True),
        usd=_numero(row.get("oiUsd"), "oiUsd", positivo=True),
        ts_dato=_ms(row.get("ts"), "ts"),
        leido=leido,
    )


def _fail(registry: Any, key: str, exc: Exception) -> CriptoSpotError:
    """Registra el fallo y devuelve la excepcion que el llamante debe lanzar."""
    if isinstance(exc, httpx.HTTPStatusError):
        registry.record_failure(key, f"HTTP {exc.response.status_code}")
        return CriptoSpotError(f"HTTP {exc.response.status_code}")
    if isinstance(exc, httpx.TransportError):
        registry.record_failure(key, f"error de red: {type(exc).__name__}")
        return CriptoSpotError("error de red")
    if isinstance(exc, CriptoSpotError):
        registry.record_failure(key, str(exc))
        return exc
    registry.record_failure(key, "respuesta no JSON")
    return CriptoSpotError("respuesta no JSON")


class CriptoDerivadosClient:
    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.client = client
        self.now = now

    async def _get(self, url: str, params: dict[str, str]) -> Any:
        if self.client is not None:
            client = self.client
            return await get_with_retry(lambda: client.get(url, params=params, headers=_HEADERS))
        async with httpx.AsyncClient(timeout=30, headers=_HEADERS) as client:
            return await get_with_retry(lambda: client.get(url, params=params))

    async def candles(self, coin: Coin) -> tuple[list[Candle], datetime]:
        """Velas de ``INTERVALO_VELA_MINUTOS`` minutos de Kraken (salud: KRAKEN_KEY)."""
        registry = get_data_source_registry()
        started = time.perf_counter()
        params = {"pair": coin.kraken_pair, "interval": str(INTERVALO_VELA_MINUTOS)}
        try:
            response = await self._get(KRAKEN_OHLC_URL, params)
            leido = self.now()
            velas = parse_kraken_ohlc(response.json(), coin, now=leido)
        except UpstreamRateLimited:
            registry.record_failure(KRAKEN_KEY, "HTTP 429: rate limit agotado")
            raise
        except (httpx.HTTPStatusError, httpx.TransportError, ValueError, CriptoSpotError) as exc:
            raise _fail(registry, KRAKEN_KEY, exc) from exc
        registry.record_success(KRAKEN_KEY, (time.perf_counter() - started) * 1000)
        return velas, leido

    async def _okx(self, url: str, coin: Coin, parse: Callable[[Any, str, datetime], Any]) -> Any:
        registry = get_data_source_registry()
        started = time.perf_counter()
        params = {"instId": okx_inst(coin.simbolo)}
        try:
            response = await self._get(url, params)
            leido = self.now()
            out = parse(response.json(), coin.simbolo, leido)
        except UpstreamRateLimited:
            registry.record_failure(OKX_KEY, "HTTP 429: rate limit agotado")
            raise
        except (httpx.HTTPStatusError, httpx.TransportError, ValueError, CriptoSpotError) as exc:
            raise _fail(registry, OKX_KEY, exc) from exc
        registry.record_success(OKX_KEY, (time.perf_counter() - started) * 1000)
        return out

    async def funding(self, coin: Coin) -> FundingRate:
        """Funding actual (+ estimacion de la proxima tasa si OKX la publica)."""
        return await self._okx(OKX_FUNDING_URL, coin, parse_okx_funding)

    async def open_interest(self, coin: Coin) -> OpenInterest:
        """Open interest del perpetuo USDT-SWAP, con nocional en USD de OKX."""
        return await self._okx(OKX_OI_URL, coin, parse_okx_oi)

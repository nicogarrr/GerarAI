"""Mercado spot cripto: Kraken (ranking) y Coinbase Exchange (contraste).

Ambas son APIs publicas sin clave. Sus terminos de uso estan leidos y citados
en docs/cripto-terminos.md (2026-12-10): uso personal; por eso /cripto mercado
lo sirve solo al tenant personal (candado en cripto_market_service). Sondeadas
desde una IP que NO es la VM de produccion: el comportamiento desde la VM se
verifica en staging/deploy.

Trampas medidas el 2026-12-10 que este conector NO esconde:
- Kraken devuelve claves "legacy" distintas del par pedido (XBTUSD ->
  XXBTZUSD, ETHUSD -> XETHZUSD, XRPUSD -> XXRPZUSD, DOGEUSD -> XDGUSD): cada
  moneda declara las claves aceptadas.
- Kraken ``v`` y ``p`` son [hoy, ultimas 24h] y llegan como strings; el
  volumen en USD de 24 h es INFERIDO: v[1] (moneda base) x p[1] (VWAP 24 h).
- Kraken ``error`` no vacio con HTTP 200 es un fallo, no un dato.
- Coinbase ``stats`` trae todo como string; ``last`` es el ultimo precio.
- Ninguna de las dos APIs publica la hora del dato en estos endpoints: la hora
  de lectura es la de la peticion (``leido``).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry

KRAKEN_KEY = "kraken_market"
COINBASE_KEY = "coinbase_market"
KRAKEN_URL = "https://api.kraken.com/0/public/Ticker"
COINBASE_URL = "https://api.exchange.coinbase.com/products/{product}/stats"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}


@dataclass(frozen=True)
class Coin:
    simbolo: str
    nombre: str
    kraken_pair: str  # parametro ``pair`` de la peticion
    kraken_keys: tuple[str, ...]  # claves posibles en ``result``
    coinbase_product: str


# Lista fija (spec cripto, decision 3: 8 monedas con perpetuo; el perpetuo OKX
# se verifica en el PR de funding/OI). Se amplia aqui, nunca desde la UI.
UNIVERSE: tuple[Coin, ...] = (
    Coin("BTC", "Bitcoin", "XBTUSD", ("XXBTZUSD", "XBTUSD"), "BTC-USD"),
    Coin("ETH", "Ethereum", "ETHUSD", ("XETHZUSD", "ETHUSD"), "ETH-USD"),
    Coin("SOL", "Solana", "SOLUSD", ("SOLUSD",), "SOL-USD"),
    Coin("XRP", "XRP", "XRPUSD", ("XXRPZUSD", "XRPUSD"), "XRP-USD"),
    Coin("DOGE", "Dogecoin", "DOGEUSD", ("XDGUSD", "XXDGZUSD", "DOGEUSD"), "DOGE-USD"),
    Coin("ADA", "Cardano", "ADAUSD", ("ADAUSD",), "ADA-USD"),
    Coin("AVAX", "Avalanche", "AVAXUSD", ("AVAXUSD",), "AVAX-USD"),
    Coin("LINK", "Chainlink", "LINKUSD", ("LINKUSD",), "LINK-USD"),
)


class CriptoSpotError(Exception):
    """Respuesta de Kraken/Coinbase inutilizable (formato, red, no JSON)."""


@dataclass(frozen=True)
class KrakenQuote:
    precio: float  # ultimo precio en USD
    volumen_usd_24h: float  # INFERIDO: volumen base 24 h x VWAP 24 h
    # Apertura de hoy en USD (campo "o" del ticker de Kraken); None si la
    # fila no la trae: sin apertura no se inventa variacion.
    apertura: float | None = None


def _positive(raw: Any, what: str) -> float:
    try:
        value = float(str(raw))
    except (TypeError, ValueError) as exc:
        raise CriptoSpotError(f"{what} no numerico: {raw!r}") from exc
    if not value > 0:  # tambien rechaza NaN
        raise CriptoSpotError(f"{what} no positivo: {value}")
    return value


def parse_kraken(payload: dict[str, Any]) -> dict[str, KrakenQuote]:
    """JSON de Ticker -> {simbolo: KrakenQuote}. Moneda ausente = no esta en el dict."""
    if not isinstance(payload, dict):
        raise CriptoSpotError("formato Ticker inesperado")
    if payload.get("error"):
        raise CriptoSpotError(f"Kraken error: {payload['error']!r}")
    result = payload.get("result")
    if not isinstance(result, dict):
        raise CriptoSpotError("sin result")
    quotes: dict[str, KrakenQuote] = {}
    for coin in UNIVERSE:
        row = next((result[k] for k in coin.kraken_keys if k in result), None)
        if row is None:
            continue
        try:
            precio = _positive(row["c"][0], f"{coin.simbolo} precio")
            volume = _positive(row["v"][1], f"{coin.simbolo} volumen")
            vwap = _positive(row["p"][1], f"{coin.simbolo} vwap")
            apertura_raw = row.get("o")
            apertura = (
                _positive(apertura_raw, f"{coin.simbolo} apertura")
                if apertura_raw is not None
                else None
            )
        except (KeyError, IndexError, TypeError) as exc:
            raise CriptoSpotError(f"fila Ticker invalida para {coin.simbolo}") from exc
        quotes[coin.simbolo] = KrakenQuote(precio=precio, volumen_usd_24h=volume * vwap, apertura=apertura)
    return quotes


def parse_coinbase_stats(payload: dict[str, Any]) -> float:
    """JSON de products/{id}/stats -> ultimo precio en USD."""
    if not isinstance(payload, dict):
        raise CriptoSpotError("formato stats inesperado")
    return _positive(payload.get("last"), "last")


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


class CriptoSpotClient:
    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.client = client
        self.now = now

    async def _get(self, url: str, params: dict[str, str] | None) -> Any:
        if self.client is not None:
            client = self.client
            return await get_with_retry(lambda: client.get(url, params=params, headers=_HEADERS))
        # 8 s: el servicio declara su plazo a los 6 s y sirve copia fechada;
        # un timeout de 30 s solo retenia el refresco en vuelo.
        async with httpx.AsyncClient(timeout=8, headers=_HEADERS) as client:
            return await get_with_retry(lambda: client.get(url, params=params))

    async def kraken(self) -> tuple[dict[str, KrakenQuote], datetime]:
        registry = get_data_source_registry()
        started = time.perf_counter()
        params = {"pair": ",".join(c.kraken_pair for c in UNIVERSE)}
        try:
            response = await self._get(KRAKEN_URL, params)
            leido = self.now()
            result = parse_kraken(response.json())
        except UpstreamRateLimited:
            registry.record_failure(KRAKEN_KEY, "HTTP 429: rate limit agotado")
            raise
        except (httpx.HTTPStatusError, httpx.TransportError, ValueError, CriptoSpotError) as exc:
            raise _fail(registry, KRAKEN_KEY, exc) from exc
        registry.record_success(KRAKEN_KEY, (time.perf_counter() - started) * 1000)
        return result, leido

    async def coinbase(self) -> dict[str, float]:
        """Ultimo precio por moneda. Una moneda que falla se omite; todas fallan = error."""
        registry = get_data_source_registry()
        started = time.perf_counter()
        prices: dict[str, float] = {}
        last_exc: Exception | None = None

        async def una(coin: Coin) -> tuple[str, float]:
            url = COINBASE_URL.format(product=coin.coinbase_product)
            response = await self._get(url, None)
            return coin.simbolo, parse_coinbase_stats(response.json())

        # En paralelo: en serie, 8 monedas x (timeout+reintentos) era la
        # causa de que /cripto tardara mas que el presupuesto del cliente.
        for result in await asyncio.gather(
            *(una(coin) for coin in UNIVERSE), return_exceptions=True
        ):
            if isinstance(result, UpstreamRateLimited):
                registry.record_failure(COINBASE_KEY, "HTTP 429: rate limit agotado")
                raise result
            if isinstance(
                result, (httpx.HTTPStatusError, httpx.TransportError, ValueError, CriptoSpotError)
            ):
                last_exc = result
            elif isinstance(result, BaseException):
                raise result
            else:
                prices[result[0]] = result[1]
        if not prices:
            assert last_exc is not None
            raise _fail(registry, COINBASE_KEY, last_exc) from last_exc
        registry.record_success(COINBASE_KEY, (time.perf_counter() - started) * 1000)
        return prices

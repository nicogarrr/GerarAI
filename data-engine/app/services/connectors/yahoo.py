"""Yahoo Finance chart API (sin key): cotizaciones y eventos de dividendo/split.

Sustituto gratuito del proveedor FMP (eliminado: su key está muerta) para
precios y acciones corporativas. La chart API exige User-Agent de navegador
y no requiere autenticación. Los errores se propagan como excepciones para
que el caller pueda pasar al siguiente proveedor de la cadena.
"""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from app.services.connectors.yahoo_gate import (
    DEFAULT_MAX_WAIT_SECONDS,
    YahooBusy,
    note_rate_limited,
    pace,
    pace_sync,
)
from app.services.data_source_health import get_data_source_registry

# Clave de este proveedor en el registry de salud de fuentes: sin registrar
# aqui los outcomes, el circuit breaker de "yahoo_finance" nunca transita y un
# CAPTCHA o bloqueo de IP dejaria la fuente caida con el panel en "healthy".
REGISTRY_KEY = "yahoo_finance"

# Yahoo nombra las clases de acciones US con guion (BRK-B), no con punto
# (BRK.B, convención de Finnhub y del master). Las bolsas no-US llevan
# sufijo de DOS letras (.MC, .AS, .TO, .SW, .DE); la clase US es UNA letra
# A o B, así que el patrón no colisiona con sufijos de bolsa. Verificado
# contra la chart API el 2026-10-19: BRK.B da 404 y BRK-B devuelve serie.
_SHARE_CLASS_DOTTED = re.compile(r"^([A-Z]{1,5})\.([AB])$")


def yahoo_chart_symbol(symbol: str) -> str:
    """Símbolo de la chart API de Yahoo para el ticker pedido.

    Convierte la clase US en notación de punto (BRK.B) a la notación de
    guion que Yahoo exige (BRK-B); cualquier otro símbolo pasa intacto.
    """
    normalized = symbol.strip().upper()
    match = _SHARE_CLASS_DOTTED.fullmatch(normalized)
    return f"{match.group(1)}-{match.group(2)}" if match else normalized


def _with_exchange_timezone(rows: list[Any], meta: Any) -> list[dict[str, Any]]:
    """Copia cada evento con la zona horaria de su bolsa.

    Yahoo fecha los eventos con el epoch de la apertura LOCAL (10:00 en
    Sydney = 23:00 UTC del dia anterior); sin la zona, la fecha UTC cae un
    dia antes en ASX/NZX."""
    tz = meta.get("exchangeTimezoneName") if isinstance(meta, dict) else None
    tz = tz if isinstance(tz, str) and tz.strip() else None
    return [{**row, "exchangeTimezoneName": tz} for row in rows if isinstance(row, dict)]


class YahooCircuitOpen(RuntimeError):
    """El circuito de "yahoo_finance" esta abierto: no se llama a Yahoo hasta que
    pase el enfriamiento. Los consumidores ya tratan RuntimeError como "sin dato"."""


class YahooFinanceClient:
    name = "yahoo"
    # Tope de espera del pacer en la ruta de peticion (ver yahoo_gate).
    max_wait_seconds = DEFAULT_MAX_WAIT_SECONDS
    base_url = "https://query1.finance.yahoo.com/v8/finance/chart"
    # Respaldo de host: query2 sirve la misma chart API. Solo se usa ante
    # fallo transitorio del primer host (red/5xx); ante 429/999 NO se
    # reintenta en el otro host: el limite es por IP y golpear el segundo
    # host solo alarga el bloqueo.
    fallback_base_url = "https://query2.finance.yahoo.com/v8/finance/chart"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        )
    }

    def configured(self) -> bool:
        # La chart API de Yahoo no necesita key: siempre disponible.
        return True

    async def _chart(
        self, ticker: str, *, events: bool = False, extended: bool = False, recent_daily: bool = False
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"range": "max", "interval": "1d"}
        if recent_daily:
            params = {"interval": "1d", "range": "5d"}
        if extended:
            params = {"includePrePost": "true", "interval": "1m", "range": "1d"}
        if events:
            params = {
                "period1": 0,
                "period2": int(time.time()) + 86400,
                "interval": "1d",
                "events": "div|split",
            }
        registry = get_data_source_registry()
        # Tras 3 fallos seguidos (429/999/red) el registry abre el circuito;
        # antes solo se informaba en el panel y seguiamos golpeando a Yahoo,
        # que es lo que acaba en baneo de IP. Pasado el enfriamiento, una
        # sola sonda (half-open) decide si se cierra.
        skip, _fallback = registry.should_use_fallback(REGISTRY_KEY)
        if skip:
            raise YahooCircuitOpen("circuito de Yahoo abierto tras fallos consecutivos; sin llamada")
        started = time.perf_counter()
        payload = None
        last_exc: Exception | None = None
        for attempt, base_url in enumerate((self.base_url, self.fallback_base_url)):
            # Ritmo global con espera acotada en CADA intento: el respaldo
            # tambien cuenta contra el limite de Yahoo.
            try:
                await pace(self.max_wait_seconds)
            except YahooBusy:
                if attempt == 0:
                    # No salio ninguna llamada: la sonda HALF_OPEN no se consume.
                    registry.get_status(REGISTRY_KEY).release_probe()
                    raise
                break
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    response = await client.get(
                        f"{base_url}/{yahoo_chart_symbol(ticker)}", params=params, headers=self.headers
                    )
                    if getattr(response, "status_code", None) in (429, 999):
                        note_rate_limited(response.headers.get("Retry-After"))
                    response.raise_for_status()
                    payload = response.json()
                break
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in (400, 404):
                    # Ticker inexistente o clase con notacion distinta: la
                    # FUENTE respondio; no se degrada el circuito por un
                    # simbolo, pero una respuesta asi SI cierra una sonda.
                    registry.get_status(REGISTRY_KEY).record_reachable()
                    raise
                last_exc = exc
                if status in (429, 999) or status < 500:
                    break  # limite por IP o error no transitorio: sin respaldo
            except httpx.TransportError as exc:
                last_exc = exc  # red caida en un host: probar el otro
            except ValueError as exc:
                # JSONDecodeError: un 200 con HTML es la senal de CAPTCHA o
                # de un cambio de pagina en Yahoo.
                registry.record_failure(REGISTRY_KEY, "respuesta no JSON (posible CAPTCHA o cambio de HTML)")
                raise RuntimeError("Yahoo no devolvio JSON (posible CAPTCHA o cambio de HTML)") from exc
        if payload is None:
            # Un solo fallo registrado por llamada logica, aunque hubiera
            # dos intentos de host: contar ambos abria el circuito al
            # doble de velocidad y el banner degradaba sin causa nueva.
            if isinstance(last_exc, httpx.HTTPStatusError):
                status = last_exc.response.status_code
                reason = (
                    f"HTTP {status}: rate limit o CAPTCHA probable"
                    if status in (429, 999) else f"HTTP {status}"
                )
                registry.record_failure(REGISTRY_KEY, reason)
            elif last_exc is not None:
                registry.record_failure(REGISTRY_KEY, f"error de red: {type(last_exc).__name__}")
            if last_exc is not None:
                raise last_exc
            raise YahooBusy("sin hueco de ritmo para el host de respaldo; sin llamada")
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        result = payload.get("chart", {}).get("result") if isinstance(payload, dict) else None
        if not result:
            # Ticker desconocido o respuesta sin serie: no es un fallo de la
            # FUENTE (respondio JSON bien formado), no se degrada el breaker.
            raise RuntimeError("Yahoo returned an empty chart")
        return result[0]

    async def extended_chart(self, ticker: str) -> dict[str, Any]:
        """Intraday candles and session boundaries, including extended hours."""
        return await self._chart(ticker, extended=True)

    async def recent_daily_chart(self, ticker: str) -> dict[str, Any]:
        """Dated raw daily closes, used only to date a matching previousClose."""
        return await self._chart(ticker, recent_daily=True)

    async def quote(self, ticker: str) -> dict[str, Any]:
        """Meta de cotización (regularMarketPrice, previousClose, ...)."""
        node = await self._chart(ticker)
        meta = node.get("meta") or {}
        if not isinstance(meta, dict) or not meta.get("regularMarketPrice"):
            raise RuntimeError("Yahoo returned no market price")
        return meta

    async def dividends(self, ticker: str) -> list[dict[str, Any]]:
        """Eventos de dividendo crudos ({date: epoch, amount, dividends})."""
        node = await self._chart(ticker, events=True)
        events = node.get("events") or {}
        rows = list((events.get("dividends") or {}).values())
        return _with_exchange_timezone(rows, node.get("meta"))

    async def dividend_events(self, ticker: str) -> dict[str, Any]:
        """Dividendos crudos + divisa de cotizacion del LISTADO consultado.

        ``meta.currency`` es la divisa de cotizacion de ese simbolo (CHF para
        NOVN.SW), que es la de los eventos de dividendo del chart. No es la
        divisa de reporte de la empresa. ``currency`` es None si Yahoo no la
        informa."""
        node = await self._chart(ticker, events=True)
        events = node.get("events") or {}
        rows = list((events.get("dividends") or {}).values())
        meta = node.get("meta") or {}
        currency = meta.get("currency") if isinstance(meta, dict) else None
        return {
            "rows": _with_exchange_timezone(rows, meta),
            "currency": currency if isinstance(currency, str) and currency.strip() else None,
        }

    async def splits(self, ticker: str) -> list[dict[str, Any]]:
        """Eventos de split crudos ({date: epoch, numerator, denominator, splitRatio})."""
        node = await self._chart(ticker, events=True)
        events = node.get("events") or {}
        rows = list((events.get("splits") or {}).values())
        return _with_exchange_timezone(rows, node.get("meta"))


def chart_listing_probe(symbol: str, *, timeout: float) -> tuple[bool | None, str | None]:
    """¿Cotiza ``symbol``? Consulta corta y síncrona a la chart API (5 días).

    Devuelve (existe, nombre). 404/400 o serie vacía = (False, None): la
    fuente respondió que no existe. Red, 429/999, otro estado o un 200 sin
    JSON = (None, None): sin respuesta, el caller no decide por ella. No
    toca el registry de salud: es una consulta interactiva de un símbolo.
    """
    response = None
    for base_url in (YahooFinanceClient.base_url, YahooFinanceClient.fallback_base_url):
        try:
            pace_sync(DEFAULT_MAX_WAIT_SECONDS)
        except YahooBusy:
            return None, None  # cooldown/cola: sin respuesta, no se golpea
        try:
            response = httpx.get(
                f"{base_url}/{yahoo_chart_symbol(symbol)}",
                params={"interval": "1d", "range": "5d"},
                headers=YahooFinanceClient.headers,
                timeout=timeout,
            )
        except httpx.HTTPError:
            continue  # red caida en un host: probar el otro
        if response.status_code in (429, 999):
            note_rate_limited(response.headers.get("Retry-After"))
            return None, None
        if response.status_code >= 500:
            continue
        break
    if response is None:
        return None, None
    if response.status_code in (400, 404):
        return False, None
    if response.status_code != 200:
        return None, None
    try:
        payload = response.json()
    except ValueError:
        return None, None
    result = (payload.get("chart") or {}).get("result") if isinstance(payload, dict) else None
    if not result or not isinstance(result[0], dict):
        return False, None
    # Un listado suspendido/delisted sigue respondiendo 200 con ``meta`` (y el
    # último precio congelado) pero sin barras recientes: la serie vacía es el
    # «no existe» del contrato. Caso real 11-nov-2026: SES.TO tras su adquisición
    # por GFL (1-sep-2026) devolvía meta completa y 0 barras en 5 días y 1 mes.
    timestamps = result[0].get("timestamp")
    if not timestamps or not isinstance(timestamps, list):
        return False, None
    meta = result[0].get("meta") or {}
    name = meta.get("longName") or meta.get("shortName")
    return True, name if isinstance(name, str) and name.strip() else None

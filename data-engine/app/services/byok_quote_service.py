"""Precio de ficha con la clave propia del tenant (BYOK Alpaca/Twelve).

Solo corre dentro de la sesion del tenant que guardo la clave: el dato
nunca entra en la cache compartida (Redis/memoria por simbolo de
extended_quote_service), ni en BD, ni se sirve a otro tenant. La unica
cache es privada en memoria por (tenant, proveedor, simbolo, clave) durante
10 s para que dos pestanas del mismo usuario no gasten dos veces la
misma consulta (Twelve cobra 1 credito por precio); los fallos se
recuerdan 60 s para no martillear al proveedor en cada sondeo.

Prioridad: Alpaca (IEX gratis en tiempo real de una bolsa; SIP
consolidado solo si el plan del usuario lo incluye: se pide SIP y un
403 cae a IEX, recordando el feed que funciono para ese tenant) y, si
no hay Alpaca o falla, Twelve Data /quote. Sin clave propia no se
llama a nadie y la ficha sigue con Yahoo, declarando fuente y hora.
El overlay solo sustituye el precio si el dato BYOK es mas fresco que
el de Yahoo; sesion, cierres de referencia y metricas siguen siendo
los ya verificados de la cotizacion base.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.services.extended_quote_service import ExtendedQuote, SessionName
from app.services.provider_catalog import DATA_PROVIDER_CATALOG
from app.services.tenant_provider_settings_service import (
    resolve_provider_key,
    stored_api_secret,
)

PRIVATE_CACHE_TTL_SECONDS = 10.0
PRIVATE_FAILURE_TTL_SECONDS = 60.0
FEED_MEMO_TTL_SECONDS = 3600.0
TIMEOUT_SECONDS = 4.0
_NY = ZoneInfo("America/New_York")
# Listado EE. UU. pelado (AAPL, BRK.B): un sufijo de bolsa (.MC, .L) es
# otro listado y Alpaca/Twelve US no deben resolverlo a su homonimo.
_US_SYMBOL = re.compile(r"^[A-Z]{1,6}(?:\.[A-Z])?$")


@dataclass(frozen=True, slots=True)
class ByokQuote:
    price: float
    timestamp: int
    source: str
    currency: str = "USD"
    open: float | None = None
    high: float | None = None
    low: float | None = None
    previous_close: float | None = None


# (tenant, proveedor, simbolo, hash de clave) -> (expira, dato|None).
# Privada: la clave lleva el tenant, asi que jamas se sirve a otro
# espacio; y lleva el hash de la clave, asi rotar o corregir una clave
# no sirve el dato (ni el fallo cacheado 60 s) de la clave anterior, y
# borrar la clave deja de servir la copia al instante.
_private_cache: dict[tuple[int, str, str, str], tuple[float, ByokQuote | None]] = {}
# Singleflight por la misma clave de cache: dos pestanas del mismo
# tenant en el mismo sondeo comparten UNA llamada al proveedor (Twelve
# cobra 1 credito por precio), no una por pestana.
_inflight: dict[tuple[asyncio.AbstractEventLoop, tuple[int, str, str, str]], asyncio.Task] = {}
# (tenant, hash de clave) -> (expira, feed que el plan permite)
_feed_memo: dict[tuple[int, str], tuple[float, str]] = {}

# Cliente AsyncClient compartido para BYOK (keep-alive por event loop).
_BYOK_LIMITS = httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30.0)
_byok_client: httpx.AsyncClient | None = None
_byok_client_loop: asyncio.AbstractEventLoop | None = None


def _shared_byok_client() -> httpx.AsyncClient:
    global _byok_client, _byok_client_loop
    loop = asyncio.get_running_loop()
    if _byok_client is None or _byok_client.is_closed or _byok_client_loop is not loop:
        _byok_client = httpx.AsyncClient(timeout=TIMEOUT_SECONDS, limits=_BYOK_LIMITS)
        _byok_client_loop = loop
    return _byok_client


async def aclose_shared_byok_client() -> None:
    """Cierra el cliente AsyncClient compartido de BYOK (apagado y tests)."""
    global _byok_client, _byok_client_loop
    client, _byok_client, _byok_client_loop = _byok_client, None, None
    if client is not None and not client.is_closed:
        await client.aclose()


def eligible_symbol(symbol: str) -> str | None:
    clean = symbol.strip().upper()
    return clean if _US_SYMBOL.match(clean) else None


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def _str_num(value: Any) -> float | None:
    try:
        return _num(float(value)) if isinstance(value, str) else _num(value)
    except ValueError:
        return None


def parse_alpaca_snapshot(payload: Any, feed: str) -> ByokQuote | None:
    if not isinstance(payload, dict):
        return None
    trade = payload.get("latestTrade") or {}
    price = _num(trade.get("p")) if isinstance(trade, dict) else None
    raw_ts = trade.get("t") if isinstance(trade, dict) else None
    if price is None or not isinstance(raw_ts, str):
        return None
    try:
        ts = int(datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None
    daily = payload.get("dailyBar") or {}
    prev = payload.get("prevDailyBar") or {}
    feed_label = "SIP consolidado" if feed == "sip" else "IEX, una bolsa"
    return ByokQuote(
        price=price,
        timestamp=ts,
        source=f"Alpaca {feed_label} (tu clave)",
        open=_num(daily.get("o")) if isinstance(daily, dict) else None,
        high=_num(daily.get("h")) if isinstance(daily, dict) else None,
        low=_num(daily.get("l")) if isinstance(daily, dict) else None,
        previous_close=_num(prev.get("c")) if isinstance(prev, dict) else None,
    )


def parse_twelvedata_quote(payload: Any) -> ByokQuote | None:
    if not isinstance(payload, dict) or payload.get("status") == "error":
        return None
    if str(payload.get("currency") or "USD").upper() != "USD":
        return None  # otro listado/divisa: no se mezcla con la ficha USD
    price = _str_num(payload.get("close"))
    ts = payload.get("timestamp")
    if price is None or isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return None
    return ByokQuote(
        price=price,
        timestamp=int(ts),
        source="Twelve Data (tu clave)",
        open=_str_num(payload.get("open")),
        high=_str_num(payload.get("high")),
        low=_str_num(payload.get("low")),
        previous_close=_str_num(payload.get("previous_close")),
    )


def _session_bucket(ts: int) -> SessionName:
    """Sesion EE. UU. por hora de Nueva York del propio dato (sin calendario)."""
    local = datetime.fromtimestamp(ts, _NY)
    minutes = local.hour * 60 + local.minute
    if 4 * 60 <= minutes < 9 * 60 + 30:
        return "pre"
    if 9 * 60 + 30 <= minutes < 16 * 60:
        return "regular"
    if 16 * 60 <= minutes < 20 * 60:
        return "post"
    return "cerrado"


async def _alpaca_quote(
    tenant_id: int, symbol: str, key: str, secret: str,
    transport: httpx.AsyncBaseTransport | None,
) -> ByokQuote | None:
    digest = hashlib.sha256(key.encode()).hexdigest()[:12]
    memo = _feed_memo.get((tenant_id, digest))
    feeds = [memo[1]] if memo and memo[0] > time.monotonic() else ["sip", "iex"]
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    url = f"{DATA_PROVIDER_CATALOG['alpaca'].base_url}/v2/stocks/{symbol}/snapshot"
    async def _query(client: httpx.AsyncClient) -> ByokQuote | None:
        for feed in feeds:
            resp = await client.get(url, params={"feed": feed}, headers=headers)
            if resp.status_code == 403 and feed == "sip" and len(feeds) > 1:
                continue  # el plan no incluye SIP: IEX es el feed gratis
            if resp.status_code != 200:
                return None
            quote = parse_alpaca_snapshot(resp.json(), feed)
            if quote is not None:
                _feed_memo[(tenant_id, digest)] = (
                    time.monotonic() + FEED_MEMO_TTL_SECONDS, feed,
                )
            return quote
        return None

    if transport is not None:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            return await _query(client)
    return await _query(_shared_byok_client())


async def _twelvedata_quote(
    symbol: str, key: str, transport: httpx.AsyncBaseTransport | None,
) -> ByokQuote | None:
    if "." in symbol:
        return None  # BRK.B en Twelve puede ser otro listado; no adivinar
    spec = DATA_PROVIDER_CATALOG["twelvedata"]
    if transport is not None:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            resp = await client.get(
                f"{spec.base_url}/quote",
                params={"symbol": symbol},
                headers={spec.auth_param: f"apikey {key}"},
            )
    else:
        client = _shared_byok_client()
        resp = await client.get(
            f"{spec.base_url}/quote",
            params={"symbol": symbol},
            headers={spec.auth_param: f"apikey {key}"},
        )
    if resp.status_code != 200:
        return None
    return parse_twelvedata_quote(resp.json())


async def _fetch_uncached(
    db: Session, tenant_id: int, provider: str, clean: str, key: str,
    transport: httpx.AsyncBaseTransport | None,
) -> ByokQuote | None:
    try:
        if provider == "alpaca":
            secret = await run_in_threadpool(stored_api_secret, db, tenant_id, provider)
            return (
                await _alpaca_quote(tenant_id, clean, key, secret, transport)
                if secret else None
            )
        return await _twelvedata_quote(clean, key, transport)
    except Exception:  # noqa: BLE001 - BYOK caido no tumba la ficha
        return None


async def fetch_byok_quote(
    db: Session, tenant_id: int, symbol: str,
    *, transport: httpx.AsyncBaseTransport | None = None,
) -> ByokQuote | None:
    """Precio BYOK del tenant o None. Nunca llama sin clave propia."""
    clean = eligible_symbol(symbol)
    if clean is None:
        return None
    # Poda de caducadas: sin ella el dict crece con cada simbolo/tenant
    # que pase por la ficha y nunca suelta nada.
    now_mono = time.monotonic()
    for stale in [k for k, v in _private_cache.items() if v[0] <= now_mono]:
        _private_cache.pop(stale, None)
    for provider in ("alpaca", "twelvedata"):
        key, _ns = await run_in_threadpool(resolve_provider_key, db, tenant_id, provider)
        if key is None:
            continue
        digest = hashlib.sha256(key.encode()).hexdigest()[:12]
        cache_key = (tenant_id, provider, clean, digest)
        cached = _private_cache.get(cache_key)
        if cached and cached[0] > time.monotonic():
            if cached[1] is not None:
                return cached[1]
            continue
        flight_key = (asyncio.get_running_loop(), cache_key)
        task = _inflight.get(flight_key)
        if task is None:
            async def fetch() -> ByokQuote | None:
                try:
                    quote = await _fetch_uncached(
                        db, tenant_id, provider, clean, key, transport,
                    )
                    ttl = (
                        PRIVATE_CACHE_TTL_SECONDS if quote
                        else PRIVATE_FAILURE_TTL_SECONDS
                    )
                    _private_cache[cache_key] = (time.monotonic() + ttl, quote)
                    return quote
                finally:
                    _inflight.pop(flight_key, None)

            task = asyncio.create_task(fetch())
            _inflight[flight_key] = task
            task.add_done_callback(
                lambda done: None if done.cancelled() else done.exception()
            )
        # Shield: que una pestana se desconecte no cancela la llamada
        # compartida que llenara la cache privada del tenant.
        quote = await asyncio.shield(task)
        if quote is not None:
            return quote
    return None


def overlay_byok_quote(base: ExtendedQuote, byok: ByokQuote, *, now: int) -> ExtendedQuote:
    """Sustituye el precio solo si el BYOK es mas fresco y de la misma sesion."""
    if byok.timestamp > now + 60:
        return base  # reloj del proveedor por delante: no se presenta como ahora
    bucket = _session_bucket(byok.timestamp)
    trading_date = datetime.fromtimestamp(byok.timestamp, _NY).date().isoformat()
    if base.price is None or base.status == "unavailable":
        # Sin Yahoo, el BYOK se presenta solo, fechado y con su fuente;
        # la sesion sale de la hora ET del dato, nunca de un calendario
        # inventado (festivo = la hora del ultimo dato manda en pantalla).
        session: SessionName = (
            bucket if datetime.fromtimestamp(now, _NY).weekday() < 5
            and _session_bucket(now) == bucket else "cerrado"
        )
        change = (
            byok.price - byok.previous_close
            if session == bucket and bucket in ("regular", "pre") and byok.previous_close
            else None
        )
        return ExtendedQuote(
            ticker=base.ticker,
            listing_symbol=base.ticker,
            status="retrasado" if bucket == "regular" and now - byok.timestamp > 1200 else "available",
            session=session,
            price_session=bucket if bucket != "cerrado" else "regular",
            price=byok.price,
            timestamp=byok.timestamp,
            currency=byok.currency,
            source=byok.source,
            fetched_at=now,
            trading_date=trading_date,
            previous_close=byok.previous_close,
            change=change,
            change_percent=(
                change / byok.previous_close * 100
                if change is not None and byok.previous_close else None
            ),
            open=byok.open,
            high=byok.high,
            low=byok.low,
            metrics_timestamp=byok.timestamp,
            metrics_session=trading_date,
        )
    if base.timestamp is None or byok.timestamp <= base.timestamp:
        return base
    if (base.currency or "USD").upper() != byok.currency:
        return base
    update: dict[str, Any] = {
        "price": byok.price,
        "timestamp": byok.timestamp,
        "source": byok.source,
        "fetched_at": now,
        "status": (
            "retrasado"
            if base.session == "regular" and now - byok.timestamp > 1200
            else "available"
        ),
    }
    if bucket == base.price_session:
        # Misma sesion: la variacion se recalcula contra la MISMA base
        # verificada que ya usaba la cotizacion (precio - variacion).
        if base.change is not None and base.price is not None:
            basis = base.price - base.change
            if basis > 0:
                update["change"] = byok.price - basis
                update["change_percent"] = update["change"] / basis * 100
    else:
        # La sesion giro entre Yahoo y el BYOK: precio y hora nuevos,
        # variacion retirada antes que restar contra otra sesion.
        update.update(
            price_session=bucket if bucket != "cerrado" else base.price_session,
            session=bucket if bucket != "cerrado" else "cerrado",
            trading_date=trading_date,
            change=None,
            change_percent=None,
        )
    if base.metrics_session == trading_date:
        if base.high is not None:
            update["high"] = max(base.high, byok.price)
        if base.low is not None:
            update["low"] = min(base.low, byok.price)
    return base.model_copy(update=update)


__all__ = [
    "ByokQuote",
    "eligible_symbol",
    "fetch_byok_quote",
    "overlay_byok_quote",
    "parse_alpaca_snapshot",
    "parse_twelvedata_quote",
]

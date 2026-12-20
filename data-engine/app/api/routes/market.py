"""Market indices endpoint: real index/futures/crypto quotes via Yahoo Finance.

Fuente: Yahoo Finance chart API (gratuita, sin key) con User-Agent de navegador.
Cache en memoria de 60s para no golpear Yahoo en cada carga de la home.
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from email.utils import format_datetime, parsedate_to_datetime
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.ui_errors import ui_error
from app.services import market_change, market_themes, movers_cache
from app.services.bounded_quote_batch import QuoteBatchPool
from app.services.provenance import SourceKind, coverage_for_age, provenance

router = APIRouter()

# F152: unidad explícita por serie. Los niveles de índice (^GSPC, ^IXIC) no
# son dólares - pintarlos como «7743,41 US$» era una unidad falsa. El front
# formatea según `unit`: "index" sin sufijo monetario, "usd" con US$.
_INDEXES = [
    {"symbol": "^GSPC", "name": "S&P 500", "unit": "index"},
    {"symbol": "^IXIC", "name": "Nasdaq Composite", "unit": "index"},
    {"symbol": "BTC-USD", "name": "Bitcoin", "unit": "usd"},
    {"symbol": "GC=F", "name": "Oro", "unit": "usd"},
    {"symbol": "SI=F", "name": "Plata", "unit": "usd"},
]

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

_cache: dict = {"at": 0.0, "items": [], "fetched_at": None}
_CACHE_TTL = 60.0
_FETCH_MAX_WORKERS = 5
_cache_lock = threading.RLock()


def _fetch_index(client: httpx.Client, symbol: str) -> dict | None:
    try:
        resp = _yahoo_chart_get(
            client, symbol, {"range": "5d", "interval": "1d"}, 15, max_wait=2.0
        )
        if resp.status_code != 200:
            return None
        payload = resp.json()
        result = payload["chart"]["result"][0]
        raw_closes = result["indicators"]["quote"][0]["close"]
        timestamps = result.get("timestamp") or []
        meta = result.get("meta") or {}
        tz_name = meta.get("exchangeTimezoneName")

        def _positive_number(value: object) -> float | None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            number = float(value)
            return number if math.isfinite(number) and number > 0 else None

        def _market_day(epoch: object) -> str | None:
            number = _positive_number(epoch)
            if number is None or not isinstance(tz_name, str) or not tz_name:
                return None
            try:
                from zoneinfo import ZoneInfo

                return datetime.fromtimestamp(number, ZoneInfo(tz_name)).date().isoformat()
            except (KeyError, ValueError, OverflowError, OSError):
                return None

        def _missing_session_between(first_day: str | None, last_day: str | None) -> bool:
            # Sesión intermedia SIN cierre disponible (barra con close null):
            # comparar contra el cierre anterior la abarcaría y la pintaría
            # como «cambio de sesión» (medido 16-dic-2026 en ^IBEX y los
            # índices europeos: Yahoo servía la barra del 15-dic con close
            # null y el cambio salía contra el cierre del 14-dic). Festivos
            # y fines de semana no generan barra, así que un hueco limpio
            # sigue siendo comparable. Sin zona/timestamps no se puede
            # demostrar el hueco: se conserva el comportamiento anterior.
            if first_day is None or last_day is None or first_day >= last_day:
                return False
            days = set()
            for stamp in timestamps:
                day = _market_day(stamp)
                if day is not None:
                    days.add(day)
            return any(first_day < day < last_day for day in days)

        # MISMA foto que /mercados (lib/market/live-quotes.ts
        # parseYahooQuote + referenceCloseFromBars): precio en vivo
        # regularMarketPrice contra el cierre de referencia de las velas
        # diarias. Antes Inicio/Explorar restaban las dos últimas velas:
        # en sesión, con la vela de hoy aún sin cierre (null), eso era la
        # variación de AYER (−1,2 %) mientras Mercados daba la de hoy
        # (−0,30 %) para el mismo S&P 500.
        live_price = _positive_number(meta.get("regularMarketPrice"))
        live_time = _positive_number(meta.get("regularMarketTime"))
        if live_price is not None and live_time is not None:
            bars = [
                (timestamps[i], _positive_number(value))
                for i, value in enumerate(raw_closes)
                if i < len(timestamps) and _positive_number(timestamps[i]) is not None
                and _positive_number(value) is not None
            ]
            quote_day = _market_day(live_time)
            last_bar_day = _market_day(bars[-1][0]) if bars else None
            if quote_day is None or last_bar_day is None:
                return None
            if quote_day == last_bar_day:
                # Sesión en curso o cerrada hoy: referencia = cierre anterior.
                if len(bars) < 2:
                    return None
                previous = bars[-2][1]
                previous_day = _market_day(bars[-2][0])
            else:
                # Cotización de un día sin vela (premercado/finde): la última.
                previous = bars[-1][1]
                previous_day = last_bar_day
            if previous is None or _missing_session_between(previous_day, quote_day):
                return None
            change = live_price - previous
            change_percent = (change / previous) * 100
            if not math.isfinite(change) or not math.isfinite(change_percent):
                return None
            return {
                "symbol": symbol,
                "priceAsOf": int(live_time),
                "sessionDate": quote_day,
                "price": round(live_price, 2),
                "change": round(float(change), 2),
                "changePercent": round(change_percent, 2),
            }
        valid = [(i, value) for i, value in enumerate(raw_closes) if value is not None]
        closes = [value for _, value in valid]
        if len(closes) < 2:
            return None
        last, previous = closes[-1], closes[-2]
        # Sin cierre previo REAL no hay variacion medible, y publicarla como
        # 0.00% afirma "hoy plano" sobre un dato inexistente. El tipo
        # MarketIndex declara changePercent como `number` (no null) en
        # lib/actions/market.actions.ts, asi que en vez de meter un null que
        # contradiria ese contrato la serie no se publica: el hueco sale por
        # `coverage` (partial/empty), que la UI ya declara como tal.
        # Validate the actual pair, not a filtered replacement: silently
        # skipping an invalid newest observation would publish an older price.
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not math.isfinite(value) or value <= 0 for value in (last, previous)):
            return None
        last_idx = valid[-1][0]
        prev_idx = valid[-2][0]
        if _missing_session_between(
            _market_day(timestamps[prev_idx]) if prev_idx < len(timestamps) else None,
            _market_day(timestamps[last_idx]) if last_idx < len(timestamps) else None,
        ):
            return None
        change = last - previous
        change_percent = (change / previous) * 100
        if not math.isfinite(change) or not math.isfinite(change_percent):
            return None
        candle_at = timestamps[last_idx] if last_idx < len(timestamps) else None
        # El timestamp de la vela diaria es el INICIO de la sesión (09:30 NY
        # en índices, 00:00 en futuros, 19:00 NY = 00:00 UTC en BTC), no la
        # hora de actualización: pintarlo como «Actualizado 09:30» era falso
        # y mezclaba días (BTC del sábado bajo «Sesión del viernes»). La
        # observación real es regularMarketTime; la sesión es el día de la
        # vela en la zona del mercado, declarado aparte.
        market_time = meta.get("regularMarketTime")
        observed_at = (
            int(market_time)
            if isinstance(market_time, (int, float))
            and not isinstance(market_time, bool)
            and math.isfinite(market_time)
            and market_time > 0
            else candle_at
        )
        session_date = _market_day(candle_at)
        return {
            "symbol": symbol,
            "priceAsOf": observed_at,
            "sessionDate": session_date,
            "price": round(float(last), 2),
            "change": round(float(change), 2),
            "changePercent": round(change_percent, 2),
        }
    except (_YahooCandlesUnavailable, httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        return None


_QUOTE_CACHE_TTL = 60.0
_QUOTE_CACHE_MAX = 512
_quote_cache: OrderedDict[str, dict] = OrderedDict()
_quote_cache_lock = threading.RLock()

_YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart"
_YAHOO_CHART_FALLBACK_URL = "https://query2.finance.yahoo.com/v8/finance/chart"

# Un solo cliente HTTP para /quote y /candles: antes cada fallo de caché abría
# un httpx.Client nuevo (DNS + TCP + TLS a Yahoo en cada petición). httpx.Client
# es seguro entre hilos, y las rutas síncronas corren en el threadpool.
# Timeouts: conectar 5 s (Yahoo caído no bloquea un hilo 15 s solo en el
# handshake), esperar un hueco del pool 5 s, lectura 15 s (quote) / 20 s (velas).
_YAHOO_QUOTE_TIMEOUT = httpx.Timeout(15.0, connect=5.0, pool=5.0)
_YAHOO_CANDLES_TIMEOUT = httpx.Timeout(20.0, connect=5.0, pool=5.0)
_YAHOO_LIMITS = httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30.0)
_yahoo_client: httpx.Client | None = None
_yahoo_client_lock = threading.Lock()


def _shared_yahoo_client() -> httpx.Client:
    """Cliente Yahoo compartido (keep-alive); se recrea si alguien lo cerró."""
    global _yahoo_client
    with _yahoo_client_lock:
        if _yahoo_client is None or _yahoo_client.is_closed:
            _yahoo_client = httpx.Client(
                headers=dict(_HEADERS), timeout=_YAHOO_QUOTE_TIMEOUT, limits=_YAHOO_LIMITS
            )
        return _yahoo_client


def close_shared_yahoo_client() -> None:
    """Cierra el cliente compartido (apagado del proceso y tests)."""
    global _yahoo_client
    with _yahoo_client_lock:
        if _yahoo_client is not None:
            _yahoo_client.close()
        _yahoo_client = None

# La conversión de clases US punto->guion (BRK.B -> BRK-B) vive en el
# conector Yahoo (fuente única); aquí se reexporta con el nombre histórico.
from app.services.connectors.yahoo import yahoo_chart_symbol as _yahoo_chart_symbol
from app.services.connectors.yahoo_gate import YahooBusy, blocked_seconds, note_rate_limited, pace_sync
from app.services.data_source_health import get_data_source_registry


def _yahoo_chart_get(client, symbol, params, timeout, *, max_wait=3.0):
    """GET chart sincrono tras la compuerta compartida de Yahoo.

    Indices, quote y velas llamaban a query1 sin ritmo, sin breaker y
    sin registrar salud: su rafaga disparaba el 429, el banner degradaba
    por otros carriles y reintentar en la ficha volvia a golpear contra
    el limite activo sin recuperarse. Ahora: circuito abierto o
    cooldown = sin llamada y 503 limitado con Retry-After; fallo
    transitorio (red/5xx) = un intento en query2; 429/999 = cooldown
    global y SIN reintento inmediato (limite por IP). Un solo registro
    de salud por llamada logica; el exito republica salud y el banner
    se recupera en el siguiente sondeo.
    """
    registry = get_data_source_registry()
    skip, _fallback = registry.should_use_fallback("yahoo_finance")
    if skip:
        blocked = blocked_seconds()
        raise _YahooCandlesUnavailable(
            limited=True,
            retry_after=str(max(1, math.ceil(blocked))) if blocked > 0 else None,
        )
    last_resp = None
    last_exc = None
    for attempt, base_url in enumerate((_YAHOO_CHART_URL, _YAHOO_CHART_FALLBACK_URL)):
        try:
            pace_sync(max_wait)
        except YahooBusy:
            if attempt == 0:
                registry.get_status("yahoo_finance").release_probe()
                blocked = blocked_seconds()
                raise _YahooCandlesUnavailable(
                    limited=True,
                    retry_after=str(max(1, math.ceil(blocked))) if blocked > 0 else None,
                ) from None
            break
        try:
            resp = client.get(f"{base_url}/{symbol}", params=params, timeout=timeout)
        except httpx.HTTPError as exc:
            last_exc = exc
            continue
        if resp.status_code in (429, 999):
            note_rate_limited(resp.headers.get("Retry-After"))
            registry.record_failure(
                "yahoo_finance", f"HTTP {resp.status_code}: rate limit o CAPTCHA probable"
            )
            return resp
        if resp.status_code in (400, 404):
            registry.get_status("yahoo_finance").record_reachable()
            return resp
        if resp.status_code == 200:
            registry.record_success("yahoo_finance")
            return resp
        if resp.status_code >= 500:
            last_resp = resp
            continue
        registry.record_failure("yahoo_finance", f"HTTP {resp.status_code}")
        return resp
    if last_resp is not None:
        registry.record_failure("yahoo_finance", f"HTTP {last_resp.status_code}")
        return last_resp
    registry.record_failure(
        "yahoo_finance", f"error de red: {type(last_exc).__name__ if last_exc else 'sin hueco'}"
    )
    raise _YahooCandlesUnavailable() from last_exc

logger = logging.getLogger(__name__)


def _bar_in_open_session(meta: dict, bar_ts, *, now_ts: float | None = None) -> bool:
    """True si la barra pertenece a la sesion regular en curso (aun sin cierre)."""
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    start, end = period.get("start"), period.get("end")
    if not all(isinstance(v, (int, float)) for v in (start, end, bar_ts)):
        return False
    now_ts = time.time() if now_ts is None else now_ts
    return start <= now_ts < end and bar_ts >= start


def _fetch_yahoo_quote(client: httpx.Client, symbol: str) -> dict | None:
    """Cotización puntual via Yahoo chart API con shape Finnhub {c,d,dp,h,l,o,pc}.

    Yahoo es la única fuente gratuita sin key que cubre mercados no-US
    (IBEX .MC, .PA, .DE...); Finnhub free no los sirve. Devuelve None ante
    cualquier dato incompleto en lugar de inventar valores.
    """
    def number(value, *, positive=False, timestamp=False):
        if value is None or isinstance(value, bool):
            return None
        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(result) or (positive and result <= 0):
            return None
        if timestamp and (result < 0 or not result.is_integer()):
            return None
        return int(result) if timestamp else result

    symbol = _yahoo_chart_symbol(symbol)
    try:
        resp = _yahoo_chart_get(
            client, symbol, {"range": "5d", "interval": "1d"}, _YAHOO_QUOTE_TIMEOUT
        )
    except _YahooCandlesUnavailable:
        return None
    if resp.status_code != 200:
        return None
    try:
        result = resp.json()["chart"]["result"][0]
        quote = result["indicators"]["quote"][0]
        closes_raw = quote["close"]
        # Tras el cierre Yahoo tarda horas en rellenar `close` de la vela del
        # dia (llega None) aunque meta.regularMarketPrice ya es el cierre
        # (medido 27-oct-2026 20:14 ET: AAPL servia el cierre del 26 con
        # cd=26 teniendo regularMarketPrice=347.1 de las 20:00 ET). Solo si
        # el sello del propio proveedor (regularMarketTime) es posterior al fin
        # de la sesion regular de esa vela, esa vela se da por cerrada.
        _meta0 = result.get("meta") or {}
        _stamps0 = result.get("timestamp") or []
        _reg = ((_meta0.get("currentTradingPeriod") or {}).get("regular")) or {}
        _rmt, _rmp = _meta0.get("regularMarketTime"), _meta0.get("regularMarketPrice")
        if (
            closes_raw
            and closes_raw[-1] is None
            and len(_stamps0) == len(closes_raw)
            and all(number(v, timestamp=True) is not None for v in (
                _reg.get("start"), _reg.get("end"), _rmt, _stamps0[-1],
            ))
            and number(_rmp, positive=True) is not None
            and _reg["start"] <= _stamps0[-1] < _reg["end"]
            and _rmt >= _reg["end"]
        ):
            closes_raw = list(closes_raw)
            closes_raw[-1] = float(_rmp)
        # Indice de la ultima vela con cierre no nulo: al filtrar el array se
        # pierde la alineacion con result["timestamp"], y la fecha honesta de
        # "c" es la de SU vela (desbloquea el etiquetado de ultimo cierre,
        # F358). Velas colgantes en None (dia en curso sin cierre) no mueven
        # la fecha al futuro.
        last_idx = next(
            (i for i in range(len(closes_raw) - 1, -1, -1) if closes_raw[i] is not None),
            None,
        )
        meta = result.get("meta") or {}
        # La barra de la sesion EN CURSO es provisional (Yahoo la rellena con el
        # ultimo precio): no es un cierre. Se descarta para que "c"/"cd" sean
        # el ultimo cierre oficial (medido 19-oct-2026: CGEO.L daba 4.205 con
        # fecha 19-oct a mitad de sesion LSE; el cierre oficial era 4.255 del 16).
        stamps_raw = result.get("timestamp") or []
        last_bar_ts = stamps_raw[last_idx] if last_idx is not None and last_idx < len(stamps_raw) else None
        if last_idx is not None and _bar_in_open_session(meta, last_bar_ts):
            closes_raw = list(closes_raw)[:last_idx]
            last_idx = next(
                (i for i in range(len(closes_raw) - 1, -1, -1) if closes_raw[i] is not None),
                None,
            )
        closes = [value for value in closes_raw if value is not None]
        if last_idx is None or not closes:
            return None
        last = number(closes[-1], positive=True)
        if last is None:
            return None
        # Cierre previo REAL o None: antes caia a `last` y la variacion salia
        # como 0,00 % inventado (sin cierre previo no hay variacion que dar).
        if len(closes) >= 2:
            previous = number(closes[-2], positive=True)
        else:
            cpc = meta.get("chartPreviousClose")
            previous = number(cpc, positive=True)
        if previous is not None and previous <= 0:
            previous = None
        # Sesión intermedia SIN cierre (barra con close null) entre el cierre
        # previo y el último: la variación abarcaría una sesión que no consta
        # presentándose como cambio de sesión (medido 16-dic-2026: Yahoo
        # servía índices europeos con el 15-dic en close null). pc también
        # queda None: sin fecha propia, un «cierre previo» de hace dos
        # sesiones induce el mismo error. Festivos/fines de semana no generan
        # barra y siguen siendo comparables.
        if previous is not None and len(closes) >= 2 and len(stamps_raw) >= len(closes_raw):
            valid_idx = [i for i, value in enumerate(closes_raw) if value is not None]
            tz_name_gap = meta.get("exchangeTimezoneName")
            tz_gap = None
            if len(valid_idx) >= 2 and isinstance(tz_name_gap, str) and tz_name_gap:
                try:
                    from zoneinfo import ZoneInfo

                    tz_gap = ZoneInfo(tz_name_gap)
                except (KeyError, ValueError):
                    tz_gap = None
            if tz_gap is not None:
                from datetime import datetime as _dt_gap

                def _gap_day(i):
                    try:
                        return _dt_gap.fromtimestamp(stamps_raw[i], tz_gap).date()
                    except (TypeError, ValueError, OverflowError, OSError):
                        return None

                days = [_gap_day(i) for i in range(len(closes_raw))]
                if all(day is not None for day in days):
                    last_day, prev_day = days[valid_idx[-1]], days[valid_idx[-2]]
                    if any(prev_day < day < last_day for day in days):
                        previous = None
        # Todas las magnitudes deben pertenecer a la misma vela seleccionada;
        # no tomar el último OHLC provisional tras descartar su cierre.
        def selected_value(key):
            values = quote.get(key) or []
            value = values[last_idx] if last_idx < len(values) else None
            # Dato ausente -> None; antes se rellenaba con el cierre y el
            # rango del dia salia 0 (maxima = minima = apertura = cierre).
            return number(value, positive=True)

        change = number(last - previous) if previous is not None else None
        timestamps = result.get("timestamp") or []
        candle_ts = number(timestamps[last_idx], timestamp=True) if last_idx < len(timestamps) else None
        candle_date = None
        if candle_ts is not None:
            from datetime import datetime
            from zoneinfo import ZoneInfo

            # cd exige zona de mercado VALIDA: sin ella, una fecha UTC podria
            # ser el dia equivocado cerca de medianoche local, y una fecha
            # mal zonificada es peor que ninguna (fail closed: ct sigue
            # viajando, cd queda None).
            tz_name = meta.get("exchangeTimezoneName")
            tz = None
            if isinstance(tz_name, str) and tz_name:
                try:
                    tz = ZoneInfo(tz_name)
                except (KeyError, ValueError):
                    tz = None
            if tz is not None:
                try:
                    candle_date = datetime.fromtimestamp(candle_ts, tz).date().isoformat()
                except (ValueError, OverflowError, OSError):
                    candle_ts = None
        return {
            "c": last,
            # Preserve the daily candle contract; paper fills use timestamped spot only.
            "live_c": number(meta.get("regularMarketPrice"), positive=True),
            "live_t": number(meta.get("regularMarketTime"), timestamp=True),
            "currency": meta.get("currency"),
            "d": change,
            "dp": number(change / previous * 100) if change is not None else None,
            "h": selected_value("high"),
            "l": selected_value("low"),
            "o": selected_value("open"),
            "pc": previous,
            # Fecha real de la vela que publica "c" (epoch y fecha ISO en la
            # zona del mercado); None si Yahoo no sirvio timestamps - nunca
            # se inventa.
            "ct": int(candle_ts) if isinstance(candle_ts, (int, float)) else None,
            "cd": candle_date,
        }
    except (KeyError, IndexError, TypeError, ValueError):
        return None


@router.get("/quote/{symbol}")
def market_quote(symbol: str) -> dict:
    """Cotización puntual con shape Finnhub, fuente Yahoo Finance chart API.

    Revive el fallback del frontend (getStockQuote) para tickers que Finnhub
    free no cubre (IBEX .MC y otros mercados). Caché en memoria de 60s por
    símbolo para no golpear Yahoo en bucles (watchlist, overview).
    """
    normalized = symbol.strip().upper()
    # Un simbolo con caracteres de control ("%00") rompia la URL de Yahoo en
    # httpx (InvalidURL -> 500). Nunca hay cotizacion para eso: 404.
    if not normalized or not normalized.isprintable() or len(normalized) > 32:
        raise HTTPException(status_code=404, detail=ui_error(404, "no_quote_available").detail)
    now = time.monotonic()
    with _quote_cache_lock:
        cached = _quote_cache.get(normalized)
        if cached and now - cached["at"] < _QUOTE_CACHE_TTL:
            _quote_cache.move_to_end(normalized)
            return cached["data"]
    data = _fetch_yahoo_quote(_shared_yahoo_client(), normalized)
    if not data:
        raise HTTPException(status_code=404, detail=ui_error(404, "no_quote_available").detail)
    with _quote_cache_lock:
        _quote_cache[normalized] = {"at": now, "data": data}
        _quote_cache.move_to_end(normalized)
        while len(_quote_cache) > _QUOTE_CACHE_MAX:
            _quote_cache.popitem(last=False)
    return data


# --- Lote para el sondeo de oportunidades del Inicio ---------------------
# El Inicio probaba N candidatas con N fetches desde Vercel (cache en
# memoria de 45s por instancia serverless: cada instancia fria era un miss).
# El lote concentra la lectura en el backend con cache Redis compartida de
# 60s (MISMA frescura que la cache en memoria del single de arriba): una
# llamada por carga en vez de N, y los misses se comparten entre usuarios y
# workers de gunicorn. Redis caido -> fail-open al fetch directo.
_QUOTES_BATCH_MAX = 30
_QUOTES_BATCH_DEADLINE_SECONDS = 6.0
_quote_batch_pool = QuoteBatchPool(capacity=4)
_QUOTE_REDIS_PREFIX = "cavaai:market:quote:"


def _quote_redis_key(symbol: str) -> str:
    return f"{_QUOTE_REDIS_PREFIX}{symbol}"


def _batch_redis_client():
    """Cliente Redis del cache layer (backoff interno); None si no disponible."""
    try:
        from app.core.cache import _redis_client

        return _redis_client()
    except Exception:  # noqa: BLE001 - cache best-effort
        return None


class MarketQuotesBatchIn(BaseModel):
    symbols: list[str]


def _normalize_batch_symbols(symbols: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for raw in symbols:
        normalized = raw.strip().upper()
        # Misma regla que el single: nada de controles ni longitudes locas.
        if not normalized or not normalized.isprintable() or len(normalized) > 32:
            continue
        seen.setdefault(normalized)
    return list(seen)


@router.post("/quotes/batch")
def market_quotes_batch(body: MarketQuotesBatchIn) -> dict:
    """Cotizaciones por lote (shape Finnhub via Yahoo), cache Redis 60s.

    Respuesta por simbolo: payload o null (sin dato NUNCA es error global).
    """
    deadline = time.monotonic() + _QUOTES_BATCH_DEADLINE_SECONDS
    if len(body.symbols) > _QUOTES_BATCH_MAX:
        raise HTTPException(
            status_code=400,
            detail=ui_error(400, "quotes_batch_too_large").detail,
        )
    symbols = _normalize_batch_symbols(body.symbols)
    if not symbols:
        return {"quotes": {}}

    redis_client = _batch_redis_client()
    now = time.monotonic()
    quotes: dict[str, dict | None] = {}
    l1_misses: list[str] = []
    with _quote_cache_lock:
        for symbol in symbols:
            # L1: la cache en memoria del single (60s), misma frescura.
            cached = _quote_cache.get(symbol)
            if cached and now - cached["at"] < _QUOTE_CACHE_TTL:
                _quote_cache.move_to_end(symbol)
                quotes[symbol] = cached["data"]
            else:
                l1_misses.append(symbol)

    misses: list[str] = []
    # L2: Redis compartida entre workers y usuarios (single mget + backfill L1).
    if l1_misses and redis_client is not None:
        try:
            raw_values = redis_client.mget([_quote_redis_key(symbol) for symbol in l1_misses])
        except Exception:  # noqa: BLE001 - fail-open al fetch
            logger.warning("quote cache: lectura Redis fallo; fail-open al fetch", exc_info=True)
            misses = list(l1_misses)
        else:
            backfill: list[tuple[str, dict]] = []
            for symbol, raw in zip(l1_misses, raw_values, strict=False):
                if not raw:
                    misses.append(symbol)
                    continue
                try:
                    decoded = json.loads(raw)
                except Exception:  # noqa: BLE001 - entrada corrupta -> fetch
                    misses.append(symbol)
                    continue
                quotes[symbol] = decoded
                if decoded:
                    backfill.append((symbol, decoded))
            if backfill:
                fill_at = time.monotonic()
                with _quote_cache_lock:
                    for symbol, data in backfill:
                        _quote_cache[symbol] = {"at": fill_at, "data": data}
                        _quote_cache.move_to_end(symbol)
                    while len(_quote_cache) > _QUOTE_CACHE_MAX:
                        _quote_cache.popitem(last=False)
    else:
        misses = l1_misses

    if misses:
        client = _shared_yahoo_client()
        fetched = _quote_batch_pool.fetch(
            misses, lambda symbol: _fetch_yahoo_quote(client, symbol), deadline,
        )
        to_redis: list[tuple[str, dict]] = []
        write_at = time.monotonic()
        with _quote_cache_lock:
            for symbol, data in fetched.items():
                quotes[symbol] = data
                if not data:
                    continue
                _quote_cache[symbol] = {"at": write_at, "data": data}
                _quote_cache.move_to_end(symbol)
                to_redis.append((symbol, data))
            while len(_quote_cache) > _QUOTE_CACHE_MAX:
                _quote_cache.popitem(last=False)
        if redis_client is not None and to_redis:
            try:
                pipe = redis_client.pipeline()
                ttl = int(_QUOTE_CACHE_TTL)
                for symbol, data in to_redis:
                    pipe.set(_quote_redis_key(symbol), json.dumps(data), ex=ttl)
                pipe.execute()
            except Exception:  # noqa: BLE001 - no cachear nunca rompe la lectura
                logger.warning("quote cache: escritura Redis fallo; se sirve sin cache", exc_info=True)
    return {"quotes": quotes}


_CANDLES_CACHE_TTL = 900.0
_CANDLES_CACHE_MAX = 128
_candles_cache: dict[tuple, dict] = {}
_candles_cache_lock = threading.RLock()

_YAHOO_INTERVAL_BY_RESOLUTION = {"D": "1d", "W": "1wk", "M": "1mo", "60": "60m"}

# La ventana que se pide a Yahoo se agrupa (día para velas diarias o
# superiores, 5 min para horarias) y la respuesta se filtra a la ventana
# exacta de cada petición. Antes la clave de caché llevaba los límites
# exactos en segundos (`to` = ahora), así que NUNCA acertaba entre dos
# visitas ni entre el snapshot y el gráfico de la misma ficha: cada primer
# render pagaba un fetch frío a Yahoo, y los reintentos del frontend
# multiplicaban fetches idénticos en paralelo hasta que Yahoo tardaba o
# limitaba y la ficha salía con 0 velas.
_CANDLES_BUCKET_SECONDS = {"1d": 86400, "1wk": 86400, "1mo": 86400, "60m": 300}


def _candles_fetch_window(from_ts: int, to_ts: int, interval: str) -> tuple[int, int]:
    bucket = _CANDLES_BUCKET_SECONDS.get(interval, 86400)
    start = (from_ts // bucket) * bucket
    end = ((to_ts + bucket - 1) // bucket) * bucket
    return start, max(end, start + bucket)


def _filter_candles_to_window(payload: dict, from_ts: int, to_ts: int) -> dict | None:
    """Solo las velas de la ventana exacta pedida; None si no queda ninguna.

    Un payload sin arrays c/t se devuelve tal cual (contrato histórico de
    los fakes de test); con velas, ninguna fuera de [from, to] se sirve.
    """
    stamps = payload.get("t")
    closes = payload.get("c")
    if not isinstance(stamps, list) or not isinstance(closes, list) or not closes:
        return payload
    keep = [i for i, stamp in enumerate(stamps) if isinstance(stamp, (int, float)) and from_ts <= stamp <= to_ts]
    if not keep:
        return None
    if len(keep) == len(stamps):
        return payload
    filtered = dict(payload)
    for key in ("t", "c", "o", "h", "l", "v"):
        values = payload.get(key)
        if isinstance(values, list):
            filtered[key] = [values[i] if i < len(values) else None for i in keep]
    return filtered


# Singleflight por clave: N peticiones concurrentes de la misma ventana
# comparten un solo fetch a Yahoo; el resto espera y lee la caché.
_candles_fetch_locks: dict[tuple, list] = {}
_candles_fetch_locks_guard = threading.Lock()


@contextmanager
def _candles_fetch_lock(key: tuple):
    with _candles_fetch_locks_guard:
        entry = _candles_fetch_locks.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    entry[0].acquire()
    try:
        yield
    finally:
        entry[0].release()
        with _candles_fetch_locks_guard:
            entry[1] -= 1
            if entry[1] == 0 and _candles_fetch_locks.get(key) is entry:
                del _candles_fetch_locks[key]


class _YahooCandlesUnavailable(RuntimeError):
    def __init__(self, *, limited: bool = False, retry_after: str | None = None) -> None:
        super().__init__("Yahoo candles unavailable")
        self.limited = limited
        self.retry_after = retry_after


def _candle_retry_after(value: str | None) -> str | None:
    """Solo reenviar delay-seconds o una fecha HTTP válida, nunca texto crudo."""
    if not value:
        return None
    raw = value.strip()
    if raw.isascii() and raw.isdecimal():
        return raw if len(raw) <= 10 else None
    try:
        when = parsedate_to_datetime(raw)
        if when.tzinfo is not None:
            return format_datetime(when.astimezone(UTC), usegmt=True)
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def _fetch_yahoo_candles(
    client: httpx.Client, symbol: str, from_ts: int, to_ts: int, interval: str
) -> dict | None:
    """Velas históricas vía Yahoo chart API con shape Finnhub {s,c,t,o,h,l,v}.

    Finnhub free no sirve /stock/candle para mercados no-US; Yahoo sí. Las
    posiciones con close null (huecos) se descartan en TODOS los arrays para
    mantener la alineación por índice que espera el frontend.
    """
    symbol = _yahoo_chart_symbol(symbol)
    resp = _yahoo_chart_get(
        client,
        symbol,
        {"period1": from_ts, "period2": to_ts, "interval": interval},
        _YAHOO_CANDLES_TIMEOUT,
    )
    if resp.status_code == 429:
        raise _YahooCandlesUnavailable(limited=True, retry_after=_candle_retry_after(resp.headers.get("Retry-After")))
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise _YahooCandlesUnavailable()
    try:
        chart = resp.json()["chart"]
        if chart.get("error"):
            raise _YahooCandlesUnavailable()
        results = chart["result"]
        if results is None or results == []:
            return None
        if not isinstance(results, list):
            raise _YahooCandlesUnavailable()
        result = results[0]
        timestamps = result.get("timestamp")
        indicators = result.get("indicators")
        if (timestamps is not None and not isinstance(timestamps, list)) or (
            indicators is not None and not isinstance(indicators, dict)
        ):
            raise _YahooCandlesUnavailable()
        quotes = (indicators or {}).get("quote")
        if quotes is not None and not isinstance(quotes, list):
            raise _YahooCandlesUnavailable()
        quote = quotes[0] if quotes else {}
        closes_raw = quote.get("close")
        # No iterar caracteres, claves ni escalares como si fueran observaciones.
        # Un resultado vacío puede no traer ninguna de las dos series.
        if closes_raw is not None and not isinstance(closes_raw, list):
            raise _YahooCandlesUnavailable()
        if (timestamps is None and closes_raw) or (closes_raw is None and timestamps):
            raise _YahooCandlesUnavailable()
        if not timestamps or not closes_raw:
            return None

        def optional_array(key: str) -> list:
            values = quote.get(key)
            return values if isinstance(values, list) else []

        opens_raw = optional_array("open")
        highs_raw = optional_array("high")
        lows_raw = optional_array("low")
        volumes_raw = optional_array("volume")
        t: list[int] = []
        c: list[float] = []
        o: list[float | None] = []
        h: list[float | None] = []
        l: list[float | None] = []
        v: list[float | None] = []
        def optional_value(values: list, index: int) -> float | None:
            if index >= len(values) or values[index] is None or isinstance(values[index], bool):
                return None
            try:
                value = float(values[index])
            except (TypeError, ValueError, OverflowError):
                return None
            return value if math.isfinite(value) else None

        for index in range(len(closes_raw)):
            close = optional_value(closes_raw, index)
            stamp = optional_value(timestamps, index)
            if close is None or stamp is None or stamp < 0 or not stamp.is_integer():
                continue
            t.append(int(stamp))
            c.append(close)
            o.append(optional_value(opens_raw, index))
            h.append(optional_value(highs_raw, index))
            l.append(optional_value(lows_raw, index))
            # F318: volumen desconocido = None (la UI muestra N/D y el
            # análisis técnico lo ignora), nunca un 0.0 fabricado que se
            # presenta como dato conocido y arrastra las medias a 0/0.
            volume = optional_value(volumes_raw, index)
            v.append(volume if volume is not None and volume >= 0 else None)
        if not c:
            return None
        # Serie declarada: velas Yahoo (OHLC ajustado por splits), distinta
        # de la serie canonica de cierres oficiales de market_prices que
        # evaluan las alertas. Sin fuente, la ficha pintaba su ultimo cierre
        # sin decir de que serie salia (ASTS: 59,71 frente a 23,02 evaluado).
        payload = {"s": "ok", "c": c, "t": t, "o": o, "h": h, "l": l, "v": v, "source": "Yahoo Finance"}
        # Divisa de ESTA misma respuesta de Yahoo (GBp en LSE, ZAc en JSE...): las
        # velas no la traen por fila, y sin ella la cabecera no puede probar la unidad.
        meta_currency = (result.get("meta") or {}).get("currency")
        if isinstance(meta_currency, str) and meta_currency.strip():
            payload["currency"] = meta_currency.strip()
        return payload
    except (AttributeError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise _YahooCandlesUnavailable() from exc


@router.get("/candles/{symbol}", responses={
    404: {"description": "No hay velas para el símbolo o en el intervalo solicitado"},
    502: {"description": "El proveedor de velas no responde correctamente"},
    503: {
        "description": "El proveedor de velas está limitando las consultas temporalmente",
        "headers": {"Retry-After": {
            "description": "Espera indicada por el proveedor, si es conocida (segundos o fecha HTTP)",
            "schema": {"type": "string"},
        }},
    },
})
def market_candles(
    symbol: str,
    from_ts: int = Query(alias="from", ge=0),
    to_ts: int = Query(alias="to", ge=1),
    resolution: Literal["D", "W", "M", "60"] = "D",
) -> dict:
    """Velas históricas con shape Finnhub, fuente Yahoo Finance chart API.

    Fallback del frontend (getCandles) para mercados que Finnhub free no
    cubre (IBEX .MC y otros). Caché en memoria de 15 min por (símbolo,
    resolución y ventana agrupada); la respuesta se filtra siempre a los
    límites exactos pedidos, así dos rangos distintos nunca comparten
    velas fuera de su ventana. El final (`to`) debe ser posterior al
    inicio (`from`), o la petición se rechaza con 422.
    """
    normalized = symbol.strip().upper()
    if to_ts <= from_ts:
        raise ui_error(422, "invalid_candle_window")
    if not normalized or not normalized.isprintable() or len(normalized) > 32:
        raise HTTPException(status_code=404, detail=ui_error(404, "no_candles_available").detail)
    interval = _YAHOO_INTERVAL_BY_RESOLUTION[resolution]
    fetch_from, fetch_to = _candles_fetch_window(from_ts, to_ts, interval)
    cache_key = (normalized, interval, fetch_from, fetch_to)

    # Horarias en caché solo 5 min: la vela en curso se mueve.
    cache_ttl = 300.0 if interval == "60m" else _CANDLES_CACHE_TTL

    def cached_payload() -> dict | None:
        with _candles_cache_lock:
            cached = _candles_cache.get(cache_key)
            if cached and time.monotonic() - cached["at"] < cache_ttl:
                return cached["data"]
        return None

    data = cached_payload()
    if data is None:
        # Singleflight: quien espera re-lee la caché antes de fetchear.
        with _candles_fetch_lock(cache_key):
            data = cached_payload()
            if data is None:
                try:
                    data = _fetch_yahoo_candles(
                        _shared_yahoo_client(), normalized, fetch_from, fetch_to, interval,
                    )
                except _YahooCandlesUnavailable as exc:
                    if exc.limited:
                        error = ui_error(503, "candle_provider_limited")
                        if exc.retry_after is not None:
                            error.headers = {"Retry-After": exc.retry_after}
                        raise error from None
                    raise ui_error(502, "candle_provider_unavailable") from None
                if data:
                    with _candles_cache_lock:
                        if len(_candles_cache) >= _CANDLES_CACHE_MAX:
                            _candles_cache.clear()
                        _candles_cache[cache_key] = {"at": time.monotonic(), "data": data}
    filtered = _filter_candles_to_window(data, from_ts, to_ts) if data else None
    if not filtered:
        raise HTTPException(status_code=404, detail=ui_error(404, "no_candles_available").detail)
    return filtered


@router.get("/indices")
def market_indices() -> dict:
    now = time.monotonic()
    with _cache_lock:
        cache_hit = now - _cache["at"] < _CACHE_TTL and bool(_cache["items"])
        items = list(_cache["items"]) if cache_hit else []
        fetched_at = _cache["fetched_at"] if cache_hit else None
    if not cache_hit:
        items = []
        headers = dict(_HEADERS)
        # Yahoo respeta mejor el UA completo; el proxy/rate limit es suave a 5 tickers.
        with httpx.Client(headers=headers) as client, ThreadPoolExecutor(
            max_workers=min(_FETCH_MAX_WORKERS, len(_INDEXES))
        ) as pool:
            futures = {
                pool.submit(_fetch_index, client, index["symbol"]): index
                for index in _INDEXES
            }
            for future, index in futures.items():
                quote = future.result()
                if quote:
                    items.append({**index, **quote})
        fetched_at = datetime.now(UTC)
        with _cache_lock:
            _cache["at"] = time.monotonic()
            _cache["items"] = list(items)
            _cache["fetched_at"] = fetched_at
    return {
        "source": "yahoo_finance",
        "as_of": time.time(),
        "indices": items,
        "provenance": provenance(
            "Yahoo Finance",
            SourceKind.UNOFFICIAL,
            source_url="https://finance.yahoo.com/",
            fetched_at=fetched_at,
            coverage=coverage_for_age(
                "yahoo_finance", fetched_at, partial=0 < len(items) < len(_INDEXES), empty=not items
            ),
            note="Fuente no oficial (agregador); no usar como precio autoritativo.",
        ),
    }


_common_sessions = market_change.common_sessions


# Suelo de liquidez de los rankings de Movers (justificación completa en
# docs/features/MOVERS_LIQUIDITY_FILTER.md):
# - Cierre >= 5 en la divisa del valor: el umbral clásico de "penny stock"
#   (la SEC fija $5). Por debajo, unos céntimos de ruido producen un +30 %
#   que no es una oportunidad operable, y las microcaps copaban Subidas.
# - Negociación de la sesión (cierre × volumen) >= 1 000 000 en la divisa
#   del valor: por debajo, una orden pequeña ya mueve el precio.
# Volumen ausente = negociación no medible: el valor queda fuera de los
# rankings (nunca entra con un dato supuesto) y se cuenta en
# `excluded_illiquid`. El universo no se filtra, y /api/market/changes
# (watchlist) tampoco: la cartera del usuario necesita su variación aunque
# el valor sea ilíquido.
MIN_MOVERS_PRICE = 5.0
MIN_MOVERS_TURNOVER = 1_000_000.0


def _is_liquid_for_movers(mover: dict) -> bool:
    if mover["price"] is None or mover["price"] < MIN_MOVERS_PRICE:
        return False
    volume = mover["volume"]
    return volume is not None and mover["price"] * volume >= MIN_MOVERS_TURNOVER


@router.get("/movers")
def market_movers(
    db: Session = Depends(get_db),
    limit: int = Query(default=10, ge=1, le=25),
) -> dict:
    """Gainers/losers/más activas desde market_prices (cierres datados).

    Sin filas devuelve universo vacío, nunca KeyError ni 500. El cambio sale de
    `market_change.compute_session_changes`, la misma función que usan Mercado
    y watchlist. Los rankings solo admiten valores que superan el suelo de
    liquidez documentado arriba; el universo y sus exclusiones se declaran.
    El cálculo se cachea `movers_cache.TTL_SECONDS` y se invalida cuando
    `upsert_prices` escribe cierres."""
    # Cálculo de todo el universo cacheado (TTL corto + invalidación al
    # escribir cierres: ver app/services/movers_cache.py).
    movers, stale_excluded, session_day = movers_cache.get_or_compute(
        lambda: market_change.compute_session_changes(db)
    )
    if not movers:
        return {
            "as_of": None,
            "universe": 0,
            "session_date": None,
            "excluded_not_comparable": 0,
            "excluded_illiquid": 0,
            "liquidity_floor": {"min_price": MIN_MOVERS_PRICE, "min_turnover": MIN_MOVERS_TURNOVER},
            "last_registered_at": None,
            "gainers": [],
            "losers": [],
            "most_active": [],
        }
    as_of = max((m["date"] for m in movers if m["date"]), default=None)
    # Hora del último dato: el registro más reciente entre las filas del
    # universo (updated_at, ISO tz-aware; el max lexicográfico es seguro con
    # un formato ISO homogéneo de la misma columna).
    last_registered_at = max(
        (m["registered_at"] for m in movers if m["registered_at"]), default=None
    )
    with_change = [m for m in movers if m["change_pct"] is not None]
    liquid = [m for m in with_change if _is_liquid_for_movers(m)]
    excluded_illiquid = len(with_change) - len(liquid)
    gainers = sorted(liquid, key=lambda m: m["change_pct"], reverse=True)[:limit]
    losers = sorted(liquid, key=lambda m: m["change_pct"])[:limit]
    # "Mas activas" ordena por volumen REAL: sin dato de volumen no hay ranking,
    # y el mismo suelo de liquidez que en subidas/bajadas.
    with_volume = [
        m for m in movers if m["volume"] is not None and m["current"] and _is_liquid_for_movers(m)
    ]
    most_active = sorted(with_volume, key=lambda m: m["volume"], reverse=True)[:limit]
    return {
        "as_of": as_of,
        "universe": len(movers),
        "session_date": session_day.isoformat() if session_day else None,
        "excluded_not_comparable": stale_excluded,
        "excluded_illiquid": excluded_illiquid,
        "liquidity_floor": {"min_price": MIN_MOVERS_PRICE, "min_turnover": MIN_MOVERS_TURNOVER},
        "last_registered_at": last_registered_at,
        "gainers": gainers,
        "losers": losers,
        "most_active": most_active,
    }


@router.get("/changes")
def market_changes(
    tickers: str = Query(min_length=1, max_length=2000),
    db: Session = Depends(get_db),
) -> dict:
    """Variación diaria de tickers concretos con la misma fórmula que Movers.

    Un ticker sin cierres comparables devuelve change_pct null (la UI muestra
    N/D), nunca un valor de otra fuente."""
    wanted = {t.strip().upper() for t in tickers.split(",") if t.strip()}
    # La watchlist lo pedía en cada carga y recalculaba siempre (prod
    # 2026-11-09: 8,2-9,0 s con 12 tickers con la BD lenta; el frontend
    # corta a 8 s y se queda sin el cierre datado de respaldo). Misma caché
    # (TTL + invalidación al escribir cierres) que Movers, por conjunto.
    movers, _, session_day = movers_cache.get_or_compute_keyed(
        ",".join(sorted(wanted)),
        lambda: market_change.compute_session_changes(db, tickers=wanted),
    )
    items = {
        m["ticker"].upper(): {
            "price": m["price"],
            "currency": m["currency"],
            "change": round(m["price"] - m["previous_close"], 4)
            if m["previous_close"] is not None
            else None,
            "change_pct": m["change_pct"],
            "previous_close": m["previous_close"],
            "date": m["date"],
            "previous_date": m["previous_date"],
            "source": m.get("source"),
            "registered_at": m.get("registered_at"),
        }
        for m in movers
        if m["ticker"].upper() in wanted
    }
    return {
        "session_date": session_day.isoformat() if session_day else None,
        "items": items,
    }


_themes_cache = market_themes.ThemesCache()


def _compute_themes_payload() -> dict:
    now = datetime.now(UTC)
    # Desde mediados de diciembre del año anterior: cubre el ultimo cierre de ese año
    # (base del YTD) y el cierre de hace un mes con una sola descarga por simbolo.
    from_ts = int(datetime(now.year - 1, 12, 10, tzinfo=UTC).timestamp())
    to_ts = int(now.timestamp())
    with httpx.Client(headers=dict(_HEADERS)) as client:
        candles = market_themes.fetch_all_with_retry(
            market_themes.all_symbols(),
            lambda symbol: _fetch_yahoo_candles(client, symbol, from_ts, to_ts, "1d"),
        )
    return market_themes.compute_themes(candles, generated_at=now)


@router.get("/themes")
def market_themes_ranking() -> dict:
    """Ranking de temas de mercado (cestas curadas, media simple, YTD y 1M)."""
    return market_themes.with_live_intraday(_themes_cache.get_background(_compute_themes_payload))


def start_themes_warmup() -> None:
    """Adelanta el mismo refresco no bloqueante que usa la primera visita."""
    _themes_cache.get_background(_compute_themes_payload)

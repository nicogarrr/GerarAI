"""Read-only, timestamped Yahoo quotes. No database or stale-on-error fallback."""

from __future__ import annotations

import asyncio
import json
import math
import time
from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from app.core.redis_client import redis_client_with_backoff, redis_down
from app.services.connectors.yahoo import YahooFinanceClient, yahoo_chart_symbol

SessionName = Literal["pre", "regular", "post", "cerrado", "overnight"]
# Yahoo free es uso personal, sin licencia de display en tiempo real:
# el precio se declara orientativo siempre, y con el retraso que la
# propia bolsa declara (exchangeDataDelayedBy) cuando el meta lo trae.
SOURCE = "Yahoo Finance (no oficial), retraso posible, orientativo"
# Frescura de la cotización extendida: 12 s compartidos (memoria+Redis,
# singleflight por simbolo), sin servir copias mas viejas. La ficha
# sondea cada 20 s en sesion: cada sondeo ve dato nuevo sin que N
# usuarios multipliquen las llamadas a Yahoo (1 por simbolo y ventana).
CACHE_TTL_SECONDS = 12
# La copia se comparte por Redis con el MISMO TTL (precedente A23 de
# analyst_targets): la caché en memoria es por proceso y hay dos workers
# uvicorn, así que la cotización calentada por uno no existía para el otro
# y cada despliegue dejaba todas las filas en frío (medido en prod
# 2026-12-16: /api/market/extended-quotes mediana 2,59 s, p95 7,18 s en
# 24 h de Caddy; en frío un lote de 12 tarda 1,34 s en paralelo). Compartir
# no alarga la frescura: fetched_at viaja con la copia y pasada la ventana se
# vuelve a Yahoo, igual que antes. Fail-open: sin Redis, solo memoria.
_redis_state: dict[str, Any] = {"client": None, "down_until": 0.0}


def _redis():
    return redis_client_with_backoff(
        _redis_state, connect_timeout=0.25, socket_timeout=0.25,
    )

# Subunidades que Yahoo distingue solo por mayusculas/minusculas (mismo
# mapa que analyst_targets_service). Sin normalizar, "GBp" no pasa la
# validacion de divisa del frontend (/^[A-Z]{3}$/) y la cabecera de la
# ficha entera salia N/D pese a tener precio (CGEO.L, 19 oct 2026).
_SUBUNIT_CURRENCY = {"GBp": "GBX", "ZAc": "ZAC", "ILa": "ILA"}


def _display_currency(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    return _SUBUNIT_CURRENCY.get(raw) or raw


class ExtendedQuote(BaseModel):
    ticker: str
    listing_symbol: str | None = None
    status: Literal["available", "retrasado", "unavailable"] = "unavailable"
    session: SessionName = "cerrado"
    price_session: SessionName | None = None
    price: float | None = None
    timestamp: int | None = None
    currency: str | None = None
    source: str = SOURCE
    fetched_at: int
    trading_date: str | None = None
    previous_close: float | None = None
    previous_close_timestamp: int | None = None
    previous_close_date: str | None = None
    change: float | None = None
    change_percent: float | None = None
    regular_close: float | None = None
    regular_close_timestamp: int | None = None
    regular_close_date: str | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    metrics_timestamp: int | None = None
    metrics_session: str | None = None
    # "Ultimo cierre vs anterior" con cierres oficiales de nuestra BD (misma
    # regla que /api/market/changes). Solo con mercado cerrado y dos sesiones
    # comunes consecutivas; nunca se mezcla con el previous_close de Yahoo.
    close_change: float | None = None
    close_change_percent: float | None = None
    close_change_date: str | None = None
    close_change_previous_date: str | None = None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value > 0 else None


def _epoch(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number.is_integer() else None


def parse_extended_chart(
    ticker: str, node: dict[str, Any], now: int, daily_node: dict[str, Any] | None = None
) -> ExtendedQuote:
    meta = node.get("meta") or {}
    periods = meta.get("currentTradingPeriod") or {}
    bounds: dict[str, tuple[int, int]] = {}
    for name in ("pre", "regular", "post"):
        period = periods.get(name) or {}
        start, end = _epoch(period.get("start")), _epoch(period.get("end"))
        if start is not None and end is not None and end > start:
            bounds[name] = (start, end)
    # Without the exchange's real session bounds, do not guess market hours.
    if "regular" not in bounds:
        return ExtendedQuote(ticker=ticker, fetched_at=now)

    historical: dict[str, list[tuple[int, int]]] = {}
    # On weekends Yahoo may give currentTradingPeriod for the next session,
    # while tradingPeriods dates the returned Friday candles.
    trading_periods = node.get("meta", {}).get("tradingPeriods") or {}
    # Yahoo devuelve una LISTA de periodos (solo horario normal) cuando el
    # mercado no tiene pre/post (SAN.MC, medido 2026-12-07): son periodos
    # regulares. Antes `.get` sobre la lista lanzaba AttributeError y la
    # cotizacion extendida del valor salia como no disponible.
    if isinstance(trading_periods, list):
        trading_periods = {"regular": trading_periods}
    elif not isinstance(trading_periods, dict):
        trading_periods = {}
    for name in ("pre", "regular", "post"):
        groups = trading_periods.get(name) or []
        historical[name] = []
        for group in groups if isinstance(groups, list) else []:
            for period in group if isinstance(group, list) else []:
                if not isinstance(period, dict):
                    continue
                start, end = _epoch(period.get("start")), _epoch(period.get("end"))
                if start is not None and end is not None and end > start:
                    historical[name].append((start, end))

    def session_at(ts: int) -> SessionName:
        for name in ("pre", "regular", "post"):
            intervals = ([bounds[name]] if name in bounds else []) + historical[name]
            if any(start <= ts < end for start, end in intervals):
                return name
        return "cerrado"

    def overnight_at(ts: int) -> bool:
        """Barra REAL dentro de la ventana nocturna 23/5 de EE. UU., fuera de pre/regular/post.

        Heuristica de union SIN evidencia de sede: desde el dom 6-dic-2026 la sesion
        nocturna de Nasdaq es 21:00-03:55 ET (Equity Trader Alert #2026-72) y la de
        NYSE Arca 21:00-04:00 ET. El dato no identifica la sede donde se ejecuto cada
        barra, asi que se usa la union 21:00-04:00 ET de domingo a viernes, con la pausa
        de mantenimiento 20:00-21:00 ET entre semana excluida (sin negociacion). La
        ventana NO coincide exactamente con ninguna de las dos sedes: una barra entre
        03:55 y 04:00 ET solo es negociacion real si se ejecuto en Arca, algo que este
        feed no puede saber. Tampoco se consulta calendario de mercado (festivos,
        cierres anticipados) ni se garantiza cobertura de la sesion: la etiqueta solo
        sale si existe la barra, y Yahoo no anuncia la sesion (sin clave overnight en
        currentTradingPeriod ni marketState, medido 2026-12-07). Solo listados en
        horario de Nueva York. Sin barra, nunca se etiqueta overnight.
        """
        if meta.get("exchangeTimezoneName") != "America/New_York" or session_at(ts) != "cerrado":
            return False
        local = datetime.fromtimestamp(ts, ZoneInfo("America/New_York"))
        weekday = local.weekday()  # lunes=0 ... domingo=6
        if weekday == 6:  # domingo: la semana 23/5 abre a las 21:00 ET
            return local.hour >= 21
        if weekday <= 3:  # lunes-jueves: 21:00-24:00 y continuacion 00:00-04:00
            return local.hour >= 21 or local.hour < 4
        if weekday == 4:  # viernes: solo la cola de la noche del jueves (00:00-04:00)
            return local.hour < 4
        return False  # sabado: no hay sesion 23/5

    session = session_at(now)
    symbol = meta.get('symbol')
    listing_symbol = ticker.strip().upper() if isinstance(symbol, str) and symbol.strip().upper() == yahoo_chart_symbol(ticker) else None
    result = ExtendedQuote(
        listing_symbol=listing_symbol,
        ticker=ticker, fetched_at=now, session=session, currency=_display_currency(meta.get("currency"))
    )
    quotes = (node.get("indicators") or {}).get("quote") or []
    candles = quotes[0] if quotes else {}
    timestamps = node.get("timestamp") or []
    closes = candles.get("close") or []
    points: list[tuple[int, float, int]] = []
    for i, raw in enumerate(timestamps):
        ts = _epoch(raw)
        price = _number(closes[i]) if i < len(closes) else None
        if ts is not None and ts <= now and price is not None:
            points.append((ts, price, i))
    points.sort()
    regular = [p for p in points if session_at(p[0]) == "regular"]
    regular_indices = [
        (ts, i)
        for i, raw in enumerate(timestamps)
        if (ts := _epoch(raw)) is not None and ts <= now and session_at(ts) == "regular"
    ]
    regular_intervals = [bounds["regular"]] + historical["regular"]

    def is_regular_close(ts: int) -> bool:
        # The last 1m candle or the timestamped closing print, never an
        # arbitrary intraday meta price presented as a session close.
        return any(now >= end and end - 60 <= ts <= end + 60 for _, end in regular_intervals)

    close_candidates = [(ts, price) for ts, price, _ in regular if is_regular_close(ts)]
    regular_time = _epoch(meta.get("regularMarketTime"))
    regular_price = _number(meta.get("regularMarketPrice"))
    if regular_time and regular_time <= now and regular_price is not None and is_regular_close(regular_time):
        close_candidates.append((regular_time, regular_price))
    if close_candidates:
        result.regular_close_timestamp, result.regular_close = max(close_candidates)
    if session != "cerrado":
        selected = points[-1] if points else None
    else:
        closed_points = [
            p
            for p in points
            if session_at(p[0]) == "post"
            or overnight_at(p[0])
            or (session_at(p[0]) == "regular" and is_regular_close(p[0]))
        ]
        selected = closed_points[-1] if closed_points else None
        if result.regular_close_timestamp and (
            selected is None or result.regular_close_timestamp > selected[0]
        ):
            if result.regular_close is not None:
                selected = (result.regular_close_timestamp, result.regular_close, -1)
    if selected is None:
        if session == "regular":
            result.regular_close = None
            result.regular_close_timestamp = None
        return result
    result.timestamp, result.price = selected[0], selected[1]
    result.price_session = "overnight" if overnight_at(selected[0]) else session_at(selected[0])
    if selected[2] == -1 and selected[0] == result.regular_close_timestamp:
        result.price_session = "regular"
    if session == "regular" and result.price_session not in ("post", "overnight"):
        result.regular_close = None
        result.regular_close_timestamp = None
    timezone = meta.get("exchangeTimezoneName")
    if not timezone:
        return ExtendedQuote(ticker=ticker, fetched_at=now, session=session)
    tz = ZoneInfo(timezone)
    selected_local = datetime.fromtimestamp(selected[0], tz)
    result.trading_date = selected_local.date().isoformat()
    raw_delay = meta.get("exchangeDataDelayedBy")
    exchange_delay_seconds = (
        int(raw_delay)
        if isinstance(raw_delay, (int, float))
        and not isinstance(raw_delay, bool)
        and math.isfinite(raw_delay)
        and raw_delay > 0
        else 0
    )
    # "retrasado" = el feed va por detras: el exchange lo declara (con mercado abierto) o,
    # en la sesion REGULAR, el ultimo dato tiene mas de 20 min. Fuera de la regular (pre/post)
    # una edad grande suele ser "nadie ha operado" (medido en prod, 12 tickers: 3,0 % de los
    # minutos de pre y 5,1 % de post saldrian retrasados por edad con el feed al dia; TECH 46 %
    # del pre) y Yahoo no distingue ambos casos: no se marca por edad, la hora real del dato
    # va siempre en `timestamp` y la etiqueta lo fecha.
    if exchange_delay_seconds > 0:
        delay_minutes = exchange_delay_seconds / 60
        delay_label = (
            f"{delay_minutes:.0f}" if delay_minutes == int(delay_minutes)
            else f"{delay_minutes:.1f}"
        )
        result.source = (
            f"Yahoo Finance (no oficial), retraso declarado "
            f"{delay_label} min, orientativo"
        )
    result.status = (
        "retrasado"
        if session != "cerrado"
        and (exchange_delay_seconds > 0 or (session == "regular" and now - selected[0] > 1200))
        else "available"
    )
    result.previous_close = _number(meta.get("previousClose"))
    # Yahoo normally omits the previous close's date. Do not invent it from
    # yesterday (holidays) or assign the current candle's date to it.
    prev_ts = _epoch(meta.get("previousCloseTime"))
    if prev_ts and prev_ts < bounds["regular"][0]:
        result.previous_close_timestamp = prev_ts
    # La variación de la sesión REGULAR (y del premercado, que el bloque
    # final recalcula contra el cierre verificado) es contra el cierre
    # anterior. Un precio de POSTMERCADO o nocturno NUNCA se resta contra
    # el cierre anterior: eso pinta la variación de la sesión como si fuera
    # la del post-cierre (auditoría 6, hallazgo 4: NVDA 125,15 US$ con
    # «+2,96 US$ · +2,28 %» cuando el post-cierre real era −5,8 % frente
    # al cierre regular 132,82 US$). Para esos precios la variación se
    # calcula al final, contra el cierre regular verificado; sin él queda
    # N/D, nunca la de la sesión.
    if (
        result.price_session in ("regular", "pre")
        and session == result.price_session
        and selected_local.date() == datetime.fromtimestamp(bounds["regular"][0], tz).date()
        and result.previous_close is not None
    ):
        result.change = result.price - result.previous_close
        result.change_percent = result.change / result.previous_close * 100
    if regular_indices:
        regular_indices.sort()
        last_ts = regular_indices[-1][0]
        covered_period = next(
            ((start, end) for start, end in regular_intervals if start <= last_ts < end), None
        )
        # A complete list of the bars that happen to exist is not complete
        # session coverage. Reject missing opening minutes, internal gaps,
        # and missing tail minutes rather than claim daily extrema.
        covered = False
        if covered_period:
            start, end = covered_period
            expected_last = min(end - 60, max(start, (now // 60) * 60 - 60))
            covered = (
                regular_indices[0][0] == start
                and last_ts >= expected_last
                and all(b[0] - a[0] == 60 for a, b in zip(regular_indices, regular_indices[1:], strict=False))
            )

        def values(key: str) -> list[float]:
            series = candles.get(key) or []
            return [
                v for _, i in regular_indices if i < len(series) and (v := _number(series[i])) is not None
            ]

        highs, lows = values("high"), values("low")
        # Incomplete OHLC series cannot establish a daily max/min/open.
        first_i = regular_indices[0][1]
        open_series = candles.get("open") or []
        result.open = (
            _number(open_series[first_i])
            if first_i < len(open_series)
            and any(
                regular_indices[0][0] == start for start, _ in [bounds["regular"]] + historical["regular"]
            )
            else None
        )
        result.high = max(highs) if covered and len(highs) == len(regular_indices) else None
        result.low = min(lows) if covered and len(lows) == len(regular_indices) else None
        result.metrics_timestamp = regular_indices[-1][0]
        result.metrics_session = datetime.fromtimestamp(regular_indices[-1][0], tz).date().isoformat()
    # Yahoo's timestamped regular-market aggregates cover traded prices even
    # when minute bars omit zero-trade minutes or append a sub-minute print.
    # Never infer day extrema from incomplete candles. Require the metadata's
    # own regularMarketTime on this exchange session's date and coherent range.
    bounds_session_date = datetime.fromtimestamp(bounds["regular"][0], tz).date()
    session_date = bounds_session_date
    # Weekend/holiday: currentTradingPeriod already names the NEXT session,
    # but the candles and the metadata describe the LAST completed one
    # (Yahoo serves Friday's bars with Monday's bounds). Without reframing,
    # the previous close and the daily extrema stay N/D all weekend - the
    # date checks ran against the wrong session. BME (SAN.MC, TRE.MC) hits
    # this hard: its no-trade minutes come back null, so the candle audit
    # can never publish extrema and the dated metadata is the only source.
    future_bounds = bounds["regular"][0] > now
    if future_bounds and regular_indices:
        session_date = datetime.fromtimestamp(regular_indices[-1][0], tz).date()
    if result.regular_close_timestamp:
        result.regular_close_date = (
            datetime.fromtimestamp(result.regular_close_timestamp, tz).date().isoformat()
        )
    meta_date = datetime.fromtimestamp(regular_time, tz).date() if regular_time else None
    meta_live_session = regular_time is not None and bounds["regular"][0] <= regular_time <= now
    meta_last_completed = regular_time is not None and future_bounds and regular_time <= now
    if regular_time and meta_date == session_date and (meta_live_session or meta_last_completed):
        high = _number(meta.get("regularMarketDayHigh"))
        low = _number(meta.get("regularMarketDayLow"))
        if (
            high is not None
            and low is not None
            and regular_price is not None
            and low <= regular_price <= high
        ):
            result.high, result.low = high, low
            result.metrics_timestamp = regular_time
            result.metrics_session = session_date.isoformat()

    # A daily bar dates a session, not its exact closing second. Expose a
    # date-only field, and only when its raw close matches previousClose.
    # Never date it by calendar subtraction, current price or adjusted close.
    if result.previous_close_timestamp:
        result.previous_close_date = (
            datetime.fromtimestamp(result.previous_close_timestamp, tz).date().isoformat()
        )
    if daily_node:
        daily_meta = daily_node.get("meta") or {}
        if (
            daily_meta.get("symbol") == meta.get("symbol") == yahoo_chart_symbol(ticker)
            and daily_meta.get("currency") == meta.get("currency")
            and daily_meta.get("exchangeTimezoneName") == timezone
            and daily_meta.get("dataGranularity") == "1d"
        ):
            daily_quotes = (daily_node.get("indicators") or {}).get("quote") or []
            daily_closes = (daily_quotes[0].get("close") or []) if daily_quotes else []
            dated = []
            for i, raw in enumerate(daily_node.get("timestamp") or []):
                ts = _epoch(raw)
                close = _number(daily_closes[i]) if i < len(daily_closes) else None
                if ts and ts <= now:
                    dated.append((ts, datetime.fromtimestamp(ts, tz).date(), close))
            # "Cierre anterior": la vela diaria mas reciente ANTERIOR a la
            # sesion mostrada cuyo cierre crudo coincide con previousClose.
            prior = [row for row in dated if row[1] < session_date]
            if prior:
                _, day, close = max(prior, key=lambda row: row[0])
                if (
                    not result.previous_close_timestamp
                    and close is not None
                    and result.previous_close is not None
                    and math.isclose(close, result.previous_close, rel_tol=1e-6, abs_tol=1e-5)
                ):
                    result.previous_close_date = day.isoformat()
            # "Cierre regular": la ultima sesion completada (anterior a la
            # proxima sesion de los bounds, que en finde ya es la futura).
            # Durante sesion abierta esto es ayer, nunca el valor intradia
            # de hoy reetiquetado como cierre.
            completed = [row for row in dated if row[1] < bounds_session_date]
            if completed and result.regular_close is None:
                _, day, close = max(completed, key=lambda row: row[0])
                if close is not None:
                    result.regular_close, result.regular_close_date = close, day.isoformat()
            today = [row for row in dated if row[1] == session_date]
            daily_time = _epoch(daily_meta.get("regularMarketTime"))
            daily_price = _number(daily_meta.get("regularMarketPrice"))
            # Closed daily bar can include the real closing auction beyond the
            # last regular minute. Require dated post-end regular metadata and
            # matching daily raw close. Never promote an old intraday meta price.
            # El fin de sesion se mide contra la ULTIMA sesion completada
            # (bounds o historico), no contra los bounds: en fin de semana o
            # antes de la apertura los bounds ya son la PROXIMA sesion, asi
            # que `now >= bounds end` no se cumpliria nunca y quedaba como
            # falso cierre el ultimo tick intradia (ASML 17:29, pre-subasta:
            # 1.473,40 frente al cierre oficial de subasta 1.477,20).
            completed_ends = [end for _, end in regular_intervals if end <= now]
            session_end = max(completed_ends) if completed_ends else None
            if (
                today
                and session != "regular"
                and session_end is not None
                and daily_time is not None
                and session_end <= daily_time <= now
                and datetime.fromtimestamp(daily_time, tz).date() == session_date
            ):
                _, day, close = max(today, key=lambda row: row[0])
                if (
                    close is not None
                    and daily_price is not None
                    and math.isclose(close, daily_price, rel_tol=1e-6, abs_tol=1e-5)
                ):
                    result.regular_close, result.regular_close_date = close, day.isoformat()
                    result.regular_close_timestamp = None  # Date is known, exact close time is not.
                    if (
                        result.session == "cerrado"
                        and result.price_session == "regular"
                        and result.timestamp is not None
                        and result.timestamp <= daily_time
                    ):
                        result.price, result.timestamp = daily_price, daily_time
                        result.trading_date = day.isoformat()
    # En premercado, la referencia de la variacion y del «Cierre anterior»
    # es el ultimo cierre completado. Cuando esta funcion ya lo verifico
    # (print de cierre o vela diaria fechada), manda sobre meta.previousClose:
    # Yahoo lo mantiene obsoleto tras el fin de semana (el jueves, un lunes
    # en premercado) y la cabecera restaba contra un cierre distinto del
    # «Cierre regular» fechado que pinta al lado (ASTS 19-oct: -$3.26 con
    # cierre 40,66 visible; el cambio real contra ese cierre era +$0.54).
    # En sesion regular y post previousClose ya viene fresco de la propia
    # sesion y no se toca. Si previousClose coincide con el cierre
    # verificado, solo se recalcula la variacion contra la referencia fechada.
    if (
        result.price_session == "pre"
        and selected_local.date() == session_date
        and result.price is not None
        and result.regular_close is not None
        and result.regular_close > 0
    ):
        if result.previous_close is None or not math.isclose(
            result.previous_close, result.regular_close, rel_tol=1e-6, abs_tol=1e-5
        ):
            result.previous_close = result.regular_close
            result.previous_close_timestamp = result.regular_close_timestamp
            result.previous_close_date = result.regular_close_date
        result.change = result.price - result.regular_close
        result.change_percent = result.change / result.regular_close * 100
    # Date the reference from the actual extended candle, not from current
    # session bounds (which may already describe another trading day). The
    # 00:00-04:00 ET tail belongs to the night that started the prior evening.
    # If there was no regular close that day (e.g. Sunday), report no delta.
    if result.price_session in ("post", "overnight"):
        close_day = selected_local.date()
        if result.price_session == "overnight" and selected_local.hour < 4:
            close_day -= timedelta(days=1)
        if (
            result.price is not None
            and result.regular_close is not None
            and result.regular_close_date == close_day.isoformat()
            and (result.regular_close_timestamp is None or result.regular_close_timestamp <= selected[0])
        ):
            result.change = result.price - result.regular_close
            result.change_percent = result.change / result.regular_close * 100
    return result


class ExtendedQuoteService:
    def __init__(self) -> None:
        self.client = YahooFinanceClient()
        self.cache: dict[str, tuple[float, dict[str, Any], int, dict[str, Any] | None]] = {}
        # Singleflight por ticker: la caché corta no evita la estampida en
        # el miss — cabecera de ficha (sondeo), lote de Cartera/Watchlist y
        # cotización de alertas pedían el mismo símbolo a la vez y CADA
        # petición lanzaba sus dos llamadas a Yahoo (intradía + diario),
        # compitiendo entre sí justo cuando el motor ya va lento. Mismo
        # patrón que analyst_history/targets: un vuelo por (loop, ticker),
        # los demás esperan ese resultado; el fallo se comparte pero no se
        # cachea, así la siguiente petición puede reintentar.
        self._inflight: dict[
            tuple[asyncio.AbstractEventLoop, str],
            asyncio.Task[tuple[dict[str, Any], dict[str, Any] | None, int]],
        ] = {}

    def _shared_read(self, ticker: str) -> tuple[dict[str, Any], dict[str, Any] | None, int] | None:
        """Copia de otro worker si sigue dentro de la ventana; si no, None."""
        client = _redis()
        if client is None:
            return None
        try:
            raw = client.get(f"extended_quote:{ticker}")
        except Exception:  # noqa: BLE001 - caché compartida fail-open
            redis_down(_redis_state)
            return None
        if not raw:
            return None
        try:
            payload = json.loads(raw)
            fetched_at = int(payload["fetched_at"])
            node = payload["node"]
            daily = payload.get("daily")
            if not isinstance(node, dict) or time.time() - fetched_at >= CACHE_TTL_SECONDS:
                return None
        except (KeyError, TypeError, ValueError):
            return None
        return node, daily if isinstance(daily, dict) else None, fetched_at

    def _shared_store(self, ticker: str, node: dict[str, Any],
                      daily: dict[str, Any] | None, fetched_at: int) -> None:
        client = _redis()
        if client is None:
            return
        try:
            client.setex(
                f"extended_quote:{ticker}",
                CACHE_TTL_SECONDS,
                json.dumps({"fetched_at": fetched_at, "node": node, "daily": daily}),
            )
        except Exception:  # noqa: BLE001 - caché compartida fail-open
            redis_down(_redis_state)

    async def _load(self, ticker: str) -> tuple[dict[str, Any], dict[str, Any] | None, int]:
        """Única descarga a Yahoo por ticker en vuelo; cachea al llegar."""
        intraday, daily_result = await asyncio.gather(
            self.client.extended_chart(ticker),
            asyncio.wait_for(self.client.recent_daily_chart(ticker), timeout=3),
            return_exceptions=True,
        )
        if isinstance(intraday, BaseException):
            raise intraday
        node = intraday
        daily = daily_result if isinstance(daily_result, dict) else None
        fetched_at = int(time.time())
        self.cache = {k: v for k, v in self.cache.items() if time.monotonic() - v[0] < CACHE_TTL_SECONDS}
        self.cache[ticker] = (time.monotonic(), node, fetched_at, daily)
        self._shared_store(ticker, node, daily, fetched_at)
        return node, daily, fetched_at

    async def get(self, ticker: str) -> ExtendedQuote:
        ticker = ticker.strip().upper()
        now = int(time.time())
        try:
            cached = self.cache.get(ticker)
            if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
                node, daily = cached[1], cached[3]
            else:
                flight_key = (asyncio.get_running_loop(), ticker)
                task = self._inflight.get(flight_key)
                if task is None and (shared := self._shared_read(ticker)) is not None:
                    node, daily, fetched_at = shared
                    # La edad real manda: la copia local caduca cuando caduca
                    # la compartida, no una ventana después de adoptarla.
                    age = max(0.0, time.time() - fetched_at)
                    self.cache[ticker] = (time.monotonic() - age, node, fetched_at, daily)
                else:
                    if task is None:
                        async def fetch():
                            try:
                                return await self._load(ticker)
                            finally:
                                self._inflight.pop(flight_key, None)

                        task = asyncio.create_task(fetch())
                        self._inflight[flight_key] = task
                        # Si todos los esperantes se desconectan y el vuelo
                        # falla, nadie recoge la excepción: sin esto asyncio
                        # loguea «exception was never retrieved» por un
                        # fallo ya declarado como unavailable a quien esperaba.
                        task.add_done_callback(
                            lambda done: None if done.cancelled() else done.exception()
                        )
                    # Shield: que un esperante agote su plazo o se desconecte
                    # no cancela la descarga compartida que llenará la caché
                    # para el resto (y para el siguiente sondeo).
                    node, daily, _fetched_at = await asyncio.shield(task)
            # Reclassify each read: cached candles can cross sessions/stale limit.
            return parse_extended_chart(ticker, node, int(time.time()), daily).model_copy(
                update={"fetched_at": self.cache[ticker][2]}
            )
        except Exception:
            self.cache.pop(ticker, None)
            return ExtendedQuote(ticker=ticker, fetched_at=now)


extended_quote_service = ExtendedQuoteService()

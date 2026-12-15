"""Datos clave de la ficha, estilo Stock Analysis: rango de 52 semanas,
proximos resultados, fecha ex-dividendo y beta.

Solo fuentes gratuitas que GerarAI ya usa, sin claves nuevas:

* Rango 52 semanas: los cierres diarios guardados en la BD (``MarketPrice``).
  Si el historial propio no cubre el ano (menos de ``MIN_SESSIONS_52W``
  sesiones), se usa el rango que publica Yahoo para ese listado, marcado como
  tal y solo si la divisa coincide.
* Proximos resultados: la tabla ``earnings_dates`` (Yahoo calendarEvents /
  NASDAQ, mantenida por el refresco de resultados); si no hay fila, la fecha
  de Yahoo con su marca de estimada.
* Ex-dividendo y beta: Yahoo Finance (no oficial) via yfinance, igual que los
  precios objetivo de analistas.

Regla de veracidad: un dato que ninguna fuente da queda en ``None`` y la UI no
pinta la fila; nunca se rellena ni se estima.
"""

from __future__ import annotations

import asyncio
import math
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.valuation.currency import is_currency_code, normalize_currency

DB_CLOSES_SOURCE = "Cierres diarios guardados en GerarAI"
YAHOO_SOURCE = "Yahoo Finance (no oficial)"
YAHOO_RANGE_SOURCE = "Yahoo Finance (no oficial), rango intradía"
YAHOO_BETA_SOURCE = "Yahoo Finance (no oficial), beta a 5 años con datos mensuales"
MIN_SESSIONS_52W = 200
CACHE_TTL_SECONDS = 6 * 3600
FETCH_TIMEOUT_SECONDS = 12.0


class Range52w(BaseModel):
    low: float
    high: float
    low_date: str | None = None
    high_date: str | None = None
    sessions: int | None = None
    source: str


class KeyDate(BaseModel):
    date: str
    upcoming: bool
    confirmed: bool | None = None
    source: str


class Beta(BaseModel):
    value: float
    source: str


class KeyStats(BaseModel):
    symbol: str
    fetched_at: int
    currency: str | None = None
    range_52w: Range52w | None = None
    next_earnings: KeyDate | None = None
    ex_dividend: KeyDate | None = None
    beta: Beta | None = None
    market_cap: float | None = None
    # Procedencia de la capitalización canónica única (A18): la misma
    # lectura backend que las listas (hecho market_cap de la base); Yahoo
    # solo de respaldo declarado cuando la base no tiene hecho.
    market_cap_source: str | None = None
    market_cap_as_of: str | None = None
    # Base de acciones de esa capitalización: 'reported_shares_outstanding'
    # (derivada precio x acciones en circulación), 'derived_net_income_over_eps
    # FY…' (media diluida derivada, ESEF), 'vendor_reported' (proveedor, base
    # no declarada en el hecho) o 'yahoo_reported' (respaldo Yahoo).
    market_cap_basis: str | None = None
    provider_pe_ratio: float | None = None
    # Ratios del PROVEEDOR (Yahoo, no oficial), prefijo provider_ (A18):
    # sin él un consumidor de la API (Cerebro) los leía como canónicos —
    # el PER forward como TTM (A16-6/A17), el yield/payout de Yahoo como
    # los derivados DPS/precio y DPS/BPA TTM que pinta la ficha.
    # provider_pe_kind: 'trailing' | 'forward'.
    provider_pe_kind: str | None = None
    provider_eps_ttm: float | None = None
    provider_dividend_yield: float | None = None
    dividend_rate: float | None = None
    provider_payout_ratio: float | None = None
    volume: float | None = None
    avg_volume: float | None = None
    shares_outstanding: float | None = None
    # Procedencia del recuento en circulación: 'cover' | 'class_sum' (portada
    # oficial del último informe, todas las clases: la misma regla que la
    # valoración y el Informe) o 'yahoo' (respaldo no oficial, puede ser una
    # sola clase). Sin esto, ASTS enseñaba las acciones de Yahoo (una clase)
    # junto a una capitalización sobre todas las clases: +25,3 % sin explicar.
    shares_outstanding_basis: str | None = None
    shares_outstanding_as_of: str | None = None
    # Media diluida del último ejercicio reportado (opciones/convertibles
    # incluidos): otra cifra, otra fecha; se rotula aparte, nunca se mezcla
    # con el recuento en circulación de hoy.
    shares_diluted: float | None = None
    shares_diluted_as_of: str | None = None
    # Base ADR del listado (A19): ordinarias por ADR cuando el precio
    # cotiza por ADR y los hechos (BPA) son por ordinaria. La ficha lo
    # necesita para que su PER/payout canónicos dividan por el ratio como
    # ya hacen screener, Cerebro y la watchlist; sin él salían N veces
    # inflados (BABA x8). adr_ratio_unknown: marcado ADR sin ratio válido,
    # el PER/payout son N/D, nunca el múltiplo inflado.
    adr_ratio: float | None = None
    adr_ratio_unknown: bool = False
    note: str | None = None


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _positive(value: Any) -> float | None:
    number = _finite(value)
    return number if number is not None and number > 0 else None


def _epoch_date(value: Any) -> date | None:
    number = _finite(value)
    if number is None or number <= 0:
        return None
    try:
        return datetime.fromtimestamp(number, tz=UTC).date()
    except (ValueError, OverflowError, OSError):
        return None


def range_from_closes(
    rows: list[tuple[date, float]], today: date, split_dates: list[date] | tuple[date, ...] = (),
) -> Range52w | None:
    """Minimo y maximo de cierre de las ultimas 52 semanas (cierres propios).

    ``close`` es el cierre cotizado: antes de un split esta en la base vieja
    (un contrasplit 1:10 dejaba el minimo diez veces por debajo). Con un split
    efectivo dentro de la ventana solo cuentan los cierres desde el ultimo
    split; con pocas sesiones la ficha cae al rango de Yahoo (ya ajustado).
    """
    cutoff = today - timedelta(days=365)
    in_window = [day for day in split_dates if cutoff < day <= today]
    if in_window:
        cutoff = max(in_window) - timedelta(days=1)
    valid = [(day, float(close)) for day, close in rows if cutoff < day <= today and _positive(close) is not None]
    if not valid:
        return None
    low = min(valid, key=lambda row: row[1])
    high = max(valid, key=lambda row: row[1])
    return Range52w(
        low=low[1],
        high=high[1],
        low_date=low[0].isoformat(),
        high_date=high[0].isoformat(),
        sessions=len(valid),
        source=DB_CLOSES_SOURCE,
    )


def normalize_yahoo_info(info: dict[str, Any], today: date) -> dict[str, Any]:
    """Se queda solo con valores reales del ``info`` de Yahoo."""
    beta = _finite(info.get("beta"))
    earnings = _epoch_date(info.get("earningsTimestamp") or info.get("earningsTimestampStart"))
    estimate = info.get("isEarningsDateEstimate")
    low, high = _positive(info.get("fiftyTwoWeekLow")), _positive(info.get("fiftyTwoWeekHigh"))
    # Yahoo cotiza Londres en peniques («GBp»): el rango va a la divisa
    # principal (GBP); ``.upper()`` a secas lo dejaba en peniques con «GBP».
    currency, divisor = normalize_currency(str(info["currency"]) if info.get("currency") else None)
    if divisor != 1:
        low = low / divisor if low is not None else None
        high = high / divisor if high is not None else None
    ex_dividend = _epoch_date(info.get("exDividendDate"))
    # ``trailingAnnualDividendYield`` es un ratio (0,0044 = 0,44 %); la clave
    # antigua ``dividendYield`` puede venir en porcentaje según la versión de
    # Yahoo. Se normaliza a ratio para que la UI use siempre formatPercent.
    raw_yield = _finite(info.get("trailingAnnualDividendYield"))
    if raw_yield is None:
        # ``dividendYield`` de Yahoo viene en porcentaje (0,44 = 0,44 %),
        # no como ratio; ``trailingAnnualDividendYield`` sí es ratio.
        percent_yield = _finite(info.get("dividendYield"))
        if percent_yield is not None:
            raw_yield = percent_yield / 100
    provider_pe_ratio = _finite(info.get("trailingPE"))
    provider_pe_kind = "trailing" if provider_pe_ratio is not None else None
    if provider_pe_ratio is None:
        provider_pe_ratio = _finite(info.get("forwardPE"))
        provider_pe_kind = "forward" if provider_pe_ratio is not None else None
    if provider_pe_ratio is None or provider_pe_ratio <= 0:
        provider_pe_ratio, provider_pe_kind = None, None
    return {
        "beta": round(beta, 2) if beta is not None else None,
        "ex_dividend": ex_dividend.isoformat() if ex_dividend else None,
        "earnings": earnings.isoformat() if earnings and earnings >= today else None,
        "earnings_confirmed": (not estimate) if isinstance(estimate, bool) else None,
        "low_52w": low if low is not None and high is not None and low <= high else None,
        "high_52w": high if low is not None and high is not None and low <= high else None,
        "currency": currency,
        "market_cap": _positive(info.get("marketCap")),
        "provider_pe_ratio": provider_pe_ratio,
        "provider_pe_kind": provider_pe_kind,
        "provider_eps_ttm": _finite(info.get("trailingEps")),
        "provider_dividend_yield": raw_yield if raw_yield is not None and raw_yield >= 0 else None,
        # Yahoo supplies no separate DPS currency. Accept only an explicit
        # major-unit metadata currency; on minor-unit listings the quote
        # currency does not prove which unit the dividendRate field uses.
        "dividend_rate": _positive(info.get("dividendRate")) if is_currency_code(currency) and divisor == 1 else None,
        "provider_payout_ratio": _finite(info.get("payoutRatio")),
        "volume": _positive(info.get("volume")),
        "avg_volume": _positive(info.get("averageVolume")),
        "shares_outstanding": _positive(info.get("sharesOutstanding")),
    }


def _fetch_yahoo_info(symbol: str) -> dict[str, Any]:
    import yfinance as yf

    return dict(yf.Ticker(symbol).get_info() or {})


def _own_data(db: Session, ticker: str, today: date) -> dict[str, Any]:
    from app.models import MarketPrice
    from app.models.entities import EarningsDate
    from app.services.company_resolver import resolve_company
    from app.services.price_units import listing_price
    from app.services.propicks_price_service import yahoo_symbol
    from app.valuation.currency import listing_currency

    company = resolve_company(db, ticker)
    out: dict[str, Any] = {"found": company is not None, "yahoo": ticker.strip().upper(), "currency": None}
    if company is not None:
        from app.valuation.engines.base import adr_ratio, is_adr_without_ratio

        out["adr_ratio"] = adr_ratio(company)
        out["adr_ratio_unknown"] = is_adr_without_ratio(company)
        out["yahoo"] = yahoo_symbol(company)
        # Cierres en la divisa principal del listado: Londres guarda peniques
        # (``quote_currency`` «GBp») y el rango salia en peniques con «GBP».
        out["currency"] = listing_currency(company.ticker, company.currency)
        listed: list[tuple[date, float]] = []
        for day, close, quote in db.execute(
            select(MarketPrice.date, MarketPrice.close, MarketPrice.quote_currency).where(
                MarketPrice.company_id == company.id,
                MarketPrice.close.isnot(None),
                MarketPrice.date > today - timedelta(days=365),
                MarketPrice.date <= today,
            )
        ).all():
            got = listing_price(Decimal(str(close)), quote_currency=quote, company=company)
            if got is not None and got[1] == out["currency"]:
                listed.append((day, float(got[0])))
        rows = listed
        from app.services.split_adjustment import split_events_by_company

        splits = [day for day, _ratio in split_events_by_company(db, [company.id]).get(company.id, [])]
        out["range"] = range_from_closes(rows, today, splits)
        # Capitalización canónica única (A18): mismo hecho que sirve la
        # watchlist; solo si su divisa es la principal del listado (un
        # hecho en otra divisa se rotularía con la propia: se descarta y
        # queda el respaldo Yahoo declarado, como el resto de key-stats).
        from app.services.derived_market_cap_service import canonical_market_cap

        cap = canonical_market_cap(db, company)
        if cap is not None:
            cap_currency, cap_divisor = normalize_currency(str(cap["currency"]) if cap["currency"] else None)
            if cap_divisor == 1 and (out["currency"] is None or cap_currency == out["currency"]):
                out["market_cap"] = cap
        # Acciones oficiales: portada del último informe sumando TODAS las
        # clases (latest_cover, regla acciones-vigentes-v1) y media diluida
        # del último ejercicio. Yahoo solo respalda el recuento si no hay
        # portada válida, y entonces va rotulado como Yahoo.
        from sqlalchemy.orm import selectinload

        from app.models import FinancialFact
        from app.services.analyst_report import latest_cover
        from app.services.split_adjustment import fact_split_factor
        from app.services.ttm_service import _period_end

        share_facts = list(db.scalars(
            select(FinancialFact)
            .where(FinancialFact.company_id == company.id,
                   FinancialFact.metric.in_(("shares_outstanding", "shares_diluted")))
            .options(selectinload(FinancialFact.source))
        ).all())
        split_events = split_events_by_company(db, [company.id]).get(company.id, [])
        cover = latest_cover(share_facts, split_events, cutoff=today)
        if cover is not None and cover.get("value"):
            out["shares_outstanding"] = {
                "value": float(cover["value"]),
                "basis": cover.get("basis") or "cover",
                "as_of": cover["period_end"].isoformat()
                if hasattr(cover.get("period_end"), "isoformat")
                else cover.get("period_end"),
            }
        diluted_rows = [
            (end, fact) for fact in share_facts
            if fact.metric == "shares_diluted" and fact.value is not None
            and float(fact.value) > 0 and fact.is_reported
            and (end := _period_end(fact)) is not None and end <= today
        ]
        if diluted_rows:
            end, fact = max(diluted_rows, key=lambda row: row[0])
            factor = fact_split_factor(
                split_events, period=fact.period, filed=fact.filed, cutoff=today)
            out["shares_diluted"] = {
                "value": float(Decimal(fact.value) * factor),
                "as_of": end.isoformat(),
            }
    symbol = (company.ticker if company is not None else ticker).strip().upper()
    nxt = db.scalars(
        select(EarningsDate)
        .where(EarningsDate.ticker == symbol, EarningsDate.event_date >= today)
        .order_by(EarningsDate.event_date.asc())
    ).first()
    if nxt is not None:
        out["earnings"] = KeyDate(
            date=nxt.event_date.isoformat(),
            upcoming=True,
            confirmed=nxt.confirmed,
            source=nxt.source_label or YAHOO_SOURCE,
        )
    return out


class KeyStatsService:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._inflight: dict[tuple[asyncio.AbstractEventLoop, str], asyncio.Task] = {}

    def clear(self) -> None:
        self._cache.clear()

    async def _yahoo(self, symbol: str, today: date) -> dict[str, Any] | None:
        now = time.time()
        hit = self._cache.get(symbol)
        if hit is not None and now - hit[0] < CACHE_TTL_SECONDS:
            return hit[1]
        flight_key = (asyncio.get_running_loop(), symbol)
        task = self._inflight.get(flight_key)
        if task is None:
            async def fetch():
                try:
                    info = await asyncio.wait_for(
                        asyncio.to_thread(_fetch_yahoo_info, symbol), FETCH_TIMEOUT_SECONDS
                    )
                    data = normalize_yahoo_info(info, today)
                    data["_fetched_at"] = int(time.time())
                    self._cache[symbol] = (time.time(), data)
                    return data
                except Exception:  # noqa: BLE001 - Yahoo puede fallar; nunca se cachea un fallo
                    return None
                finally:
                    self._inflight.pop(flight_key, None)

            task = asyncio.create_task(fetch())
            self._inflight[flight_key] = task
        try:
            return await asyncio.wait_for(
                asyncio.shield(task), timeout=FETCH_TIMEOUT_SECONDS
            )
        except TimeoutError:
            return None

    async def get(self, db: Session, ticker: str) -> KeyStats:
        today = datetime.now(UTC).date()
        key = ticker.strip().upper()
        try:
            own = await run_in_threadpool(_own_data, db, key, today)
        except Exception:  # noqa: BLE001 - sin BD la ficha sigue con lo que de Yahoo
            own = {"found": False, "yahoo": key, "currency": None}
        yahoo = await self._yahoo(own["yahoo"], today) if own.get("yahoo") else None
        # Mixed DB/Yahoo response: use the actual (possibly cached) Yahoo
        # read time conservatively, never rejuvenate six-hour-old key figures.
        fetched_at = yahoo["_fetched_at"] if yahoo is not None else int(time.time())
        stats = KeyStats(symbol=key, fetched_at=fetched_at, currency=own.get("currency"),
                         adr_ratio=own.get("adr_ratio"),
                         adr_ratio_unknown=bool(own.get("adr_ratio_unknown")))
        rng: Range52w | None = own.get("range")
        same_currency = yahoo is not None and (
            own.get("currency") is None or yahoo.get("currency") == own.get("currency")
        )
        if (
            (rng is None or (rng.sessions or 0) < MIN_SESSIONS_52W)
            and same_currency
            and yahoo
            and yahoo["low_52w"]
        ):
            rng = Range52w(low=yahoo["low_52w"], high=yahoo["high_52w"], source=YAHOO_RANGE_SOURCE)
        stats.range_52w = rng
        stats.next_earnings = own.get("earnings")
        if (stats.next_earnings is None and yahoo and yahoo["earnings"]
                and yahoo["earnings"] >= today.isoformat()):
            stats.next_earnings = KeyDate(
                date=yahoo["earnings"],
                upcoming=True,
                confirmed=yahoo["earnings_confirmed"],
                source=YAHOO_SOURCE,
            )
        if yahoo and yahoo["ex_dividend"]:
            stats.ex_dividend = KeyDate(
                date=yahoo["ex_dividend"],
                upcoming=yahoo["ex_dividend"] >= today.isoformat(),
                source=YAHOO_SOURCE,
            )
        # Divisa Yahoo distinta de la del listado propio = Yahoo respondió
        # por OTRO listado (p. ej. el ADR): sus cifras en divisa
        # (capitalización, BPA, DPS) se rotularían con la divisa propia y
        # sus conteos (volumen, acciones) y su beta son de ese otro
        # listado. Todo eso queda en None (SIN_DATOS honesto), igual que ya
        # se hacía con dividend_rate y el rango 52w (A15-3). Los ratios
        # adimensionales del emisor (PER, yield, payout) no dependen de la
        # divisa de cotización y se conservan, como ya fijaba el test del
        # yield con divisa distinta.
        if yahoo and same_currency and yahoo["beta"] is not None:
            stats.beta = Beta(value=yahoo["beta"], source=YAHOO_BETA_SOURCE)
        own_cap = own.get("market_cap")
        if own_cap is not None:
            stats.market_cap = own_cap["value"]
            stats.market_cap_source = own_cap["source"]
            stats.market_cap_as_of = own_cap["as_of"]
            stats.market_cap_basis = own_cap.get("basis")
        elif yahoo and same_currency and yahoo.get("market_cap") is not None:
            stats.market_cap = yahoo.get("market_cap")
            stats.market_cap_source = YAHOO_SOURCE
            stats.market_cap_basis = "yahoo_reported"
        own_shares = own.get("shares_outstanding")
        if own_shares is not None:
            stats.shares_outstanding = own_shares["value"]
            stats.shares_outstanding_basis = own_shares["basis"]
            stats.shares_outstanding_as_of = own_shares["as_of"]
        own_diluted = own.get("shares_diluted")
        if own_diluted is not None:
            stats.shares_diluted = own_diluted["value"]
            stats.shares_diluted_as_of = own_diluted["as_of"]
        if yahoo:
            # market_cap NO se pisa aqui: ya lo puso el bloque own_cap/elif
            # canonico de arriba (union #8137 + #8146, ronda 9).
            stats.provider_pe_ratio = yahoo.get("provider_pe_ratio")
            stats.provider_pe_kind = yahoo.get("provider_pe_kind")
            stats.provider_eps_ttm = yahoo.get("provider_eps_ttm") if same_currency else None
            stats.provider_dividend_yield = yahoo.get("provider_dividend_yield")
            stats.dividend_rate = yahoo.get("dividend_rate") if same_currency else None
            stats.provider_payout_ratio = yahoo.get("provider_payout_ratio")
            stats.volume = yahoo.get("volume") if same_currency else None
            stats.avg_volume = yahoo.get("avg_volume") if same_currency else None
            # Yahoo solo respalda el recuento sin portada oficial válida:
            # pisarla con el dato de una clase rompía la cuadre con la
            # capitalización (ASTS +25,3 %).
            if stats.shares_outstanding is None and same_currency:
                stats.shares_outstanding = yahoo.get("shares_outstanding")
                if stats.shares_outstanding is not None:
                    stats.shares_outstanding_basis = "yahoo"
        if stats.currency is None and yahoo:
            stats.currency = yahoo.get("currency")
        if yahoo is None:
            stats.note = "No se pudo consultar el calendario del valor ahora: faltan beta y ex-dividendo; reintenta en unos minutos."
        return stats


key_stats_service = KeyStatsService()

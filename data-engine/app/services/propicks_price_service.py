"""F2: ingesta diaria de precios para el top-N de ProPicks + metricas de momentum.

Fuente: Yahoo Finance via yfinance (gratis, sin key). Tickers EUR (BME) usan el
sufijo .MC; el resto va tal cual (universo actual: US + BME).

Momentum: rentabilidad total 6m (126 dias) y 12m (252 dias) sobre adj_close,
persistida en calculated_metrics (momentum_6m / momentum_12m, period=fecha as_of)
para que el embudo pueda ponderarla despues. Sin imputacion: si no hay serie
suficiente no se escribe metrica.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy import and_, desc, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import CalculatedMetric, Company, MarketPrice, ProPickCandidate, ProPickRun
from app.services import movers_cache
from app.services.connectors.yahoo import yahoo_chart_symbol
from app.services.trading_sessions import is_us_exchange_label
from app.services.us_market_session import (
    NY_TZ as _NY,
)
from app.services.us_market_session import (
    session_open as _us_session_open,
)
from app.valuation.currency import (
    SUFFIX_QUOTE_UNIT,
    fx_pair_shape_codes,
    listing_quote_unit,
    normalize_currency,
)

# Dias de CALENDARIO (momentum_from_series resta timedelta(days=...)): las
# ventanas reales son 182 y 365; 126/252 eran dias de bolsa y salian como
# ~4 y ~8 meses etiquetados 6m/12m.
MOMENTUM_WINDOWS: dict[str, int] = {"momentum_6m": 182, "momentum_12m": 365}
# Momentum 12-1 (factor clasico): de t-365d a t-30d, se salta el ultimo mes.
MOMENTUM_12_1_DAYS = 365
MOMENTUM_12_1_SKIP_DAYS = 30
MIN_BARS_6M = 60   # ventanas minimas honestas (~3 meses de barras)
MIN_BARS_12M = 200
METRIC_VERSION = "v1"


# Sufijo Yahoo por bolsa del master: sin el, Yahoo resuelve el listado US por
# defecto y devuelve el gemelo americano (ALM->Almonty) o el ADR (ASML).
# La plaza US se reconoce con la lista cerrada de trading_sessions, nunca
# por subcadenas: NASDAQ STOCKHOLM / NYSE EURONEXT / BATS EUROPE contienen
# «NASDAQ»/«NYSE»/«BATS» y no son EE. UU.


_EXCHANGE_YAHOO_SUFFIX = {
    "BME": ".MC",
    "BOLSA DE MADRID": ".MC",
    "NYSE EURONEXT - EURONEXT AMSTERDAM": ".AS",
    # Mismos alias que wacc_input_service (F156): en prod el exchange llega
    # tambien como «EURONEXT AMSTERDAM» o «NYSE EURONEXT - AMSTERDAM».
    "EURONEXT AMSTERDAM": ".AS",
    "NYSE EURONEXT - AMSTERDAM": ".AS",
    "TORONTO STOCK EXCHANGE": ".TO",
    "SWISS EXCHANGE": ".SW",
    # XETRA -> .DE verificado contra Yahoo chart API 2026-09-27: SAP.DE =
    # exchange GER, divisa EUR, ~185,92 EUR (el ADR NYSE:SAP son ~210 USD).
    "XETRA": ".DE",
    "DEUTSCHE BOERSE AG": ".DE",
    # Londres y Euronext (verificado con yfinance 2026-10-27): SHEL.L = LSE en
    # GBp, CGEO.L = LSE en GBp, MC.PA = Paris en EUR, ABI.BR = Bruselas en EUR,
    # GALP.LS = Lisboa en EUR, ENI.MI = Milan en EUR. Ojo: el sufijo .L NO fija
    # la divisa (SMSN.L y CSPX.L cotizan en USD); la divisa del precio es la que
    # Yahoo declara para la cotizacion (PriceBar.quote_currency), nunca la de
    # las cuentas de la empresa.
    "LONDON STOCK EXCHANGE": ".L",
    "EURONEXT PARIS": ".PA",
    "NYSE EURONEXT - EURONEXT PARIS": ".PA",
    "NYSE EURONEXT - PARIS": ".PA",
    "EURONEXT BRUSSELS": ".BR",
    "NYSE EURONEXT - EURONEXT BRUSSELS": ".BR",
    "NYSE EURONEXT - BRUSSELS": ".BR",
    "EURONEXT LISBON": ".LS",
    "NYSE EURONEXT - EURONEXT LISBON": ".LS",
    "NYSE EURONEXT - LISBON": ".LS",
    "BORSA ITALIANA": ".MI",
    "EURONEXT MILAN": ".MI",
    "MILAN STOCK EXCHANGE": ".MI",
}


def yahoo_symbol(company: Company) -> str | None:
    """Ticker Yahoo del LISTADO REAL, o None si no hay simbolo seguro.

    Yahoo resuelve el ticker pelado en la linea US: para un emisor no-US
    devuelve el gemelo americano (TSM/TWSE -> ADR NYSE en USD guardado como
    TWD) o un homonimo (EUR sin bolsa conocida con sufijo .MC adivinado).
    Regla: bolsa mapeada -> sufijo; divisa USD -> ticker pelado (la USD es
    evidencia de linea americana: bulk import UNKNOWN, NYSE, NASDAQ, OTC);
    cualquier otra cosa -> None. Excepcion: un par de divisas inequivoco (EUR.USD) nunca recibe simbolo de accion aunque su fila declare bolsa o tipo. Los consumidores (worker intradia y
    refresh propicks) omiten el simbolo: «sin precio» antes que el precio
    de otro instrumento."""
    from app.services.listing_identity import reviewed_listing

    ticker = (company.ticker or "").strip()
    if fx_pair_shape_codes(ticker) is not None:
        # La forma manda antes que cualquier identificador: un par de divisas
        # inequivoco (EUR.USD) nunca es una accion, aunque la fila arrastre
        # un ISIN revisado. Esa combinacion es una identidad contradictoria:
        # sin simbolo hasta revision, nunca corregida por ISIN.
        return None
    listing = reviewed_listing(getattr(company, "isin", None))
    if listing:
        # ISIN revisado: solo resuelve si el resto de la fila es compatible.
        # Una divisa distinta, o una bolsa explicita que no es el mercado del
        # listado (ni un placeholder), hacen la identidad contradictoria: no se
        # corrige por ISIN ni se le asigna un precio adivinado; queda sin
        # simbolo hasta revision.
        from app.services.listing_identity import PLACEHOLDER_EXCHANGES, same_venue

        venue = (getattr(company, "exchange", "") or "").strip().upper()
        if company.currency != listing.currency:
            return None
        if venue not in PLACEHOLDER_EXCHANGES and not same_venue(listing, venue):
            return None
        return listing.yahoo
    if not ticker:
        return None
    if "." in ticker:
        # Clase US con punto (BRK.B, convencion del master) -> guion (BRK-B):
        # yfinance no devuelve barras para «BRK.B». Un sufijo de bolsa
        # (SAN.MC, CGEO.L) pasa intacto.
        return yahoo_chart_symbol(ticker)
    exchange = (getattr(company, "exchange", "") or "").strip().upper()
    currency = (getattr(company, "currency", "") or "").strip().upper()
    suffix = _EXCHANGE_YAHOO_SUFFIX.get(exchange)
    if suffix:
        return f"{ticker}{suffix}"
    us_exchange = (
        not exchange or exchange == "UNKNOWN" or is_us_exchange_label(exchange)
    )
    if currency == "USD" and us_exchange:
        # La USD es evidencia de linea americana (bulk import UNKNOWN, NYSE,
        # NASDAQ, OTC). Bolsa conocida no-US sin sufijo mapeado con USD: la
        # linea US no es el instrumento que declara la bolsa -> None. (SHEL
        # LSE/USD ya no llega aqui: Londres mapea a .L, la linea de Londres.)
        return ticker
    return None


def _symbol_suffix(symbol: str) -> str | None:
    text = symbol.strip().upper()
    return "." + text.rsplit(".", 1)[1] if "." in text else None


def bar_unit_is_known(company: Company, bar: PriceBar) -> bool:
    """¿Se sabe en que divisa esta esta barra?

    La divisa del precio es la que Yahoo declara para la cotizacion
    (``quote_currency``). Sin ella, los lectores caen a la unidad del listado
    deducida del ticker y de ``Company.currency`` (price_units). Esa deduccion
    solo vale si coincide con la unidad por defecto de la plaza del simbolo
    Yahoo: SHEL (LSE, cuentas en USD) -> SHEL.L cotiza en peniques, y una
    barra sin divisa se leeria como 3.927 USD. En ese caso la barra no se
    guarda: «sin precio» antes que un precio en otra divisa."""
    if bar.quote_currency:
        return True
    symbol = yahoo_symbol(company) or (company.ticker or "")
    suffix = _symbol_suffix(symbol)
    venue_unit = SUFFIX_QUOTE_UNIT.get(suffix) if suffix else None
    if venue_unit is None:
        return True
    declared_unit = listing_quote_unit(company.ticker, getattr(company, "currency", None))
    return normalize_currency(venue_unit) == normalize_currency(declared_unit)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PriceBar:
    day: date
    close: Decimal
    adj_close: Decimal
    volume: int | None  # None = la fuente no da el dato; 0 explicito es dato
    quote_currency: str | None = None
    market_timezone: str | None = None
    session_end: datetime | None = None


# Contrato de la guarda de ticks (ida-y-vuelta):
# una barra interior es un tick malo cuando se aleja >= 6x (en ratio, no en
# retorno: una caida nunca pasa de -100% pero si de 6x, p.ej. 49 -> 0.0021)
# de la ultima barra LIMPIA y, dentro de las siguientes MAX_CLUSTER barras,
# el precio VUELVE cerca del origen: ratio < 6x respecto a esa barra limpia.
# - Se descartan 1..MAX_CLUSTER barras seguidas del mismo lado (todas por
#   debajo o todas por encima del origen): 100 -> 0.001 -> 0.001 -> 100.
# - Recuperacion parcial NO cuenta: 100 -> 1 -> 7 conserva el 1 (7 sigue a
#   14x del origen, es un movimiento real que se asienta).
# - Una caida o subida sostenida o escalonada nunca se toca:
#   100 -> 10 -> 1 y 100 -> 1 -> 1.01 se conservan.
# - Primera y ultima barra se conservan siempre (sin contexto no hay vuelta
#   demostrable). Una vuelta que tarda mas de MAX_CLUSTER barras se conserva:
#   a esa escala ya no se distingue de un movimiento real.
# Caso real: UBS 2026-09-25 (0.0021 entre dos cierres de ~49).
ROUNDTRIP_TICK_MIN_RATIO = 6.0
ROUNDTRIP_TICK_MAX_CLUSTER = 3


def _bar_price(bar: PriceBar) -> float | None:
    """Precio de la barra para la guarda de ticks; None = N/D.

    Sin precio (adj_close y close ausentes o 0) es N/D, no un precio 0: un 0
    inventado se compararia como si fuera un dato. La guarda no filtra nunca
    con una barra sin precio (no hay ratio demostrable)."""
    raw = bar.adj_close or bar.close
    return float(raw) if raw else None


def _drop_roundtrip_ticks(bars: list[PriceBar], *, ticker: str) -> list[PriceBar]:
    """Descarta rachas de 1..3 barras interiores que son tick ida-y-vuelta."""
    ordered = sorted(bars, key=lambda b: b.day)
    if len(ordered) < 3:
        return ordered

    ratio_min = ROUNDTRIP_TICK_MIN_RATIO
    keep = [ordered[0]]
    dropped = 0
    i = 1
    last = len(ordered) - 1
    while i < last:
        base = _bar_price(keep[-1])
        price = _bar_price(ordered[i])
        skip_to = None
        if base is not None and price is not None and base > 0 and price > 0 and (
            max(price / base, base / price) >= ratio_min
        ):
            above = price > base
            for j in range(i + 1, min(i + ROUNDTRIP_TICK_MAX_CLUSTER, last) + 1):
                pj = _bar_price(ordered[j])
                if pj is None or pj <= 0:
                    break
                if max(pj / base, base / pj) < ratio_min:
                    skip_to = j  # vuelve cerca del origen: barras i..j-1 son ticks
                    break
                if (pj > base) != above:
                    break  # cambia de lado: no es una racha coherente
        if skip_to is not None:
            dropped += skip_to - i
            i = skip_to
            continue
        keep.append(ordered[i])
        i += 1
    keep.append(ordered[-1])
    if dropped:
        logger.warning(
            "upsert_prices %s: %d barra(s) descartada(s) por tick ida-y-vuelta >= %sx",
            ticker,
            dropped,
            ROUNDTRIP_TICK_MIN_RATIO,
        )
    return keep


def _volume(raw: Any) -> int | None:
    """Volumen entero; NaN/None/no numerico/negativo -> None (ausente).

    yfinance devuelve Volume=NaN en algunas sesiones (indices, LSE, dias
    festivos parciales). ``int(nan)`` lanzaba ValueError fuera del try por
    simbolo y abortaba la descarga ENTERA del lote: ningun cierre escrito.
    Un 0 EXPLICITO de la fuente se conserva como 0: None y 0 no son lo
    mismo (None = sin dato; 0 = dato), y mezclarlos hacia que una ausencia
    pisara el volumen real guardado o que un 0 legitimo se perdiera.
    """
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return int(value)


def fetch_history_yfinance(
    symbols: Sequence[str], *, period: str = "1y"
) -> dict[str, list[PriceBar]]:
    """Descarga OHLCV diaria via yfinance. Aislado para poder inyectarlo en tests."""
    import yfinance as yf

    out: dict[str, list[PriceBar]] = {}
    for symbol in symbols:
        try:
            instrument = yf.Ticker(symbol)
            if period == "7d":
                # Yahoo range=7d can return NULL closes for completed sessions
                # while the same daily history with explicit bounds has values.
                # Preserve daily bars, source units and the final-session gate.
                today = datetime.now(UTC).date()
                hist = instrument.history(
                    start=(today - timedelta(days=7)).isoformat(),
                    end=(today + timedelta(days=1)).isoformat(),
                    auto_adjust=False,
                )
            else:
                hist = instrument.history(period=period, auto_adjust=False)
        except Exception:
            out[symbol] = []
            continue
        try:
            metadata = instrument.get_history_metadata() or {}
        except Exception:
            metadata = {}
        unit = metadata.get("currency")
        timezone = metadata.get("exchangeTimezoneName")
        regular = (metadata.get("currentTradingPeriod") or {}).get("regular") or {}
        end = regular.get("end")
        session_end = datetime.fromtimestamp(end, UTC) if isinstance(end, (int, float)) else None
        bars: list[PriceBar] = []
        for idx, row in hist.iterrows():
            close = row.get("Close")
            adj = row.get("Adj Close", close)
            if close is None or adj is None:
                continue
            # yfinance devuelve NaN en dias sin cierre: un NaN guardado hacia
            # que el calculo de momentum lanzase InvalidOperation y el job
            # entero abortase sin escribir nada.
            try:
                if not (math.isfinite(float(close)) and math.isfinite(float(adj))):
                    continue
            except (TypeError, ValueError):
                continue
            bars.append(
                PriceBar(
                    day=idx.date(),
                    close=Decimal(str(round(float(close), 6))),
                    adj_close=Decimal(str(round(float(adj), 6))),
                    volume=_volume(row.get("Volume")),
                    quote_currency=unit,
                    market_timezone=timezone,
                    session_end=session_end,
                )
            )
        out[symbol] = bars
    return out


def _bar_is_final(company: Company, bar: PriceBar, now: datetime) -> bool:
    """La fuente manda sobre el reloj. Sin metadatos no se adivina bolsa por ticker."""
    try:
        zone = ZoneInfo(bar.market_timezone) if bar.market_timezone else None
    except (KeyError, ValueError):
        zone = None
    if zone is not None:
        today = now.astimezone(zone).date()
        if bar.day < today:
            return True
        if bar.day > today:
            return False
        end = bar.session_end
        return bool(end and end.astimezone(zone).date() == bar.day and now >= end)
    exchange = (company.exchange or "").upper()
    if is_us_exchange_label(exchange):
        today = now.astimezone(_NY).date()
        return bar.day < today or (bar.day == today and not _us_session_open(now))
    # Un dia UTC completo de margen evita tratar un dia local desconocido
    # como cerrado. No se publica la barra reciente sin evidencia del mercado.
    return bar.day < now.astimezone(UTC).date() - timedelta(days=1)


def upsert_prices(
    db: Session,
    company: Company,
    bars: Iterable[PriceBar],
    *,
    now: datetime | None = None,
) -> int:
    """Upsert por (company_id, date). Devuelve barras escritas.

    La barra actual requiere fin de sesión y zona de mercado de la fuente.
    Sin metadatos, solo la bolsa US explícita conserva el gate conservador
    anterior; para otros mercados se dejan pasar solo días antiguos. Estas filas se leen como cierre oficial
    (source="yfinance") en Movers, Mercado y watchlist, y una foto intradia
    escrita aquí salía en /screener como «Cierre {hoy}» a media sesión.
    """
    now = now or datetime.now(UTC)
    # Primero solo barras admisibles (finales y con unidad conocida): una barra
    # futura o intradia descartada no puede actuar como «vuelta» de un tick.
    admissible = [
        bar
        for bar in bars
        if _bar_is_final(company, bar, now) and bar_unit_is_known(company, bar)
    ]
    admissible = _drop_roundtrip_ticks(admissible, ticker=company.ticker)
    prepared: list[dict[str, Any]] = []
    for bar in admissible:
        # None = ausente -> NULL/preserva; 0 explicito de la fuente es dato.
        prepared.append(
            {
                "company_id": company.id,
                "date": bar.day,
                "open": bar.close,
                "high": bar.close,
                "low": bar.close,
                "close": bar.close,
                "adj_close": bar.adj_close,
                "volume": bar.volume,
                "source": "yfinance",
                "quote_currency": bar.quote_currency,
            }
        )
    written = len(prepared)
    if not prepared:
        return 0
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        # Una sola sentencia por tanda (PG no admite afectar dos veces la
        # misma fila en un multi-VALUES). La reduccion por dia conserva la
        # semantica del upsert fila a fila anterior: OHLC de la primera
        # barra del dia (el UPDATE nunca los tocaba), close/adj_close/divisa
        # y fuente de la ultima, y el ultimo volumen CON dato (None =
        # ausente, no borra: coalesce dentro de la tanda).
        by_day: dict[Any, dict[str, Any]] = {}
        for row in prepared:
            prev = by_day.get(row["date"])
            if prev is None:
                by_day[row["date"]] = row
                continue
            prev["close"] = row["close"]
            prev["adj_close"] = row["adj_close"]
            prev["quote_currency"] = row["quote_currency"]
            prev["source"] = row["source"]
            if row["volume"] is not None:
                prev["volume"] = row["volume"]
        stmt = pg_insert(MarketPrice).values(list(by_day.values()))
        stmt = stmt.on_conflict_do_update(
            constraint="uq_market_price_company_date",
            set_={
                "close": stmt.excluded.close,
                "adj_close": stmt.excluded.adj_close,
                # Un re-sync sin volumen (NaN de la fuente) NO pisa el
                # volumen real ya guardado: ausente no borra dato.
                "volume": sa.func.coalesce(stmt.excluded.volume, MarketPrice.volume),
                "source": stmt.excluded.source,
                "quote_currency": stmt.excluded.quote_currency,
            },
        )
        db.execute(stmt)
    else:
        # Una sola lectura por tanda: la clave (company_id, date) es unica y
        # la lista de dias acota la query (sin historial que hidratar).
        days = {row["date"] for row in prepared}
        existing_by_day = {
            row.date: row
            for row in db.scalars(
                select(MarketPrice).where(
                    MarketPrice.company_id == company.id,
                    MarketPrice.date.in_(days),
                )
            )
        }
        for values in prepared:
            existing = existing_by_day.get(values["date"])
            volume = values["volume"]
            if existing is not None:
                # Mismo valor: no se reescribe la fila (ni su updated_at);
                # la via Postgres tampoco toca updated_at en el conflicto.
                unchanged = (
                    existing.close == values["close"]
                    and existing.adj_close == values["adj_close"]
                    and existing.source == values["source"]
                    and existing.quote_currency == values["quote_currency"]
                    and (volume is None or existing.volume == volume)
                )
                if unchanged:
                    continue
                existing.close = values["close"]
                existing.adj_close = values["adj_close"]
                # Igual que la via Postgres: ausente no borra dato real.
                if volume is not None:
                    existing.volume = volume
                existing.source = values["source"]
                existing.quote_currency = values["quote_currency"]
            else:
                new_row = MarketPrice(**values)
                db.add(new_row)
                # Un dia duplicado en la misma tanda actualiza el pendiente,
                # como hacia el SELECT por barra con autoflush.
                existing_by_day[values["date"]] = new_row
    # Movers cachea el cálculo de cierres: se invalida tras el commit.
    movers_cache.mark_prices_written(db)
    return written


def momentum_from_series(series: Sequence[tuple[date, Decimal]], days: int) -> Decimal | None:
    """Rentabilidad entre el ultimo adj_close y el mas cercano a `days` atras.

    `series` ordenada ascendente por fecha. None si no hay datos suficientes.
    """
    if len(series) < 2:
        return None
    last_day, last_px = series[-1]
    target = last_day - timedelta(days=days)
    past = [(d, p) for d, p in series if d <= target]
    if not past:
        return None
    past_day, past_px = past[-1]
    # Exigimos que el punto pasado este razonablemente cerca del objetivo
    # (+-20 dias) para no vender como 6m un retorno de 2 semanas.
    if abs((past_day - target).days) > 20:
        return None
    if past_px <= 0:
        return None
    return (last_px - past_px) / past_px


def momentum_12_1_from_series(
    series: Sequence[tuple[date, Decimal]],
    *,
    days: int = MOMENTUM_12_1_DAYS,
    skip_days: int = MOMENTUM_12_1_SKIP_DAYS,
) -> Decimal | None:
    """Momentum 12-1: adj_close(t-`skip_days`)/adj_close(t-`days`) - 1.

    Se salta el ultimo mes (reversión a corto plazo, Jegadeesh-Titman). Ambos
    puntos con la tolerancia de +-20 dias de momentum_from_series; None si
    falta algun punto, si la serie es corta o si algun precio es <= 0.
    `series` ordenada ascendente y ya acotada a date <= as_of por el llamador.
    """
    if len(series) < 2:
        return None
    last_day = series[-1][0]
    end_target = last_day - timedelta(days=skip_days)
    end_past = [(d, p) for d, p in series if d <= end_target]
    if not end_past:
        return None
    end_day, end_px = end_past[-1]
    if abs((end_day - end_target).days) > 20:
        return None
    start_target = last_day - timedelta(days=days)
    start_past = [(d, p) for d, p in series if d <= start_target]
    if not start_past:
        return None
    start_day, start_px = start_past[-1]
    if abs((start_day - start_target).days) > 20:
        return None
    if start_px <= 0 or end_px <= 0:
        return None
    return (end_px - start_px) / start_px


def compute_momentum_metrics(
    db: Session,
    companies: Sequence[Company],
    *,
    as_of: date,
) -> dict[str, int]:
    """Calcula y persiste momentum_6m/12m en calculated_metrics.

    Tres consultas para todo el lote (antes ~3 por empresa): recuento de
    barras validas y ultima fecha VALIDA por empresa sobre TODA la historia
    (los umbrales MIN_BARS no cambian), barras solo de la ventana que el
    momentum puede mirar y metricas ya persistidas para este as_of. La
    ingesta rechaza cierres no finitos, asi que IS NOT NULL + > 0 equivale
    al filtro de finitud del calculo original.

    La ventana es [d0 - 405 dias, d0] por empresa: el punto pasado de 12m
    esta como mucho a 365+20 dias de la ultima barra d0, y un punto mas
    viejo seria rechazado por la regla de +-20 dias de momentum_from_series,
    asi que acotar no cambia ningun resultado.
    """
    tenant_id = db.info.get("tenant_id")
    stats = {"momentum_6m": 0, "momentum_12m": 0, "momentum_12_1": 0, "skipped": 0}
    if not companies:
        return stats

    valid_price = and_(MarketPrice.adj_close.is_not(None), MarketPrice.adj_close > 0)
    company_ids = [c.id for c in companies]
    totals = {
        cid: (int(n), d0)
        for cid, n, d0 in db.execute(
            select(
                MarketPrice.company_id,
                func.count().filter(valid_price),
                func.max(MarketPrice.date).filter(valid_price),
            )
            .where(MarketPrice.company_id.in_(company_ids), MarketPrice.date <= as_of)
            .group_by(MarketPrice.company_id)
        )
    }
    eligible = [
        c
        for c in companies
        if (t := totals.get(c.id)) is not None and t[0] >= MIN_BARS_6M and t[1] is not None
    ]
    stats["skipped"] = len(companies) - len(eligible)
    if not eligible:
        return stats

    window_start = min(totals[c.id][1] for c in eligible) - timedelta(days=405)
    bars: dict[int, list[tuple[date, Decimal]]] = {c.id: [] for c in eligible}
    for cid, day, px in db.execute(
        select(MarketPrice.company_id, MarketPrice.date, MarketPrice.adj_close)
        .where(
            MarketPrice.company_id.in_([c.id for c in eligible]),
            MarketPrice.date <= as_of,
            MarketPrice.date >= window_start,
            valid_price,
        )
        .order_by(MarketPrice.company_id, MarketPrice.date)
    ):
        price = Decimal(str(px))
        if price.is_finite():
            bars[cid].append((day, price))

    existing = {
        (m.company_id, m.metric): m
        for m in db.scalars(
            select(CalculatedMetric).where(
                CalculatedMetric.tenant_id == tenant_id,
                CalculatedMetric.company_id.in_([c.id for c in eligible]),
                CalculatedMetric.metric.in_([*MOMENTUM_WINDOWS, "momentum_12_1"]),
                CalculatedMetric.period == as_of.isoformat(),
                CalculatedMetric.definition_version == METRIC_VERSION,
            )
        )
    }

    for company in eligible:
        n_bars, d0 = totals[company.id]
        series = [
            (day, price)
            for day, price in bars[company.id]
            if day >= d0 - timedelta(days=405)
        ]
        for metric, days in MOMENTUM_WINDOWS.items():
            if n_bars < (MIN_BARS_12M if days > 182 else MIN_BARS_6M):
                continue
            value = momentum_from_series(series, days)
            if value is None:
                continue
            trace = {
                "window_days": days,
                "as_of": as_of.isoformat(),
                "last_bar_date": series[-1][0].isoformat(),
            }
            row = existing.get((company.id, metric))
            if row is not None:
                row.value = value
                row.calculation_trace = trace
            else:
                db.add(
                    CalculatedMetric(
                        tenant_id=tenant_id,
                        company_id=company.id,
                        metric=metric,
                        value=value,
                        unit="decimal",
                        period=as_of.isoformat(),
                        fiscal_year=as_of.year,
                        status="ok",
                        definition_version=METRIC_VERSION,
                        formula=f"adj_close(t)/adj_close(t-{days}d) - 1 sobre market_prices (yfinance)",
                        numerator=None,
                        denominator=None,
                        source_fact_ids=[],
                        calculation_trace=trace,
                    )
                )
            stats[metric] += 1
        # Momentum 12-1 (factor observacional): misma serie y minimos de 12m.
        if n_bars >= MIN_BARS_12M:
            m121 = momentum_12_1_from_series(series)
            if m121 is not None:
                trace121 = {
                    "window_days": MOMENTUM_12_1_DAYS,
                    "skip_days": MOMENTUM_12_1_SKIP_DAYS,
                    "as_of": as_of.isoformat(),
                    "last_bar_date": series[-1][0].isoformat(),
                }
                row = existing.get((company.id, "momentum_12_1"))
                if row is not None:
                    row.value = m121
                    row.calculation_trace = trace121
                else:
                    db.add(
                        CalculatedMetric(
                            tenant_id=tenant_id,
                            company_id=company.id,
                            metric="momentum_12_1",
                            value=m121,
                            unit="decimal",
                            period=as_of.isoformat(),
                            fiscal_year=as_of.year,
                            status="ok",
                            definition_version=METRIC_VERSION,
                            formula=(
                                f"adj_close(t-{MOMENTUM_12_1_SKIP_DAYS}d)/"
                                f"adj_close(t-{MOMENTUM_12_1_DAYS}d) - 1 sobre "
                                "market_prices (yfinance)"
                            ),
                            numerator=None,
                            denominator=None,
                            source_fact_ids=[],
                            calculation_trace=trace121,
                        )
                    )
                stats["momentum_12_1"] += 1
    db.flush()
    return stats


def latest_run_passed_companies(db: Session, *, limit: int = 500) -> list[Company]:
    """Todas las aprobadas del ultimo run completado (rank primero, luego score).

    Las joyas ocultas viven fuera del top-N: el top del embudo de calidad son
    mega-caps, y las gemas (cap 300M-10.000M) estan mas abajo del ranking. Si
    solo se refrescan precios del top-N, ninguna aprobada pequena tiene precio
    fresco y `find_gems` devuelve una lista vacia.
    """
    run = db.scalar(
        select(ProPickRun)
        .where(
            ProPickRun.status == "completed",
            *tenant_filters(db, ProPickRun),
        )
        .order_by(desc(ProPickRun.id))
        .limit(1)
    )
    if run is None:
        return []
    rows = db.execute(
        select(Company)
        .join(ProPickCandidate, ProPickCandidate.company_id == Company.id)
        .where(
            ProPickCandidate.run_id == run.id,
            ProPickCandidate.passed.is_(True),
            *tenant_filters(db, ProPickCandidate),
        )
        .order_by(
            ProPickCandidate.rank.asc().nulls_last(),
            ProPickCandidate.score.desc(),
        )
        .limit(limit)
    ).scalars().all()
    return list(rows)



# Simbolos por tanda (descarga + upsert + commit).
PROPICKS_PRICE_CHUNK = 50


def refresh_propicks_prices(
    db: Session,
    *,
    top_n: int = 40,
    max_companies: int = 500,
    period: str = "2y",  # 12m de momentum exige > 365 dias de historia
    fetcher: Callable[..., dict[str, list[PriceBar]]] = fetch_history_yfinance,
    as_of: date | None = None,
    budget_seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Job F2: precios diarios + momentum del embudo.

    Cobertura de precios: TODAS las aprobadas del ultimo run (hasta
    ``max_companies``), no solo el top-N rankeado. Con cobertura solo top-N,
    ninguna empresa pequena llegaba a tener precio fresco y la pantalla de
    joyas salia sistematicamente vacia (top de calidad = mega-caps, fuera de
    la banda 300M-10.000M). El momentum se calcula para toda empresa con
    serie suficiente; ``top_n`` queda como parametro legacy aceptado por
    compatibilidad de llamadas existentes.
    """
    as_of = as_of or date.today()
    companies = latest_run_passed_companies(db, limit=max_companies)
    if not companies:
        return {"status": "skipped", "reason": "no completed propick run", "companies": 0}
    symbols = list({s: c for c in companies if (s := yahoo_symbol(c)) is not None}.items())
    bars_written = 0
    covered: list[Company] = []
    started = clock()
    truncated = False
    # Por tandas confirmadas: una sola descarga de todo el universo no cabia
    # en el TimeLimit y al matarla se perdia entera (prod, 1-nov-2026).
    for start in range(0, len(symbols), PROPICKS_PRICE_CHUNK):
        if start and budget_seconds is not None and clock() - started > budget_seconds:
            truncated = True
            break
        chunk = symbols[start : start + PROPICKS_PRICE_CHUNK]
        history = fetcher([symbol for symbol, _ in chunk], period=period)
        for symbol, company in chunk:
            bars = history.get(symbol) or []
            if not bars:
                continue
            bars_written += upsert_prices(db, company, bars)
            covered.append(company)
        db.commit()
    momentum = compute_momentum_metrics(db, covered, as_of=as_of)
    db.commit()
    return {
        "status": "partial" if truncated else "ok",
        "truncated": truncated,
        "companies": len(companies),
        "covered": len(covered),
        "bars_written": bars_written,
        "momentum": momentum,
        "as_of": as_of.isoformat(),
    }

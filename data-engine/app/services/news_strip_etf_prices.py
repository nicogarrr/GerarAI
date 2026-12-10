"""Cierre datado y variacion diaria de los ETFs de la tira de noticias.

La tira de tickers relacionados muestra cada ETF tematico (UFO, NASA, JEDI)
con el peso del ticker segun los holdings oficiales del emisor. La captura de
referencia (tabla tipo Benzinga/Fidelity) tambien da el precio del ETF y su
variacion del dia; aqui se ingestan los cierres diarios de esos ETFs desde
Yahoo (la fuente de cierres oficiales que ya usa el resto de la app) en
``benchmark_prices``, la tabla global de series fuera del master de empresas
(la misma donde vive SPY: un Company por ETF se colaria en movers y jobs).

Reglas de veracidad, como en el resto de la app:
- cada fila lleva su fuente (``yfinance``) y la fecha de su sesion;
- nunca se guarda un cierre de un dia futuro ni un valor no positivo;
- si la fuente falla o no devuelve barras validas, se conserva lo anterior;
- la variacion solo se publica entre las dos ultimas sesiones distintas, con
  cierres ajustados cuando ambas filas los traen (un split no es una caida).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.benchmark_price import BenchmarkPrice
from app.services.etf_holdings import SOURCES

SOURCE = "yfinance"

# Veracidad: un cierre con mas de esta edad no se muestra como precio
# (cubre fines de semana y festivos; mas alla, el chip sale solo con peso).
MAX_QUOTE_AGE_DAYS = 7


def _strip_symbols() -> dict[str, str]:
    """etf -> simbolo Yahoo, solo para ETFs con listado conocido."""
    return {etf: src.yahoo_symbol for etf, src in SOURCES.items() if src.yahoo_symbol}


def _positive(value: object) -> Decimal | None:
    try:
        amount = Decimal(str(value))
    except Exception:  # noqa: BLE001 - Decimal(None), Decimal("abc")...
        return None
    return amount if amount.is_finite() and amount > 0 else None


def ingest_strip_etf_prices(
    db: Session,
    *,
    period: str = "5d",
    fetcher: Callable[..., dict[str, list[Any]]] | None = None,
    today: date | None = None,
) -> dict[str, str]:
    """Ingesta diaria de los cierres de los ETFs de la tira. Nunca lanza por
    simbolo: un ETF caido no impide guardar los demas ni borra lo anterior.

    Upsert por (symbol, date); una fila igual no se reescribe (ni su
    updated_at), como en la ingesta de SPY.
    """
    if fetcher is None:
        from app.services.propicks_price_service import fetch_history_yfinance

        fetcher = fetch_history_yfinance
    today = today or date.today()
    symbols = _strip_symbols()
    history = fetcher(list(symbols.values()), period=period)
    out: dict[str, str] = {}
    for etf, yahoo in symbols.items():
        try:
            bars = list(history.get(yahoo) or [])
        except Exception:  # noqa: BLE001 - un fetcher roto no tumba el job
            bars = []
        valid = [
            bar
            for bar in bars
            if bar.day <= today and _positive(bar.close) is not None and _positive(bar.adj_close) is not None
        ]
        if not valid:
            out[etf] = "sin barras validas: se conserva lo anterior"
            continue
        days = {bar.day for bar in valid}
        existing_by_day = {
            row.date: row
            for row in db.scalars(
                select(BenchmarkPrice).where(
                    BenchmarkPrice.symbol == etf,
                    BenchmarkPrice.date.in_(days),
                )
            )
        }
        written = 0
        for bar in valid:
            close = _positive(bar.close)
            adj = _positive(bar.adj_close)
            existing = existing_by_day.get(bar.day)
            if existing is not None:
                if existing.close != close or existing.adj_close != adj or existing.source != SOURCE:
                    existing.close = close
                    existing.adj_close = adj
                    existing.source = SOURCE
            else:
                existing = BenchmarkPrice(symbol=etf, date=bar.day, close=close, adj_close=adj, source=SOURCE)
                db.add(existing)
                # Un dia duplicado en la misma tanda actualiza el pendiente.
                existing_by_day[bar.day] = existing
            written += 1
        db.commit()
        out[etf] = f"ok {written} barras hasta {max(days).isoformat()}"
    return out


def strip_etf_quotes(
    db: Session,
    *,
    today: date | None = None,
    etfs: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Ultimo cierre y variacion diaria por ETF de la tira.

    ``etfs`` limita la lectura a esos ETFs (una consulta por ETF): quien solo
    pinta algunos chips no paga las demas. None = todos los de la tira.

    La variacion solo sale de las dos ultimas sesiones DISTINTAS (no del
    mismo dia repetido), con cierres ajustados si ambas filas los tienen;
    sin dos sesiones o con valores no positivos, None (nunca 0 % inventado).
    """
    today = today or date.today()
    out: dict[str, dict[str, Any]] = {}
    for etf in _strip_symbols():
        if etfs is not None and etf not in etfs:
            continue
        rows = db.scalars(
            select(BenchmarkPrice)
            .where(BenchmarkPrice.symbol == etf, BenchmarkPrice.date <= today)
            .order_by(BenchmarkPrice.date.desc())
            .limit(2)
        ).all()
        if not rows:
            continue
        latest = rows[0]
        stale = latest.date < today - timedelta(days=MAX_QUOTE_AGE_DAYS)
        price = None if stale else _positive(latest.close)
        change_pct: float | None = None
        if not stale and len(rows) == 2 and rows[1].date < latest.date:
            previous = rows[1]
            last_adj, prev_adj = _positive(latest.adj_close), _positive(previous.adj_close)
            if last_adj is not None and prev_adj is not None:
                last, prev = last_adj, prev_adj
            else:
                last, prev = _positive(latest.close), _positive(previous.close)
            if last is not None and prev is not None:
                change_pct = round(float((last - prev) / prev * 100), 2)
        src = SOURCES.get(etf)
        out[etf] = {
            "price": float(price) if price is not None else None,
            "date": latest.date.isoformat(),
            "change_pct": change_pct,
            "currency": src.currency if src else None,
        }
    return out

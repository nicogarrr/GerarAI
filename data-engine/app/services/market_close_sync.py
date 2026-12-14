"""Cierres oficiales diarios para todo el universo (market_prices).

El refresco intradia y las cotizaciones spot (Finnhub/FMP/yahoo 15 min) guardan
una foto del precio en un momento cualquiera, no el cierre oficial. Comparar
dos fotos daba variaciones distintas de las del proveedor (AAPL +0,45 % frente
a +0,43 %). Este job descarga las barras diarias reales (yfinance, sin ajustar)
de las ultimas sesiones y las escribe con source="yfinance": es la unica fuente
que Movers, Mercado y watchlist consideran cierre."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import Company, MarketPrice
from app.services.propicks_price_service import (
    PriceBar,
    _bar_is_final,
    bar_unit_is_known,
    fetch_history_yfinance,
    upsert_prices,
    yahoo_symbol,
)
from app.services.us_market_session import (
    NY_TZ as _NY,
)
from app.services.us_market_session import (
    SESSION_CLOSED_AFTER as _SESSION_CLOSED_AFTER,
)

logger = logging.getLogger(__name__)

CHUNK = 100
MIN_TARGET_COVERAGE = 0.90
# Cobertura para dar la sesion por cerrada (marcador done del worker): mas
# exigente que MIN_TARGET_COVERAGE. Con 0.90, la sesion del 2026-12-11 se
# marco done en la primera pasada con 1877/1952 cierres (96 %): faltaban 63
# empresas, entre ellas AAPL/MSFT/AMZN/GOOGL, y el recovery horario nunca
# reintento porque el marcador ya existia. Un dia normal cubre ~99,3 %
# (1938/1952 el 2026-12-10); por debajo de 0.99 el recovery sigue
# reintentando (acotado: 3 descargas/6 h) hasta rellenar los huecos que
# Yahoo publica tarde. La sesion sigue siendo usable desde 0.90.
DONE_TARGET_COVERAGE = 0.99


def last_completed_us_session(now: datetime) -> date:
    local = now.astimezone(_NY)
    day = local.date()
    if (local.hour, local.minute) < _SESSION_CLOSED_AFTER:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def sync_official_closes(
    db: Session,
    *,
    period: str = "7d",
    fetcher: Callable[..., dict[str, list[PriceBar]]] = fetch_history_yfinance,
    now: datetime | None = None,
    chunk: int = CHUNK,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    skipped = 0
    target_date = last_completed_us_session(now)
    target_covered = 0
    companies = list(db.scalars(select(Company).order_by(Company.ticker)).all())
    by_symbol = {s: c for c in companies if (s := yahoo_symbol(c)) is not None}
    symbols = list(by_symbol)
    written = 0
    latest_date: date | None = None
    covered = 0
    failed_chunks = 0
    failed_symbols: list[str] = []
    last_error: Exception | None = None
    for start in range(0, len(symbols), chunk):
        part = symbols[start : start + chunk]
        try:
            history = fetcher(part, period=period)
        except Exception as exc:  # noqa: BLE001 - un lote caido no tumba el resto
            # Un fallo de red/rate limit en un lote dejaba sin cierre a todos
            # los lotes siguientes. Se registra y se sigue con el proximo.
            logger.warning("market_close_sync: lote %s fallo: %s", start // chunk, exc)
            failed_chunks += 1
            failed_symbols.extend(part)
            last_error = exc
            continue
        for symbol in part:
            bars = history.get(symbol) or []
            if not bars:
                continue
            target_covered += int(any(bar.day == target_date and _bar_is_final(by_symbol[symbol], bar, now)
                                      and bar_unit_is_known(by_symbol[symbol], bar) for bar in bars))
            count = upsert_prices(db, by_symbol[symbol], bars, now=now)
            written += count
            if count:
                latest = max(bar.day for bar in bars
                             if _bar_is_final(by_symbol[symbol], bar, now)
                             and bar_unit_is_known(by_symbol[symbol], bar))
                latest_date = max(latest_date, latest) if latest_date else latest
            skipped += len(bars) - count
            covered += int(count > 0)
        db.commit()
    if last_error is not None and len(failed_symbols) == len(symbols):
        # Todo caido: se propaga para que el actor registre el error y
        # reintente como antes (no un «ok» vacio).
        raise last_error
    target_coverage = target_covered / len(symbols) if symbols else 0.0
    complete = target_coverage >= MIN_TARGET_COVERAGE
    status = "partial" if failed_chunks or not complete else "ok"
    return {
        "status": status,
        "target_date": target_date.isoformat(),
        "target_covered": target_covered,
        "target_coverage": target_coverage,
        "target_missing": max(0, len(symbols) - target_covered),
        "minimum_target_coverage": MIN_TARGET_COVERAGE,
        "failed_chunks": failed_chunks,
        "failed_symbols": failed_symbols,
        "companies": len(companies),
        "with_symbol": len(symbols),
        "covered": covered,
        "bars_written": written,
        "latest_date": latest_date.isoformat() if latest_date else None,
        "partial_session_skipped": skipped > 0,
    }


# Historial minimo que se considera suficiente para no re-descargar.
BACKFILL_MIN_HISTORY_DAYS = 300
BACKFILL_PERIOD = "1y"


def companies_needing_history_backfill(
    db: Session, company_ids: Iterable[int], *, today: date | None = None
) -> list[int]:
    """Ids sin historial profundo en MarketPrice (una sola query agrupada).

    MarketPrice solo acumula hacia adelante (sync_official_closes escribe la
    ultima semana cada dia), asi que una compania recien creada no tiene
    pasado: las metricas de cartera median ventanas de dias con pinta de
    anos. Estas son las candidatas a backfill.
    """
    ids = sorted({int(id_) for id_ in company_ids})
    if not ids:
        return []
    today = today or datetime.now(UTC).date()
    threshold = today - timedelta(days=BACKFILL_MIN_HISTORY_DAYS)
    earliest = dict(
        db.execute(
            select(MarketPrice.company_id, func.min(MarketPrice.date))
            .where(MarketPrice.company_id.in_(ids))
            .group_by(MarketPrice.company_id)
        ).all()
    )
    return [
        id_
        for id_ in ids
        if earliest.get(id_) is None or earliest[id_] > threshold
    ]


# Backfill profundo: la regresion de beta necesita >= 252 cierres alineados.
DEEP_PERIOD = "2y"
DEEP_MIN_CLOSES = 252
DEEP_WINDOW_DAYS = 400
DEEP_BATCH_BUDGET = 25


def companies_lacking_deep_history(
    db: Session,
    *,
    today: date | None = None,
    ids: Iterable[int] | None = None,
    min_closes: int = DEEP_MIN_CLOSES,
    window_days: int = DEEP_WINDOW_DAYS,
) -> list[int]:
    """Ids vivos, con simbolo Yahoo seguro, con < min_closes cierres en la ventana.

    Sin simbolo seguro no se encola (no hay barras que pedir sin mezclar
    instrumentos); delisted_at fuera. Orden por id."""
    today = today or datetime.now(UTC).date()
    since = today - timedelta(days=window_days)
    counts = (
        select(MarketPrice.company_id, func.count(MarketPrice.id).label("n"))
        .where(MarketPrice.date >= since, MarketPrice.close > 0)
        .group_by(MarketPrice.company_id)
        .subquery()
    )
    query = (
        select(Company)
        .outerjoin(counts, counts.c.company_id == Company.id)
        .where(Company.delisted_at.is_(None))
        .where(func.coalesce(counts.c.n, 0) < min_closes)
        .order_by(Company.id)
    )
    if ids is not None:
        wanted = sorted({int(i) for i in ids})
        if not wanted:
            return []
        query = query.where(Company.id.in_(wanted))
    return [c.id for c in db.scalars(query).all() if yahoo_symbol(c) is not None]


def backfill_company_history(
    db: Session,
    company: Company,
    *,
    period: str = BACKFILL_PERIOD,
    fetcher: Callable[..., dict[str, list[PriceBar]]] = fetch_history_yfinance,
    today: date | None = None,
    deep: bool = False,
) -> dict[str, Any]:
    """Descarga ~1 ano de historia de UNA compania (una llamada, ritmo amable).

    ``deep=True`` (job de backfill profundo): periodo de 2 anos y suficiencia por
    NUMERO de cierres (>= DEEP_MIN_CLOSES en la ventana), no por el primero.

    Idempotente: upsert por (company_id, date). Sin simbolo Yahoo, con
    historial ya suficiente o con fuente sin barras: skip declarado, sin
    inventar barras.
    """
    symbol = yahoo_symbol(company)
    if symbol is None:
        return {"status": "skipped", "reason": "sin simbolo Yahoo"}
    if deep:
        period = DEEP_PERIOD
        needs = company.id in companies_lacking_deep_history(
            db, today=today, ids=[company.id]
        )
    else:
        needs = company.id in companies_needing_history_backfill(
            db, [company.id], today=today
        )
    if not needs:
        return {"status": "skipped", "reason": "historico suficiente"}
    history = fetcher([symbol], period=period)
    bars = history.get(symbol) or []
    if not bars:
        return {"status": "skipped", "reason": "fuente sin barras"}
    written = upsert_prices(db, company, bars)
    db.commit()
    return {"status": "ok", "bars_written": written, "period": period}


# Escalonado entre backfills: una importacion puede estrenar N companias y
# N tareas en paralelo contra Yahoo dispararian el rate limit de la fuente.
BACKFILL_STAGGER_MS = 60_000


def _send_backfill(
    company_id: int, tenant_id: int | None, user_id: str | None, delay_ms: int
) -> None:
    from app.workers.dramatiq_app import backfill_company_price_history

    backfill_company_price_history.send_with_options(
        args=(company_id,),
        kwargs={"tenant_id": tenant_id, "user_id": user_id},
        delay=delay_ms,
    )


def enqueue_price_backfills(
    db: Session,
    company_ids: Iterable[int],
    *,
    tenant_id: int | None = None,
    user_id: str | None = None,
    stagger_ms: int = BACKFILL_STAGGER_MS,
    sender: Callable[[int, int | None, str | None, int], None] = _send_backfill,
    today: date | None = None,
) -> int:
    """Encola backfills ESCALONADOS para las companias sin historial profundo.

    Devuelve cuantas tareas se encolaron. El delay incremental (0, stagger,
    2*stagger, ...) evita que una importacion con N companias nuevas dispare
    N llamadas simultaneas contra la fuente (rate limit).
    """
    enqueued = 0
    for company_id in companies_needing_history_backfill(db, company_ids, today=today):
        sender(company_id, tenant_id, user_id, enqueued * stagger_ms)
        enqueued += 1
    return enqueued


def _send_deep_backfill(
    company_id: int, tenant_id: int | None, user_id: str | None, delay_ms: int
) -> None:
    from app.workers.dramatiq_app import backfill_company_price_history

    backfill_company_price_history.send_with_options(
        args=(company_id,),
        kwargs={"tenant_id": tenant_id, "user_id": user_id, "deep": True},
        delay=delay_ms,
    )


def enqueue_deep_price_backfills(
    db: Session,
    *,
    tenant_id: int | None = None,
    user_id: str | None = None,
    budget: int = DEEP_BATCH_BUDGET,
    stagger_ms: int = BACKFILL_STAGGER_MS,
    sender: Callable[[int, int | None, str | None, int], None] = _send_deep_backfill,
    today: date | None = None,
) -> dict[str, Any]:
    """Encola un lote acotado (``budget``) de backfills de 2 anos, escalonados.

    Los ids se rotan por dia (offset = ordinal * budget) para que los que la
    fuente no sirve no acaparen todos los lotes. Presupuesto 0 = no hace nada.
    Devuelve cuantos faltan, cuantos se encolaron y el offset usado."""
    today = today or datetime.now(UTC).date()
    pending = companies_lacking_deep_history(db, today=today)
    if budget <= 0 or not pending:
        return {"pending": len(pending), "enqueued": 0, "offset": 0}
    offset = (today.toordinal() * budget) % len(pending)
    rotated = pending[offset:] + pending[:offset]
    batch = rotated[:budget]
    for i, company_id in enumerate(batch):
        sender(company_id, tenant_id, user_id, i * stagger_ms)
    return {"pending": len(pending), "enqueued": len(batch), "offset": offset}

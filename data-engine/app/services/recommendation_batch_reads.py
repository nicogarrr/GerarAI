"""Lecturas acotadas al lote de recomendaciones, sin caché entre peticiones."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import case, func, select, union_all
from sqlalchemy.orm import Session, load_only

from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import (
    EarningsDate,
    InsiderTransaction,
    NewsEvent,
    ResearchAlert,
    SavedScreen,
    SavedScreenMatch,
    ThesisVersion,
)

logger = logging.getLogger(__name__)

ENTRY_STATUSES = ("triggered", "active", "firing")


def _insider_counts_and_periods(
    db: Session, tickers: list[str]
) -> tuple[dict[str, tuple[int, int]], dict[str, str]]:
    """Conteos y rango de fechas de las filas CONTADAS, en una consulta.

    La cita insider decía siempre «sin periodo declarado» porque el
    adaptador nunca poblaba ``insider_period``: un conteo de Form 4 sin
    rango no se puede contrastar. El rango sale de ``tx_date`` de las
    mismas filas no derivadas A/D que suman los conteos; fechas no ISO
    se descartan (no se inventa un periodo).
    """
    form = InsiderTransaction

    def count_code(code: str):
        matched = form.is_derivative.is_not(True) & (func.upper(form.acquired_disposed) == code)
        return func.sum(case((matched, 1), else_=0))

    counted = form.is_derivative.is_not(True) & func.upper(
        form.acquired_disposed
    ).in_(("A", "D"))
    query = (
        select(
            form.issuer_ticker,
            count_code("A"),
            count_code("D"),
            func.min(case((counted, form.tx_date))),
            func.max(case((counted, form.tx_date))),
        )
        .where(form.issuer_ticker.in_(tickers), *tenant_filters(db, form))
        .group_by(form.issuer_ticker)
    )
    counts: dict[str, tuple[int, int]] = {}
    periods: dict[str, str] = {}
    for ticker, buys, sells, first, last in db.execute(query):
        if ticker is None:
            continue
        counts[ticker] = (int(buys), int(sells))
        days = [
            str(value)[:10]
            for value in (first, last)
            if value and len(str(value)) >= 10 and str(value)[4] == "-"
        ]
        if len(days) == 2:
            periods[ticker] = days[0] if days[0] == days[1] else f"{days[0]}–{days[1]}"
    return counts, periods


def insider_counts(db: Session, tickers: list[str]) -> dict[str, tuple[int, int]]:
    """Una clave si hay filas, incluso si son todas derivadas (0/0 no es ausencia)."""
    return _insider_counts_and_periods(db, tickers)[0]


def insider_periods(db: Session, tickers: list[str]) -> dict[str, str]:
    """Rango ISO de ``tx_date`` de las filas insider contadas por ticker."""
    return _insider_counts_and_periods(db, tickers)[1]


def _theses(db: Session, ids: list[int]) -> dict[int, ThesisVersion]:
    # Igual que claim_scope.latest_thesis_version: la máxima, incluidos borradores.
    # El estado published se exige después, no al escoger la versión.
    t = ThesisVersion
    scope = tenant_filters(db, t)
    latest = (
        select(t.company_id, func.max(t.version).label("version"))
        .where(t.company_id.in_(ids), *scope)
        .group_by(t.company_id)
        .subquery()
    )
    query = (
        select(t)
        .join(latest, (latest.c.company_id == t.company_id) & (latest.c.version == t.version))
        .where(*scope)
        .options(load_only(t.company_id, t.version, t.status, t.invalidation_rules, t.valuation_basis))
    )
    return {row.company_id: row for row in db.scalars(query)}


def _news(db: Session, ids: list[int]) -> dict[int, list[Any]]:
    # Hasta 5 filas por empresa. Cada rama aprovecha el índice por tenant,
    # empresa, fecha e id sin numerar todo el histórico de noticias.
    n = NewsEvent
    scope = tenant_filters(db, n)
    branches = []
    for company_id in ids:
        latest = (
            select(n.company_id, n.id, n.date, n.title, n.source, n.url, n.impact_direction)
            .where(n.company_id == company_id, *scope)
            .order_by(n.date.desc(), n.id.desc())
            .limit(5)
            .subquery()
        )
        branches.append(select(latest))
    rows = union_all(*branches).subquery()
    grouped: dict[int, list[Any]] = {}
    for row in db.execute(select(rows).order_by(rows.c.date.desc(), rows.c.id.desc())):
        grouped.setdefault(row.company_id, []).append(row)
    return grouped


def _screens(
    db: Session, ids: list[int]
) -> tuple[dict[int, list[str]], dict[int, dict[str, str]]]:
    """Nombres y último match de screens activos por empresa en UNA
    consulta (antes: presencia en lote + 2 consultas por empresa
    presente). Mismo orden de filas que la lectura individual: sin
    ORDER BY en ninguna de las dos. La fecha viaja en la misma consulta
    para que la cita del screener no quede sin fecha en lote."""
    rows = db.execute(
        select(
            SavedScreenMatch.company_id,
            SavedScreen.name,
            SavedScreenMatch.last_matched_at,
        )
        .join(SavedScreen, SavedScreen.id == SavedScreenMatch.saved_screen_id)
        .where(
            SavedScreenMatch.company_id.in_(ids),
            SavedScreenMatch.active.is_(True),
            *tenant_filters(db, SavedScreenMatch),
            *tenant_filters(db, SavedScreen),
        )
    )
    grouped: dict[int, list[str]] = {}
    dates: dict[int, dict[str, str]] = {}
    for company_id, name, last_matched_at in rows:
        grouped.setdefault(int(company_id), []).append(str(name))
        if last_matched_at is not None:
            day = str(last_matched_at)[:10]
            per_name = dates.setdefault(int(company_id), {})
            if day > per_name.get(str(name), ""):
                per_name[str(name)] = day
    return grouped, dates


def _alerts(
    db: Session, ids: list[int]
) -> tuple[dict[int, list[str]], dict[int, dict[str, str]]]:
    """Etiquetas y último disparo de alertas de entrada por empresa en
    UNA consulta, con la misma etiqueta que construía build_inputs fila
    a fila."""
    rows = db.execute(
        select(
            ResearchAlert.company_id,
            ResearchAlert.id,
            ResearchAlert.title,
            ResearchAlert.last_triggered_at,
            ResearchAlert.created_at,
        )
        .where(
            ResearchAlert.company_id.in_(ids),
            ResearchAlert.status.in_(ENTRY_STATUSES),
            *tenant_filters(db, ResearchAlert),
        )
    )
    grouped: dict[int, list[str]] = {}
    dates: dict[int, dict[str, str]] = {}
    for company_id, alert_id, title, last_triggered_at, created_at in rows:
        label = str(title or f"alerta {alert_id}")
        grouped.setdefault(int(company_id), []).append(label)
        fired = last_triggered_at or created_at
        if fired is not None:
            day = str(fired)[:10]
            per_label = dates.setdefault(int(company_id), {})
            if day > per_label.get(label, ""):
                per_label[label] = day
    return grouped, dates


def _earnings(db: Session, tickers: list[str], today: date) -> dict[str, list[dict[str, str]]]:
    """Earnings de la ventana por ticker en UNA consulta, ya en la forma
    que build_inputs pasaba a build_catalysts."""
    rows = db.execute(
        select(EarningsDate.ticker, EarningsDate.event_date, EarningsDate.session).where(
            EarningsDate.ticker.in_(tickers),
            EarningsDate.event_date.between(today, today + timedelta(days=90)),
        )
    )
    grouped: dict[str, list[dict[str, str]]] = {}
    for ticker, event_date, session in rows:
        grouped.setdefault(str(ticker), []).append(
            {
                "symbol": str(ticker),
                "date": event_date.isoformat(),
                "time": session or "time-not-supplied",
            }
        )
    return grouped


def batch_reads(db: Session, ids: list[int], tickers: list[str]) -> dict[str, Any]:
    """Clave ausente = precálculo fallido: build_inputs conserva su consulta individual."""
    if not 2 <= len(ids) <= 60 or session_tenant_id(db) is None:
        return {}
    today = date.today()
    # Pares (valor, fechas) de una misma consulta: las fechas de cita no
    # añaden consultas al lote (presupuesto de consultas intacto).
    paired = {
        ("insider_counts", "insider_periods"): lambda: _insider_counts_and_periods(db, tickers),
        ("screen_matches", "screen_match_dates"): lambda: _screens(db, ids),
        ("entry_alerts", "entry_alert_dates"): lambda: _alerts(db, ids),
    }
    sources = {
        "latest_theses": lambda: _theses(db, ids),
        "latest_news": lambda: _news(db, ids),
        "earnings_by_ticker": lambda: _earnings(db, tickers, today),
    }
    out: dict[str, Any] = {}
    for name, read in sources.items():
        try:
            out[name] = read()
        except Exception:  # noqa: BLE001 - igual que las demás fuentes de recommend_for_companies
            logger.warning("recommendations lote: lectura %s no disponible", name, exc_info=True)
    for (value_name, dates_name), read in paired.items():
        try:
            out[value_name], out[dates_name] = read()
        except Exception:  # noqa: BLE001 - igual que las demás fuentes de recommend_for_companies
            logger.warning("recommendations lote: lectura %s no disponible", value_name, exc_info=True)
    return out

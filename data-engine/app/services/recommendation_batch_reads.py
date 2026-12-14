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


def insider_counts(db: Session, tickers: list[str]) -> dict[str, tuple[int, int]]:
    """Una clave si hay filas, incluso si son todas derivadas (0/0 no es ausencia)."""
    form = InsiderTransaction

    def count_code(code: str):
        matched = form.is_derivative.is_not(True) & (func.upper(form.acquired_disposed) == code)
        return func.sum(case((matched, 1), else_=0))

    query = (
        select(form.issuer_ticker, count_code("A"), count_code("D"))
        .where(form.issuer_ticker.in_(tickers), *tenant_filters(db, form))
        .group_by(form.issuer_ticker)
    )
    return {
        ticker: (int(buys), int(sells)) for ticker, buys, sells in db.execute(query) if ticker is not None
    }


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


def _screens(db: Session, ids: list[int]) -> dict[int, list[str]]:
    """Nombres de screens activos por empresa en UNA consulta (antes:
    presencia en lote + 2 consultas por empresa presente). Mismo orden de
    filas que la lectura individual: sin ORDER BY en ninguna de las dos."""
    rows = db.execute(
        select(SavedScreenMatch.company_id, SavedScreen.name)
        .join(SavedScreen, SavedScreen.id == SavedScreenMatch.saved_screen_id)
        .where(
            SavedScreenMatch.company_id.in_(ids),
            SavedScreenMatch.active.is_(True),
            *tenant_filters(db, SavedScreenMatch),
            *tenant_filters(db, SavedScreen),
        )
    )
    grouped: dict[int, list[str]] = {}
    for company_id, name in rows:
        grouped.setdefault(int(company_id), []).append(str(name))
    return grouped


def _alerts(db: Session, ids: list[int]) -> dict[int, list[str]]:
    """Etiquetas de alertas de entrada por empresa en UNA consulta, con la
    misma etiqueta que construía build_inputs fila a fila."""
    rows = db.execute(
        select(ResearchAlert.company_id, ResearchAlert.id, ResearchAlert.title)
        .where(
            ResearchAlert.company_id.in_(ids),
            ResearchAlert.status.in_(ENTRY_STATUSES),
            *tenant_filters(db, ResearchAlert),
        )
    )
    grouped: dict[int, list[str]] = {}
    for company_id, alert_id, title in rows:
        grouped.setdefault(int(company_id), []).append(str(title or f"alerta {alert_id}"))
    return grouped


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
    sources = {
        "latest_theses": lambda: _theses(db, ids),
        "latest_news": lambda: _news(db, ids),
        "insider_counts": lambda: insider_counts(db, tickers),
        "screen_matches": lambda: _screens(db, ids),
        "entry_alerts": lambda: _alerts(db, ids),
        "earnings_by_ticker": lambda: _earnings(db, tickers, today),
    }
    out: dict[str, Any] = {}
    for name, read in sources.items():
        try:
            out[name] = read()
        except Exception:  # noqa: BLE001 - igual que las demás fuentes de recommend_for_companies
            logger.warning("recommendations lote: lectura %s no disponible", name, exc_info=True)
    return out

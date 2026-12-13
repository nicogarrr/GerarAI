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


def batch_reads(db: Session, ids: list[int], tickers: list[str]) -> dict[str, Any]:
    """Clave ausente = precálculo fallido: build_inputs conserva su consulta individual."""
    if not 2 <= len(ids) <= 60 or session_tenant_id(db) is None:
        return {}
    today = date.today()
    # Fuentes de cardinalidad no acotada: preguntar solo en qué emisores hay
    # filas y conservar para ellos la lectura original, sin alterar su orden.
    sources = {
        "latest_theses": lambda: _theses(db, ids),
        "latest_news": lambda: _news(db, ids),
        "insider_counts": lambda: insider_counts(db, tickers),
        "with_screens": lambda: set(
            db.scalars(
                select(SavedScreenMatch.company_id)
                .distinct()
                .where(
                    SavedScreenMatch.company_id.in_(ids),
                    SavedScreenMatch.active.is_(True),
                    *tenant_filters(db, SavedScreenMatch),
                )
            )
        ),
        "with_alerts": lambda: set(
            db.scalars(
                select(ResearchAlert.company_id)
                .distinct()
                .where(
                    ResearchAlert.company_id.in_(ids),
                    ResearchAlert.status.in_(ENTRY_STATUSES),
                    *tenant_filters(db, ResearchAlert),
                )
            )
        ),
        "with_earnings": lambda: set(
            db.scalars(
                select(EarningsDate.ticker)
                .distinct()
                .where(
                    EarningsDate.ticker.in_(tickers),
                    EarningsDate.event_date.between(today, today + timedelta(days=90)),
                )
            )
        ),
    }
    out: dict[str, Any] = {}
    for name, read in sources.items():
        try:
            out[name] = read()
        except Exception:  # noqa: BLE001 - igual que las demás fuentes de recommend_for_companies
            logger.warning("recommendations lote: lectura %s no disponible", name, exc_info=True)
    return out

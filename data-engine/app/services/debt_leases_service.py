"""Deuda neta con y sin arrendamientos operativos, del MISMO cierre y con fuente.

Veracidad: solo hechos FY reportados (SEC/ESEF/CNMV) en USD con fuente https. Todas
las partidas de una cifra deben ser del mismo cierre; si la deuda o la caja faltan en
el ultimo cierre que tiene deuda, no se mezcla con otro cierre: ``SIN_DATOS``. El
pasivo por arrendamiento operativo se suma aparte y solo si el emisor lo declara en ese
cierre; sin el, no hay cifra "con arrendamientos" (no se supone cero). El detalle de
cada partida lleva su URL y fecha de presentacion.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.tenancy import tenant_filters
from app.models import Company, Document, FinancialFact

METRICS = ("total_debt", "cash_and_equivalents", "short_term_investments", "operating_lease_liabilities")
OFFICIAL_SOURCES = {"SEC", "ESEF", "CNMV"}


def _https_url(value: str | None) -> str | None:
    try:
        parsed = urlsplit(value or "")
    except ValueError:
        return None
    return value if parsed.scheme == "https" and parsed.hostname else None


def _evidence(fact: FinancialFact, url: str) -> dict[str, Any]:
    return {
        "value": float(fact.value),
        "fact_id": fact.id,
        "source": fact.source_type,
        "source_url": url,
        "reported_on": fact.filed.isoformat() if fact.filed else None,
    }


def build_debt_leases(db: Session, company: Company, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    rows = db.scalars(
        select(FinancialFact)
        .options(selectinload(FinancialFact.source).load_only(Document.source_url))
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_(METRICS),
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.id.desc())
    ).all()
    by_close: dict[str, dict[str, dict[str, Any]]] = {}
    for fact in rows:
        url = _https_url(fact.source.source_url) if fact.source is not None else None
        if (
            url is None
            or not fact.is_reported
            or fact.source_type not in OFFICIAL_SOURCES
            or fact.unit != "USD"
            or fact.fiscal_quarter != "FY"
            or not fact.period.endswith(":FY")
            or not fact.value.is_finite()
        ):
            continue
        try:
            end = date.fromisoformat(fact.period.split(":")[0])
        except ValueError:
            continue
        if end > today:
            continue
        by_close.setdefault(end.isoformat(), {}).setdefault(fact.metric, _evidence(fact, url))
    base = {"ticker": company.ticker, "as_of": today.isoformat(), "unit": "USD"}
    closes = sorted((c for c, m in by_close.items() if "total_debt" in m), reverse=True)
    if not closes:
        return {**base, "status": "SIN_DATOS", "date": None, "parts": {}, "reason": "sin_deuda_total"}
    close = closes[0]
    parts = by_close[close]
    if "cash_and_equivalents" not in parts:
        return {
            **base,
            "status": "SIN_DATOS",
            "date": close,
            "parts": parts,
            "reason": "sin_caja_del_mismo_cierre",
        }
    gross = parts["total_debt"]["value"]
    liquid = parts["cash_and_equivalents"]["value"] + (
        parts["short_term_investments"]["value"] if "short_term_investments" in parts else 0.0
    )
    net_ex = gross - liquid
    lease = parts.get("operating_lease_liabilities")
    return {
        **base,
        "status": "OFICIAL",
        "date": close,
        "parts": parts,
        "net_debt_ex_operating_leases": net_ex,
        "operating_lease_liabilities": lease["value"] if lease else None,
        "net_debt_with_operating_leases": net_ex + lease["value"] if lease else None,
        "operating_leases_may_be_partial": True if lease else None,
        "short_term_investments_included": "short_term_investments" in parts,
        "reason": None,
        "note": (
            "Deuda total (tal como la declara el emisor) menos caja y, si las declara en el "
            "mismo cierre, inversiones a corto. Los arrendamientos operativos se suman aparte; "
            "sin dato declarado no se supone cero. El pasivo de arrendamiento puede ser parcial: la ingesta no "
            "distingue si el emisor declaro solo la parte no corriente."
        ),
    }

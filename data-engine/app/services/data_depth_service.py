"""Profundidad real de datos por empresa: lo MEDIDO, nunca una promesa.

Para una empresa devuelve cuantos ejercicios anuales, dias de precio y
transcripciones hay guardados, con el primer y ultimo dato. Lo que no hay es
``n/d`` con el motivo verdadero; nunca se rellena ni se compara con otra
herramienta. Los hechos financieros siguen la regla compartida de aislamiento
(filas propias del tenant, o las publicas de un unico donante).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, FinancialFact, MarketPrice
from app.models.entities import Transcript
from app.services.shared_public_fundamentals import shared_public_facts

_ANNUAL = ("FY", "ANNUAL")
_TRANSCRIPT_ND = (
    "Sin transcripciones guardadas. Solo existe importacion manual; "
    "la ingesta automatica no esta implementada."
)


def _is_annual(period: str | None) -> bool:
    text = (period or "").upper()
    return text in _ANNUAL or text.endswith(tuple(f":{s}" for s in _ANNUAL))


def _financials(db: Session, company_id: int) -> dict[str, Any]:
    own = db.execute(
        select(FinancialFact.fiscal_year, FinancialFact.period).where(
            FinancialFact.company_id == company_id,
            FinancialFact.fiscal_year.is_not(None),
            or_(
                FinancialFact.period.in_(_ANNUAL),
                FinancialFact.period.like("%:FY"),
                FinancialFact.period.like("%:ANNUAL"),
            ),
            *tenant_filters(db, FinancialFact),
        )
    ).all()
    pairs = [(row[0], row[1]) for row in own]
    if not pairs:
        donor = shared_public_facts(
            db, company_id, extra_where=(FinancialFact.fiscal_year.is_not(None),)
        )
        pairs = [(f.fiscal_year, f.period) for f in donor]
    years = sorted({year for year, period in pairs if year is not None and _is_annual(period)})
    if not years:
        return {
            "status": "n/d",
            "fiscal_years": 0,
            "first_fiscal_year": None,
            "last_fiscal_year": None,
            "note": "Sin ejercicios anuales guardados para esta empresa.",
        }
    return {
        "status": "ok",
        "fiscal_years": len(years),
        "first_fiscal_year": years[0],
        "last_fiscal_year": years[-1],
        "note": "Ejercicios anuales con dato guardado; los huecos entre medias no se rellenan.",
    }


def _prices(db: Session, company_id: int) -> dict[str, Any]:
    days, first, last = db.execute(
        select(func.count(MarketPrice.id), func.min(MarketPrice.date), func.max(MarketPrice.date)).where(
            MarketPrice.company_id == company_id, MarketPrice.close > 0
        )
    ).one()
    if not days:
        return {
            "status": "n/d",
            "days": 0,
            "first_date": None,
            "last_date": None,
            "note": "Sin precios guardados para esta empresa.",
        }
    return {
        "status": "ok",
        "days": int(days),
        "first_date": _iso(first),
        "last_date": _iso(last),
        "note": "Sesiones con cierre guardado; no implica serie continua.",
    }


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _transcripts(db: Session, company_id: int) -> dict[str, Any]:
    count = db.scalar(
        select(func.count(Transcript.id)).where(
            Transcript.company_id == company_id, *tenant_filters(db, Transcript)
        )
    )
    if not count:
        return {"status": "n/d", "count": 0, "note": _TRANSCRIPT_ND}
    return {
        "status": "ok",
        "count": int(count),
        "note": "Transcripciones importadas manualmente; no hay ingesta automatica.",
    }


def data_depth(db: Session, company: Company) -> dict[str, Any]:
    return {
        "ticker": company.ticker,
        "financials": _financials(db, company.id),
        "prices": _prices(db, company.id),
        "transcripts": _transcripts(db, company.id),
    }

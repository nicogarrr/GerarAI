"""Contexto de foso/TAM inferido desde datos reales, etiquetado INFERIDO.

Auditoría 2026-12-14: en una megacap (NVDA) el foso salía «no
evaluable» y el TAM sin evaluar, aunque la empresa reporta ingresos,
márgenes y rentabilidad que sí dicen algo de escala y ventaja. La
puntuación de foso sigue exigiendo evidencia primaria en claims (eso
no cambia: sin evidencia no hay score). Lo que se añade es un contexto
inferido y etiquetado como tal, calculado solo de facts reportados:

- escala: ingresos del último ejercicio (y si es megacap por ventas),
- márgenes operativo/neto y ROE del mismo ejercicio,
- TAM: no se inventa una cifra de mercado. Los ingresos propios son
  una cota inferior del mercado servido (la empresa vende dentro de
  él), así que se declara «TAM ≥ ingresos» como inferencia y el TAM
  propiamente dicho queda N/D con motivo hasta tener fuente de mercado.

Cada cifra lleva fact_id, ejercicio y fuente para poder auditarla.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, FinancialFact

#: Ingresos anuales a partir de los cuales la escala por sí sola es un
#: dato de foso a declarar (megacap por ventas, no por cotización).
MEGACAP_REVENUE = 50_000_000_000

_METRICS = ("revenue", "operating_income", "net_income", "total_equity", "gross_profit")
_NOT_SOURCES = ("seed", "manual", "test", "dummy", "placeholder")


def _latest_annual(db: Session, company: Company) -> dict[str, FinancialFact]:
    stmt = (
        select(FinancialFact)
        .where(
            *tenant_filters(db, FinancialFact),
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_(_METRICS),
            FinancialFact.is_reported.is_(True),
            FinancialFact.source_type.not_in(_NOT_SOURCES),
        )
        .order_by(
            FinancialFact.fiscal_year.desc(),
            FinancialFact.filed.is_(None),
            FinancialFact.filed.desc(),
            FinancialFact.id.desc(),
        )
    )
    latest: dict[str, FinancialFact] = {}
    for fact in db.scalars(stmt).all():
        if fact.fiscal_year is None or not fact.value.is_finite():
            continue
        quarter = (fact.fiscal_quarter or "").upper()
        if quarter not in {"", "FY", "ANNUAL"}:
            continue
        latest.setdefault(fact.metric, fact)
    return latest


def _entry(fact: FinancialFact | None) -> dict[str, Any] | None:
    if fact is None:
        return None
    return {
        "value": float(fact.value),
        "unit": fact.unit,
        "fiscal_year": fact.fiscal_year,
        "fact_id": fact.id,
        "source_type": fact.source_type,
    }


def moat_inferred_context(db: Session, company: Company) -> dict[str, Any]:
    """Contexto inferido (nunca score) desde facts reportados."""
    facts = _latest_annual(db, company)
    revenue = facts.get("revenue")
    revenue_value = float(revenue.value) if revenue is not None else None
    year = revenue.fiscal_year if revenue is not None else None

    def same_year_ratio(metric: str, denominator: str) -> float | None:
        num, den = facts.get(metric), facts.get(denominator)
        if num is None or den is None or float(den.value) == 0:
            return None
        # Solo ratios del mismo ejercicio: mezclar años fabrica márgenes.
        if num.fiscal_year != den.fiscal_year:
            return None
        return float(num.value) / float(den.value)

    signals: list[dict[str, Any]] = []
    if revenue_value is not None and revenue_value >= MEGACAP_REVENUE:
        signals.append(
            {
                "key": "scale_megacap_revenue",
                "label_es": "Escala megacap por ingresos reportados",
                "provenance": "INFERIDO",
                "basis": "revenue",
            }
        )
    operating_margin = same_year_ratio("operating_income", "revenue")
    if operating_margin is not None and operating_margin >= 0.20:
        signals.append(
            {
                "key": "high_operating_margin",
                "label_es": "Margen operativo alto en el último ejercicio",
                "provenance": "INFERIDO",
                "basis": "operating_income/revenue",
            }
        )
    roe = same_year_ratio("net_income", "total_equity")
    if roe is not None and roe >= 0.15:
        signals.append(
            {
                "key": "high_roe",
                "label_es": "ROE alto en el último ejercicio",
                "provenance": "INFERIDO",
                "basis": "net_income/total_equity",
            }
        )

    return {
        "provenance": "INFERIDO",
        "note_es": (
            "Contexto inferido de datos reportados; no es la puntuación "
            "de foso, que sigue exigiendo evidencia de fuente primaria."
        ),
        "fiscal_year": year,
        "revenue": _entry(revenue),
        "is_megacap_by_revenue": (
            revenue_value is not None and revenue_value >= MEGACAP_REVENUE
        ),
        "operating_margin": operating_margin,
        "net_margin": same_year_ratio("net_income", "revenue"),
        "gross_margin": same_year_ratio("gross_profit", "revenue"),
        "roe": roe,
        "signals": signals,
        "tam": {
            "status": "lower_bound_only" if revenue_value is not None else "sin_datos",
            "value": None,
            "lower_bound": revenue_value,
            "lower_bound_basis_es": (
                "Los ingresos propios son una cota inferior del mercado "
                "servido (TAM ≥ ingresos); el TAM no se estima sin una "
                "fuente de mercado."
                if revenue_value is not None
                else "Sin ingresos reportados no hay ni cota inferior del TAM."
            ),
            "provenance": "INFERIDO",
        },
    }

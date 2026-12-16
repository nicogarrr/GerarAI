"""Modelo sectorial de bancos: qué métricas mandan y cuáles no aplican.

Auditoría 2026-12-14 (SAN): un banco se juzgaba con margen bruto y
OCF/FCF negativos como red flags — en un banco el flujo operativo se
mueve con depósitos y cartera de crédito, y no hay «beneficio bruto»
industrial —, la tesis decía que no faltaban capas faltando el CET1 y
los comparables salían vacíos porque pedían métricas industriales.

Este módulo es la única fuente de esa decisión sectorial para red
flags, comparables y completitud de tesis: detección (reusa el marco
de empresa, que ya coincide con el motor de valoración), métricas
núcleo bancarias y métricas industriales que no aplican a un banco.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from app.services.claim_drift import NOT_SOURCE_TYPES

if TYPE_CHECKING:
    from app.models import FinancialFact

#: Métricas núcleo de un banco: sin ellas el análisis NO está completo
#: y hay que decirlo (N/D con motivo), nunca darlo por cerrado.
BANK_CORE_METRICS: tuple[tuple[str, str], ...] = (
    ("cet1_ratio", "ratio CET1"),
    ("nonperforming_loan_ratio", "ratio de morosidad (NPL)"),
    ("return_on_tangible_equity", "ROTE"),
    ("net_interest_margin", "margen de intereses"),
    ("efficiency_ratio", "ratio de eficiencia"),
    ("tangible_book_value", "valor tangible en libros"),
)

BANK_CORE_LABELS_EN = {
    "cet1_ratio": "CET1 ratio",
    "nonperforming_loan_ratio": "non-performing loan ratio (NPL)",
    "return_on_tangible_equity": "ROTE",
    "net_interest_margin": "net interest margin (NIM)",
    "efficiency_ratio": "efficiency ratio",
    "tangible_book_value": "tangible book value",
}

# Ingestas antiguas pueden tener fiscal_quarter nulo aunque el periodo
# identifique un trimestre (Q12024, 2024-06-30:Q2, 2024Q3).
_INTERIM_PERIOD = re.compile(r"Q[1-4]|[1-4]Q|H[12]|TTM|YTD", re.IGNORECASE)


def bank_evidence_date(stamp: datetime) -> date:
    """Las fechas sin zona de SQLite representan los sellos UTC del motor."""
    return stamp.astimezone(UTC).date() if stamp.tzinfo is not None else stamp.date()


def reported_bank_annual(fact: FinancialFact, *, as_of: date) -> bool:
    """Misma evidencia anual para la ficha y la cobertura sectorial del informe.

    Un FY sin fecha de publicación sigue siendo admisible (ESEF/legado);
    una reexpresión todavía no publicada no puede desplazar al dato anterior.
    """
    source = (fact.source_type or "").strip().lower()
    if not (
        fact.is_reported
        and source
        and source not in NOT_SOURCE_TYPES
        and fact.value.is_finite()
        and fact.fiscal_year is not None
        and 0 < fact.fiscal_year <= as_of.year
        and (fact.filed is None or fact.filed <= as_of)
        and (fact.fiscal_quarter or "").upper() in {"", "FY", "ANNUAL"}
    ):
        return False
    # No completar retrospectivamente una tesis con una ingesta sin
    # fecha de publicación que ni siquiera existía cuando se redactó.
    if fact.filed is None and fact.created_at is not None and bank_evidence_date(fact.created_at) > as_of:
        return False
    period = (fact.period or "").strip()
    if _INTERIM_PERIOD.search(period):
        return False
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|:)", period):
        try:
            return date.fromisoformat(period[:10]) <= as_of
        except ValueError:
            return False
    return True


#: Flags contables industriales que en un banco no miden lo que dicen:
#: OCF/FCF se mueven con depósitos y crédito, no hay margen bruto
#: industrial y el apalancamiento es el negocio, no una deriva.
BANK_INAPPLICABLE_FLAGS = frozenset(
    {
        "tata_accruals",
        "cash_backing",
        "leverage_drift",
        "gross_margin_index",
        "incremental_roic",
        "beneish_m_score",
        "receivables_inventory_vs_revenue",
    }
)

BANK_INAPPLICABLE_DETAIL = (
    "No aplica a un banco: el flujo operativo se mueve con depósitos y "
    "cartera de crédito y no hay margen bruto industrial; se juzga por "
    "CET1, morosidad, ROTE/ROE, margen de intereses y eficiencia."
)

#: Métricas de comparables para bancos (las que existen en
#: METRIC_DEFINITIONS y miden un banco): rentabilidad sobre capital y
#: activos y margen neto. Margen bruto/FCF/ROIC/deuda-EBITDA de un
#: banco no son comparables con nada: pedírselos vaciaba la tabla.
BANK_PEER_METRICS = ["roe", "roa", "net_margin", "roe_5y", "roa_5y"]


def is_bank_company(company: Any) -> bool:
    """True si el marco de empresa resuelto es el de banco.

    Reusa ``resolve_company_framework`` (la misma regla que enruta al
    motor bancario) para que red flags, comparables, completitud y
    valoración no discrepen sobre qué es un banco. Ante un objeto sin
    los campos del maestro, fail-closed a False: sin clasificación no
    se suprime ningún flag industrial.
    """
    try:
        from app.services.company_framework import resolve_company_framework

        return resolve_company_framework(company).key == "bank"
    except Exception:
        return False

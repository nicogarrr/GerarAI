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

from typing import Any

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

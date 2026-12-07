"""Metodologia SOTP con fuente citable: multiplos EV/ventas por segmento y
descuento de holding (decision del propietario, 7-dic-2026: solo RKLB).

El motor SOTP lee ``segment_{n}_operating_metric``, ``segment_{n}_valuation_multiple``
y ``holding_company_discount`` de ``FinancialFact``. Los segmentos salen del 10-K
(``segment_facts_service``); lo que faltaba era un multiplo y un descuento que
nadie debe inventar. Aqui entran SOLO desde una fuente externa citable, cada
uno con su documento (titulo, URL, version) y marcados como METODOLOGIA: son
una referencia sectorial, no un dato de mercado de la empresa.

Reglas:
- Solo los emisores del registro (``RULES``). No hay carta blanca para otras SOTP.
- Un segmento sin regla (o sin ingresos del 10-K) NO entra y se declara.
- Nada se sobrescribe: un hecho que ya existe para (metrica, periodo, documento)
  se respeta.

KKR queda fuera a proposito: su 10-K no declara un ingreso por segmento
comparable (las medidas de segmento son beneficios: FRE, realized performance
income, strategic holdings operating earnings) y mapear un multiplo EV/ventas
sectorial a ingresos de seguros/gestora seria inventar la base.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, FinancialFact
from app.services.source_documents import get_or_create_source_document

METHODOLOGY_SOURCE_TYPE = "SOTP_METHODOLOGY"
VINTAGE_PERIOD = "2026-01-01:FY"
VINTAGE_YEAR = 2026
VINTAGE_LABEL = "enero de 2026"
METHODOLOGY_CONFIDENCE = Decimal("0.5")

DAMODARAN_URL = "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/psdata.html"
DAMODARAN_NAME = "Damodaran (NYU Stern), Revenue Multiples by Sector (US), datos de enero de 2026"
BERGER_OFEK_URL = "https://doi.org/10.1016/0304-405x(94)00798-6"
BERGER_OFEK_NAME = (
    "Berger y Ofek (1995), Diversification's effect on firm value, "
    "Journal of Financial Economics 37"
)


@dataclass(frozen=True)
class SegmentRule:
    segment: str  # nombre en la metrica segment_<segment>_revenue
    industry: str  # industria de la fuente
    multiple: Decimal  # EV/ventas de la fuente, tal cual
    firms: int  # empresas detras de la cifra


@dataclass(frozen=True)
class DiscountRule:
    value: Decimal
    justification: str


@dataclass(frozen=True)
class IssuerRule:
    segments: tuple[SegmentRule, ...]
    discount: DiscountRule


# Cifras leidas el 7-dic-2026 de la tabla de Damodaran (Aerospace/Defense: 79
# empresas, EV/Sales 3,57) y del resumen de Berger y Ofek (perdida media de
# valor por diversificacion de 13 % a 15 % sobre la suma de partes imputada con
# multiplos de la industria de cada segmento; se usa el extremo bajo, 13 %).
RULES: dict[str, IssuerRule] = {
    "RKLB": IssuerRule(
        segments=(
            SegmentRule("launch", "Aerospace/Defense", Decimal("3.57"), 79),
            SegmentRule("space_systems", "Aerospace/Defense", Decimal("3.57"), 79),
        ),
        discount=DiscountRule(
            Decimal("0.13"),
            "descuento de diversificacion de 13 % a 15 % (extremo bajo) sobre la suma de "
            "partes imputada con multiplos sectoriales, segun Berger y Ofek (1995)",
        ),
    ),
}


@dataclass
class MethodologyResult:
    ticker: str
    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    reason: str | None = None
    period: str | None = None


def _revenue_by_year(db: Session, company: Company, segment: str) -> dict[int, FinancialFact]:
    rows = db.scalars(
        select(FinancialFact)
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == f"segment_{segment}_revenue",
            FinancialFact.fiscal_year.is_not(None),
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.fiscal_year.desc(), FinancialFact.id.desc())
    ).all()
    out: dict[int, FinancialFact] = {}
    for row in rows:
        out.setdefault(int(row.fiscal_year), row)
    return out


def _exists(db: Session, company: Company, metric: str, period: str, source_id: int) -> bool:
    return (
        db.scalar(
            select(FinancialFact.id).where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric == metric,
                FinancialFact.period == period,
                FinancialFact.source_id == source_id,
                *tenant_filters(db, FinancialFact),
            )
        )
        is not None
    )


def _has_other_source(db: Session, company: Company, metric: str) -> bool:
    """¿Hay ya un hecho de esta metrica de otra fuente (manual, ingerido, revisado)?

    La metodologia solo rellena huecos: un hecho nuevo con ejercicio 2026 y
    created_at reciente taparia en el motor ("ultimo hecho por metrica") el dato
    previo de otra fuente, aunque tenga otro documento y otro periodo.
    """
    return (
        db.scalar(
            select(FinancialFact.id)
            .where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric == metric,
                FinancialFact.source_type != METHODOLOGY_SOURCE_TYPE,
                *tenant_filters(db, FinancialFact),
            )
            .limit(1)
        )
        is not None
    )


def apply_sotp_methodology(db: Session, company: Company) -> MethodologyResult:
    """Escribe operating metric + multiplo por segmento y el descuento de holding."""
    ticker = (company.ticker or "").strip().upper()
    rule = RULES.get(ticker)
    result = MethodologyResult(ticker)
    if rule is None:
        result.reason = "emisor sin metodologia aprobada"
        return result

    revenues = {seg.segment: _revenue_by_year(db, company, seg.segment) for seg in rule.segments}
    for seg in rule.segments:
        if not revenues[seg.segment]:
            result.skipped.append(f"{seg.segment}: sin ingresos del 10-K")
    covered = [seg for seg in rule.segments if revenues[seg.segment]]
    if not covered:
        result.reason = "sin ingresos por segmento"
        return result
    # Un NAV no mezcla ejercicios: solo el ultimo ejercicio comun a todos los segmentos.
    common = set.intersection(*(set(revenues[seg.segment]) for seg in covered))
    if not common:
        result.reason = "los segmentos no comparten ejercicio"
        return result
    year = max(common)
    result.period = revenues[covered[0].segment][year].period

    multiples_doc = get_or_create_source_document(
        db,
        company,
        title=f"Metodologia SOTP - multiplos EV/ventas - {ticker} - Damodaran ene-2026",
        source_type=METHODOLOGY_SOURCE_TYPE,
        source_url=DAMODARAN_URL,
        metadata={
            "methodology": True,
            "source_name": DAMODARAN_NAME,
            "source_url": DAMODARAN_URL,
            "vintage": VINTAGE_LABEL,
            "note": "referencia sectorial de empresas cotizadas de EE. UU., no dato de mercado propio",
        },
    )
    discount_doc = get_or_create_source_document(
        db,
        company,
        title=f"Metodologia SOTP - descuento de holding - {ticker} - Berger y Ofek 1995",
        source_type=METHODOLOGY_SOURCE_TYPE,
        source_url=BERGER_OFEK_URL,
        metadata={
            "methodology": True,
            "source_name": BERGER_OFEK_NAME,
            "source_url": BERGER_OFEK_URL,
            "justification": rule.discount.justification,
            "note": "estimacion academica de un descuento medio, no dato de mercado propio",
        },
    )

    def add(metric, value, unit, doc, period, fiscal_year, confidence, filed):
        if _has_other_source(db, company, metric):
            result.skipped.append(f"{metric}: ya hay un dato de otra fuente")
            return
        if _exists(db, company, metric, period, doc.id):
            result.skipped.append(f"{metric}: ya existe")
            return
        db.add(
            FinancialFact(
                company_id=company.id,
                metric=metric,
                value=value,
                unit=unit,
                period=period,
                fiscal_year=fiscal_year,
                fiscal_quarter="FY",
                source_id=doc.id,
                source_type=METHODOLOGY_SOURCE_TYPE,
                is_reported=False,
                confidence=confidence,
                filed=filed,
            )
        )
        result.written.append(metric)

    vintage_filed = date(VINTAGE_YEAR, 1, 31)
    for seg in covered:
        revenue = revenues[seg.segment][year]
        add(
            f"segment_{seg.segment}_operating_metric",
            revenue.value,
            revenue.unit,
            multiples_doc,
            revenue.period,
            year,
            revenue.confidence if revenue.confidence is not None else METHODOLOGY_CONFIDENCE,
            revenue.filed,
        )
        add(
            f"segment_{seg.segment}_valuation_multiple",
            seg.multiple,
            "x",
            multiples_doc,
            VINTAGE_PERIOD,
            VINTAGE_YEAR,
            METHODOLOGY_CONFIDENCE,
            vintage_filed,
        )
    add(
        "holding_company_discount",
        rule.discount.value,
        "decimal",
        discount_doc,
        VINTAGE_PERIOD,
        VINTAGE_YEAR,
        METHODOLOGY_CONFIDENCE,
        vintage_filed,
    )
    db.flush()
    return result

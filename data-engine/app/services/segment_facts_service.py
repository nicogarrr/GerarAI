"""Hechos por segmento del 10-K (ingresos, coste de ingresos, beneficio bruto).

La API companyfacts de la SEC excluye los hechos con dimensiones, asi que los
segmentos reportables (RKLB: Launch Services y Space Systems) nunca llegan por
la ingesta estandar. Este servicio lee la instancia XBRL del ultimo 10-K con el
mismo conector que ``class_filer_eps_service`` y guarda, por segmento:

    segment_<segmento>_revenue / _cost_of_revenue / _gross_profit

Reglas de veracidad:
- Solo lo que el emisor declara con el eje ``StatementBusinessSegmentsAxis`` y
  un unico miembro (un hecho con otra dimension mas no es el total del segmento).
- Nada derivado: si el 10-K no publica EBITDA ajustado por segmento, no existe
  ``segment_*_adjusted_ebitda``. El beneficio bruto es el declarado, no restado.
- NO escribe ``segment_*_operating_metric`` ni multiplos: el contrato del SOTP
  espera a que el propietario fije la metodologia (metrica y multiplo).
- Si la suma de ingresos por segmento no cuadra con el ingreso consolidado SEC
  ya guardado del mismo ejercicio (>0,5 %), no se escribe ese ejercicio.
- Idempotente: un hecho existente (misma metrica y periodo) no se toca.
"""

from __future__ import annotations

import io
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, FinancialFact
from app.services.class_filer_eps_service import (
    _fetch_bytes,
    _fetch_json,
    _latest_10k_instance_url,
)
from app.services.connectors.sec_xbrl_instance import (
    SEGMENT_MONEY_TAGS,
    parse_instance_dimensioned_facts,
)
from app.services.source_documents import get_or_create_source_document

SEGMENT_AXIS = "StatementBusinessSegmentsAxis"

#: Miembro (nombre local) -> nombre del segmento en la metrica. Revisado a mano
#: contra el 10-K FY2025 de RKLB (accn 0001819994-26-000013).
SEGMENT_MEMBERS: dict[str, dict[str, str]] = {
    "RKLB": {"LaunchServicesMember": "launch", "SpaceSystemsMember": "space_systems"},
}

METRIC_BY_TAG: dict[str, str] = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
    "CostOfRevenue": "cost_of_revenue",
    "GrossProfit": "gross_profit",
}

#: Tolerancia entre la suma de segmentos y el ingreso consolidado ya guardado.
RECONCILE_TOLERANCE = Decimal("0.005")


@dataclass(frozen=True)
class SegmentFactsResult:
    ticker: str
    facts_written: int
    periods: tuple[str, ...]
    skipped_reason: str | None = None
    skipped_periods: tuple[str, ...] = ()


def _local(name: str) -> str:
    return name.split(":")[-1]


def backfill_segment_facts(
    db: Session,
    company: Company,
    *,
    cik: str,
    fetch_json: Callable[[str], dict] = _fetch_json,
    fetch_bytes: Callable[[str], bytes] = _fetch_bytes,
) -> SegmentFactsResult:
    """Escribe los hechos por segmento del ultimo 10-K de un emisor revisado."""
    ticker = company.ticker.upper()
    members = SEGMENT_MEMBERS.get(ticker)
    if members is None:
        return SegmentFactsResult(ticker, 0, (), skipped_reason="emisor sin segmentos revisados")
    url = _latest_10k_instance_url(cik, fetch_json)
    if url is None:
        return SegmentFactsResult(ticker, 0, (), skipped_reason="sin instancia 10-K")
    parsed = parse_instance_dimensioned_facts(
        io.BytesIO(fetch_bytes(url)), extra_tags=frozenset(SEGMENT_MONEY_TAGS)
    )
    # (periodo, segmento, metrica) -> valores distintos declarados
    found: dict[tuple[str, str, str], set[Decimal]] = defaultdict(set)
    for fact in parsed:
        if fact.tag not in METRIC_BY_TAG or fact.end is None or len(fact.members) != 1:
            continue
        axis, member = fact.members[0]
        segment = members.get(_local(member))
        if segment is None or _local(axis) != SEGMENT_AXIS:
            continue
        found[(f"{fact.end.isoformat()}:FY", segment, METRIC_BY_TAG[fact.tag])].add(fact.value)
    if not found:
        return SegmentFactsResult(ticker, 0, (), skipped_reason="sin hechos de segmento")

    # Un valor contradictorio para la misma clave no se adivina: se descarta.
    values = {key: next(iter(vals)) for key, vals in found.items() if len(vals) == 1}
    skipped: set[str] = {key[0] for key, vals in found.items() if len(vals) > 1}

    accession = url.rstrip("/").split("/")[-2]
    accession_dashed = (
        f"{accession[:10]}-{accession[10:12]}-{accession[12:]}" if len(accession) == 18 else None
    )
    document = get_or_create_source_document(
        db,
        company,
        title=f"SEC XBRL instance (segment facts) - {ticker}",
        source_type="SEC",
        source_url=url,
        metadata={"provider": "SEC", "xbrl_instance": True},
    )
    periods = sorted({key[0] for key in values} - skipped)
    written_periods: list[str] = []
    written = 0
    for period in periods:
        revenues = [v for (p, _seg, metric), v in values.items() if p == period and metric == "revenue"]
        consolidated = db.scalar(
            select(FinancialFact.value)
            .where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric == "revenue",
                FinancialFact.period == period,
                FinancialFact.source_type == "SEC",
                *tenant_filters(db, FinancialFact),
            )
            .limit(1)
        )
        if consolidated is not None and revenues:
            gap = abs(sum(revenues) - consolidated)
            if gap > abs(consolidated) * RECONCILE_TOLERANCE:
                skipped.add(period)
                continue
        for (p, segment, metric), value in sorted(values.items()):
            if p != period:
                continue
            name = f"segment_{segment}_{metric}"
            exists = db.scalar(
                select(FinancialFact.id).where(
                    FinancialFact.company_id == company.id,
                    FinancialFact.metric == name,
                    FinancialFact.period == period,
                    *tenant_filters(db, FinancialFact),
                )
            )
            if exists:
                continue
            db.add(
                FinancialFact(
                    company_id=company.id,
                    metric=name,
                    value=value,
                    unit="USD",
                    period=period,
                    fiscal_year=int(period[:4]),
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="SEC",
                    is_reported=True,
                    confidence=Decimal("0.95"),
                    accession_number=accession_dashed,
                )
            )
            written += 1
            if period not in written_periods:
                written_periods.append(period)
    document.metadata_ = {
        **(document.metadata_ or {}),
        "segment_axis": f"us-gaap:{SEGMENT_AXIS}",
        "segment_members": sorted(members),
        "instance_url": url,
    }
    db.flush()
    return SegmentFactsResult(ticker, written, tuple(written_periods), skipped_periods=tuple(sorted(skipped)))

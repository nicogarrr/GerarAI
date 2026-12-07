"""Hechos por segmento, geografia y producto del 10-K (ingresos y, por segmento, coste y beneficio bruto).

La API companyfacts de la SEC excluye los hechos con dimensiones, asi que los
desgloses nunca llegan por la ingesta estandar. Este servicio lee la instancia
XBRL del ultimo 10-K con el mismo conector que ``class_filer_eps_service`` y
guarda, por eje:

    segment_<miembro>_revenue / _cost_of_revenue / _gross_profit   (StatementBusinessSegmentsAxis)
    geo_<miembro>_revenue                                         (StatementGeographicalAxis)
    product_<miembro>_revenue                                     (ProductOrServiceAxis)

Reglas de veracidad:
- Solo lo que el emisor declara con el eje y un unico miembro (un hecho con otra
  dimension mas no es el total del miembro). Unica excepcion: el miembro
  OperatingSegmentsMember del eje ConsolidationItems junto a un segmento, que es
  como muchos emisores (AAPL) declaran sus segmentos.
- Ingresos con cualquiera de los tres tags habituales (RevenueFromContract...,
  Revenues, SalesRevenueNet); un valor contradictorio para la misma clave se
  descarta.
- RECONCILIACION: la suma de ingresos de un eje y ejercicio debe cuadrar con el
  ingreso consolidado SEC ya guardado del mismo ejercicio (tolerancia 0,5 %).
  Si no cuadra, o no hay consolidado con el que comprobar, no se escribe ese eje
  y ejercicio y se devuelve el motivo. Los miembros agregados (total de
  segmentos) se ignoran. Excepcion heredada: los segmentos de un emisor
  revisado a mano (RKLB) se escriben aunque falte el consolidado.
- Nada derivado: el beneficio bruto es el declarado, no restado.
- NO escribe ``segment_*_operating_metric`` ni multiplos: el contrato del SOTP
  espera a que el propietario fije la metodologia (metrica y multiplo).
- Idempotente: un hecho existente (misma metrica y periodo) no se toca.
"""

from __future__ import annotations

import io
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, FinancialFact
from app.services.class_filer_eps_service import (
    _fetch_bytes as _raw_fetch_bytes,
)
from app.services.class_filer_eps_service import (
    _fetch_json as _raw_fetch_json,
)
from app.services.class_filer_eps_service import (
    _latest_10k_instance_url,
)
from app.services.connectors import sec_pacing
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
    "Revenues": "revenue",
    "SalesRevenueNet": "revenue",
    "CostOfRevenue": "cost_of_revenue",
    "GrossProfit": "gross_profit",
}

#: Eje (nombre local) -> prefijo de la metrica, y metricas permitidas por prefijo.
AXIS_PREFIX: dict[str, str] = {
    SEGMENT_AXIS: "segment",
    "StatementGeographicalAxis": "geo",
    "ProductOrServiceAxis": "product",
}
PREFIX_METRICS: dict[str, frozenset[str]] = {
    "segment": frozenset({"revenue", "cost_of_revenue", "gross_profit"}),
    "geo": frozenset({"revenue"}),
    "product": frozenset({"revenue"}),
}
#: Miembros que son el TOTAL de un eje, no una parte: sumarlos duplicaria.
AGGREGATE_MEMBERS = frozenset(
    {"OperatingSegmentsMember", "ReportableSegmentsMember", "AllSegmentsMember", "SegmentsMember"}
)
CONSOLIDATION_AXIS = "ConsolidationItemsAxis"
OPERATING_SEGMENTS_MEMBER = "OperatingSegmentsMember"
#: El nombre de metrica admite 120 caracteres: prefijo + miembro + metrica.
MAX_SLUG = 60

NO_INSTANCE_REASON = "sin instancia 10-K bajo este CIK"

#: Tolerancia entre la suma de un eje y el ingreso consolidado ya guardado.
RECONCILE_TOLERANCE = Decimal("0.005")


@dataclass(frozen=True)
class SegmentFactsResult:
    ticker: str
    facts_written: int
    periods: tuple[str, ...]
    skipped_reason: str | None = None
    skipped_periods: tuple[str, ...] = ()
    #: "geo:2025-12-31:FY:no_cuadra" etc.: ejes/ejercicios no escritos y su motivo.
    skipped_axes: tuple[str, ...] = ()
    #: Hechos escritos por prefijo (segment/geo/product).
    written_by_axis: tuple[tuple[str, int], ...] = ()


def _local(name: str) -> str:
    return name.split(":")[-1]


_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def member_slug(member: str) -> str | None:
    """Nombre de miembro -> trozo de metrica en minusculas, o None si no sirve.

    ``UnitedStatesMember`` -> ``united_states``. Solo ASCII: un nombre raro no se
    transcribe, se omite (y el eje no cuadrara con el consolidado).
    """
    name = _local(member)
    if name.endswith("Member"):
        name = name[: -len("Member")]
    if not name or not re.fullmatch(r"[A-Za-z0-9_.\-]+", name):
        return None
    slug = re.sub(r"[^a-z0-9]+", "_", _CAMEL.sub("_", name).lower()).strip("_")
    return slug if slug and len(slug) <= MAX_SLUG else None


def _paced_fetch_json(url: str) -> dict:
    """Toda peticion a la SEC pasa por el pacer compartido (<=10 req/s por IP)."""
    sec_pacing.pacer.wait_sync()
    return _raw_fetch_json(url)


def _paced_fetch_bytes(url: str) -> bytes:
    sec_pacing.pacer.wait_sync()
    return _raw_fetch_bytes(url)


def _classify(fact, reviewed: dict[str, str] | None) -> tuple[str, str] | None:
    """(prefijo, trozo del miembro) de un hecho dimensionado valido, o None.

    Sin depender del orden de las dimensiones del contexto (AAPL declara primero
    ConsolidationItemsAxis y despues el segmento, medido 2026-12-07).
    """
    by_axis = {_local(axis): member for axis, member in fact.members}
    if not fact.members or len(by_axis) != len(fact.members):
        return None
    breakdown = [axis for axis in by_axis if axis in AXIS_PREFIX]
    if len(breakdown) != 1:
        return None
    prefix = AXIS_PREFIX[breakdown[0]]
    member = by_axis[breakdown[0]]
    extra = [axis for axis in by_axis if axis != breakdown[0]]
    if extra:
        # Unica dimension adicional admitida: segmento + OperatingSegmentsMember.
        if not (
            prefix == "segment"
            and extra == [CONSOLIDATION_AXIS]
            and _local(by_axis[CONSOLIDATION_AXIS]) == OPERATING_SEGMENTS_MEMBER
        ):
            return None
    local_member = _local(member)
    if local_member in AGGREGATE_MEMBERS:
        return None
    if prefix == "segment" and reviewed is not None:
        slug = reviewed.get(local_member)
    else:
        slug = member_slug(member)
    return (prefix, slug) if slug else None


def backfill_segment_facts(
    db: Session,
    company: Company,
    *,
    cik: str,
    fetch_json: Callable[[str], dict] = _paced_fetch_json,
    fetch_bytes: Callable[[str], bytes] = _paced_fetch_bytes,
) -> SegmentFactsResult:
    """Escribe los desgloses del ultimo 10-K de un emisor US, con reconciliacion."""
    ticker = company.ticker.upper()
    reviewed = SEGMENT_MEMBERS.get(ticker)
    url = _latest_10k_instance_url(cik, fetch_json)
    if url is None:
        # Sucesor tras una reorganizacion (XOM: ExxonMobil Holdings, CIK nuevo, el
        # 10-K sigue bajo el CIK antiguo) o filer sin instancia *_htm.xml.
        return SegmentFactsResult(ticker, 0, (), skipped_reason=NO_INSTANCE_REASON)
    parsed = parse_instance_dimensioned_facts(
        io.BytesIO(fetch_bytes(url)), extra_tags=frozenset(SEGMENT_MONEY_TAGS)
    )
    # (periodo, prefijo, miembro, metrica) -> valores distintos declarados
    found: dict[tuple[str, str, str, str], set[Decimal]] = defaultdict(set)
    for fact in parsed:
        metric = METRIC_BY_TAG.get(fact.tag)
        if metric is None or fact.end is None:
            continue
        classified = _classify(fact, reviewed)
        if classified is None or metric not in PREFIX_METRICS[classified[0]]:
            continue
        found[(f"{fact.end.isoformat()}:FY", classified[0], classified[1], metric)].add(fact.value)
    if not found:
        return SegmentFactsResult(
            ticker, 0, (), skipped_reason="sin hechos de segmento, geografia ni producto"
        )

    # Un valor contradictorio para la misma clave no se adivina: se descarta
    # (y su eje/ejercicio ya no cuadrara si faltaba una parte).
    values = {key: next(iter(vals)) for key, vals in found.items() if len(vals) == 1}
    contradictory = {(key[0], key[1]) for key, vals in found.items() if len(vals) > 1}

    accession = url.rstrip("/").split("/")[-2]
    accession_dashed = (
        f"{accession[:10]}-{accession[10:12]}-{accession[12:]}" if len(accession) == 18 else None
    )
    documents: list = []

    def provenance():
        # El documento de procedencia solo existe si se escribe algun hecho.
        if not documents:
            documents.append(
                get_or_create_source_document(
                    db,
                    company,
                    title=f"SEC XBRL instance (segment facts) - {ticker}",
                    source_type="SEC",
                    source_url=url,
                    metadata={"provider": "SEC", "xbrl_instance": True},
                )
            )
        return documents[0]

    skipped_periods: set[str] = set()
    skipped_axes: list[str] = []
    written_periods: list[str] = []
    written_by: dict[str, int] = defaultdict(int)
    written = 0
    groups = sorted({(key[0], key[1]) for key in values} | contradictory)
    for period, prefix in groups:
        if (period, prefix) in contradictory:
            skipped_axes.append(f"{prefix}:{period}:valor_contradictorio")
            if prefix == "segment":
                skipped_periods.add(period)
            continue
        revenues = [
            v
            for (p, pre, _m, metric), v in values.items()
            if p == period and pre == prefix and metric == "revenue"
        ]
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
        legacy_unchecked = prefix == "segment" and reviewed is not None and consolidated is None
        if consolidated is None and not legacy_unchecked:
            skipped_axes.append(f"{prefix}:{period}:sin_consolidado")
            if prefix == "segment":
                skipped_periods.add(period)
            continue
        if not revenues and not legacy_unchecked:
            skipped_axes.append(f"{prefix}:{period}:sin_ingresos_para_cuadrar")
            if prefix == "segment":
                skipped_periods.add(period)
            continue
        if consolidated is not None and revenues:
            gap = abs(sum(revenues) - consolidated)
            if gap > abs(consolidated) * RECONCILE_TOLERANCE:
                skipped_axes.append(f"{prefix}:{period}:no_cuadra")
                if prefix == "segment":
                    skipped_periods.add(period)
                continue
        for (p, pre, segment, metric), value in sorted(values.items()):
            if p != period or pre != prefix:
                continue
            name = f"{prefix}_{segment}_{metric}"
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
                    source_id=provenance().id,
                    source_type="SEC",
                    is_reported=True,
                    confidence=Decimal("0.95"),
                    accession_number=accession_dashed,
                )
            )
            written += 1
            written_by[prefix] += 1
            if period not in written_periods:
                written_periods.append(period)
    if documents:
        documents[0].metadata_ = {
            **(documents[0].metadata_ or {}),
            "axes": sorted(f"us-gaap:{axis}" for axis in AXIS_PREFIX),
            "segment_axis": f"us-gaap:{SEGMENT_AXIS}",
            "segment_members": sorted(reviewed or ()),
            "instance_url": url,
        }
    db.flush()
    return SegmentFactsResult(
        ticker,
        written,
        tuple(written_periods),
        skipped_periods=tuple(sorted(skipped_periods)),
        skipped_axes=tuple(skipped_axes),
        written_by_axis=tuple(sorted(written_by.items())),
    )

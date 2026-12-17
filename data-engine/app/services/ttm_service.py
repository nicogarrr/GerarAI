"""Fundamentales «actuales» en TTM a partir de los hechos guardados.

Lee los trimestres (``fiscal_quarter`` Q1-Q4, ``period`` "<cierre>:Qn") y los
ejercicios (``fiscal_quarter`` "FY") de ``financial_facts`` y aplica la fórmula
pura de :mod:`app.services.ttm_fundamentals`. No escribe nada: es una vista.

Por (métrica, periodo) gana la fuente con mejor ``SOURCE_PRIORITY`` (filing
regulador > FMP > Yahoo) y, a empate, la ingesta más reciente; los hechos de
segmento (documento con ``metadata_.segment``) no entran en el consolidado.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.source_urls import sec_filing_url
from app.models import Company, FinancialFact
from app.services.esef_fact_quarantine import fact_quarantine_reason
from app.services.financial_ingestion_service import SOURCE_PRIORITY
from app.services.reviewed_eps_adjustments import NOTE, SOURCE_TYPE, is_reviewed_eps_adjustment
from app.services.shared_public_fundamentals import shared_public_facts
from app.services.split_adjustment import fact_split_factor, split_events_by_company
from app.services.ttm_fundamentals import (
    FLOW_METRICS,
    POINT_METRICS,
    PeriodValue,
    TtmValue,
    combine_ttm,
    latest_point,
    trailing_twelve_months,
)

_END_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_QUARTERS = {"Q1", "Q2", "Q3", "Q4"}

# Orden de presentación (y lo que devuelve el endpoint).
TTM_METRICS: tuple[str, ...] = (
    "revenue",
    "gross_profit",
    "operating_income",
    "net_income",
    "eps_diluted",
    "operating_cash_flow",
    "capital_expenditure",
    "free_cash_flow",
    "depreciation_amortization",
    "interest_expense",
    "stock_based_compensation",
    "dividends_paid",
    "cash_and_equivalents",
    "total_debt",
    "net_debt",
    "total_equity",
    "total_assets",
    "shares_outstanding",
    "shares_diluted",
)


def _period_end(fact: FinancialFact) -> date | None:
    match = _END_RE.match(fact.period or "")
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _is_segment(fact: FinancialFact) -> bool:
    source = fact.source
    if source is None:
        return False
    segment = (source.metadata_ or {}).get("segment")
    return bool(segment) and str(segment) != "consolidated"


# Cifras por accion: un trimestre presentado antes de un split sigue en la
# base vieja (el 10-Q siguiente no reexpresa los 3 meses previos) y sumarlo
# con trimestres posteriores mezclaba bases (un 10:1 con 3 trimestres viejos
# daba un BPA TTM ~7x). Regla unica fact_split_factor (consciente de `filed`).
_SPLIT_DIVIDE = frozenset({"eps_diluted"})
# shares_outstanding tambien (A20): el Informe multiplicaba precio de hoy
# por el recuento pre-split y la cap/EV salian divididas por el factor.
_SPLIT_MULTIPLY = frozenset({"shares_diluted", "shares_outstanding"})


def _split_adjusted(fact: FinancialFact, split_events, cutoff: date | None) -> Decimal:
    value = Decimal(fact.value)
    if not split_events or fact.metric not in _SPLIT_DIVIDE | _SPLIT_MULTIPLY:
        return value
    factor = fact_split_factor(split_events, period=fact.period, filed=fact.filed, cutoff=cutoff)
    if factor <= 0 or factor == 1:
        return value
    return value / factor if fact.metric in _SPLIT_DIVIDE else value * factor


def _best_by_period(
    facts: list[FinancialFact],
    split_events=None,
    cutoff: date | None = None,
) -> dict[str, tuple[list[PeriodValue], list[PeriodValue]]]:
    best: dict[tuple[str, str, date], tuple[tuple[float, float], FinancialFact]] = {}
    for fact in facts:
        if fact.source_type == SOURCE_TYPE and not is_reviewed_eps_adjustment(fact):
            continue
        if fact_quarantine_reason(fact):
            continue
        quarter = (fact.fiscal_quarter or "").upper()
        if quarter not in _QUARTERS and quarter != "FY":
            continue
        end = _period_end(fact)
        if end is None or _is_segment(fact):
            continue
        # Cierre o presentación en el futuro respecto al corte: ingesta
        # incoherente (p. ej. una deuda fechada el ejercicio siguiente por
        # un parseo de periodo), no evidencia hoy. Sin este filtro ese
        # hecho ganaba como «último balance» y la deuda salía fechada en
        # el futuro sin explicación (el panel oficial ya lo descartaba).
        if cutoff is not None and (
            end > cutoff or (fact.filed is not None and fact.filed > cutoff)
        ):
            continue
        kind = "FY" if quarter == "FY" else "Q"
        rank = (
            float(SOURCE_PRIORITY.get(fact.source_type or "", 50)),
            -(fact.created_at.timestamp() if fact.created_at else 0.0),
        )
        key = (fact.metric, kind, end)
        if key in best and best[key][0] <= rank:
            continue
        best[key] = (rank, fact)
    out: dict[str, tuple[list[PeriodValue], list[PeriodValue]]] = {}
    for (metric, kind, end), (_, fact) in best.items():
        quarters, annuals = out.setdefault(metric, ([], []))
        row = PeriodValue(
            end=end,
            value=_split_adjusted(fact, split_events, cutoff),
            unit=fact.unit or "USD",
            reported=bool(fact.is_reported),
            fact_id=fact.id,
        )
        (annuals if kind == "FY" else quarters).append(row)
    return out


def _as_outflow(value: TtmValue) -> TtmValue:
    """El capex es una salida de caja: valor negativo sea cual sea su signo guardado."""
    if value.value is None:
        return value
    return replace(value, value=-abs(value.value))


def compute_company_ttm(
    facts: list[FinancialFact],
    split_events=None,
    cutoff: date | None = None,
) -> dict[str, TtmValue]:
    """TTM por métrica para una lista de hechos de UNA empresa.

    ``split_events`` (fecha, ratio) lleva BPA y acciones a la base actual.
    Sin ``cutoff`` el corte es hoy: son fundamentales «actuales» y un hecho
    fechado en el futuro nunca es el último balance.
    """
    grouped = _best_by_period(facts, split_events, cutoff or date.today())
    results: dict[str, TtmValue] = {}
    for metric in FLOW_METRICS:
        quarters, annuals = grouped.get(metric, ([], []))
        results[metric] = trailing_twelve_months(metric, quarters, annuals)
    for metric in POINT_METRICS:
        quarters, annuals = grouped.get(metric, ([], []))
        results[metric] = latest_point(metric, quarters, annuals)
    # Derivadas: solo si los componentes son del mismo periodo y unidad.
    # El capex se guarda en negativo (salida de caja): FCF = flujo op. + capex.
    # Un capex guardado en positivo (hechos antiguos sin normalizar) sumaba en
    # vez de restar: FCF = OCF - |capex| siempre.
    results["free_cash_flow"] = combine_ttm(
        "free_cash_flow",
        results["operating_cash_flow"],
        _as_outflow(results["capital_expenditure"]),
        op="add",
    )
    results["net_debt"] = combine_ttm(
        "net_debt", results["total_debt"], results["cash_and_equivalents"], op="sub"
    )
    # Definición única de deuda neta ex-arrendamientos (net_debt.ex_leases.v2,
    # la del panel oficial de ficha y el puente del DCF): deuda − caja −
    # inversiones a corto declaradas en el MISMO cierre y divisa. Sin restarlas,
    # el panel TTM/Cerebro enseñaba otra deuda neta que la ficha para la misma
    # empresa (STI materiales: PLTR). STI de otro cierre/divisa no se resta.
    _sti = results.get("short_term_investments")
    _net = results["net_debt"]
    if (
        _net.value is not None and _sti is not None and _sti.value is not None
        and _sti.period_end == _net.period_end and _sti.unit == _net.unit
    ):
        results["net_debt"] = replace(
            _net,
            value=_net.value - _sti.value,
            provenance="INFERIDO" if "INFERIDO" in (_net.provenance, _sti.provenance) else _net.provenance,
            note="Deuda − caja − inversiones a corto del mismo cierre (net_debt.ex_leases.v2).",
            fact_ids=sorted(set(_net.fact_ids) | set(_sti.fact_ids)),
        )
    # Current fundamentals cannot combine a recent reporting window with a
    # metric from years ago. Allow 18 months for annual-only reporters and
    # normal publication lags; this is a display policy, not a revised fact.
    latest_end = max((v.period_end for v in results.values() if v.period_end), default=None)
    if latest_end is not None:
        for metric, value in results.items():
            if value.period_end is not None and (latest_end - value.period_end).days > 550:
                results[metric] = replace(
                    value, value=None, basis="SIN_DATOS", provenance="SIN_DATOS",
                    quarters=[],
                    note=(
                        f"Dato histórico hasta {value.period_end.isoformat()}; no se presenta como actual: "
                        f"más de 18 meses respecto al último periodo disponible ({latest_end.isoformat()})."
                    ),
                )
    return results


def _money_es(value: Decimal) -> str:
    """Importe compacto en es-ES con la escala de la UI («-11,63 mil M», «35,7 M»)."""
    amount = float(value)
    absolute = abs(amount)
    if absolute >= 1e9:
        return f"{amount / 1e9:.2f}".replace(".", ",") + " mil M"
    if absolute >= 1e6:
        return f"{amount / 1e6:.2f}".replace(".", ",").rstrip("0").rstrip(",") + " M"
    return f"{amount:,.0f}".replace(",", ".")


def _fcf_capex_note(results: dict[str, TtmValue]) -> str | None:
    """FCF negativo explicado (AMZN 30-oct-2026: «-11,63 mil M» sin contexto).

    Solo cuando el FCF deriva de componentes del mismo periodo y unidad (la
    regla de ``combine_ttm``): capex > flujo operativo, o flujo operativo ya
    negativo. Nunca se inventa la causa si falta un componente.
    """
    fcf = results.get("free_cash_flow")
    ocf = results.get("operating_cash_flow")
    capex = results.get("capital_expenditure")
    if (
        fcf is None
        or fcf.value is None
        or fcf.value >= 0
        or ocf is None
        or ocf.value is None
        or capex is None
        or capex.value is None
    ):
        return None
    unit = fcf.unit or ""
    if fcf.basis == "TTM":
        window = "en el TTM"
    elif fcf.basis == "FY":
        window = "en el último ejercicio"
    else:
        window = "en el último trimestre"
    if ocf.value > 0:
        return (
            f"El capex ({_money_es(abs(capex.value))} {unit}) supera al flujo de caja operativo "
            f"({_money_es(ocf.value)} {unit}) {window}: la inversión supera la caja que genera "
            "el negocio y el flujo de caja libre sale negativo."
        )
    return (
        f"El flujo de caja operativo ya es negativo ({_money_es(ocf.value)} {unit}) {window}; "
        "el capex lo amplía y el flujo de caja libre sale negativo."
    )


def _serialize(value: TtmValue) -> dict[str, Any]:
    return {
        "metric": value.metric,
        "value": value.value,
        "unit": value.unit,
        "basis": value.basis,
        "label": value.label,
        "provenance": value.provenance,
        "period_end": value.period_end,
        "note": value.note,
        "fact_ids": value.fact_ids,
        "quarters": [
            {
                "period_end": q.end,
                "value": q.value,
                "reported": q.reported,
                "origin": q.origin,
            }
            for q in value.quarters
        ],
    }


def _capex_sec_input(fact: FinancialFact, company: Company, cutoff: date) -> bool:
    """A dated, direct SEC fact with an exact accession and its linked issuer document."""
    doc = fact.source
    end = _period_end(fact)
    if (
        not fact.is_reported or fact.source_type != "SEC" or fact.company_id != company.id
        or doc is None or doc.company_id != company.id or doc.source_type != "SEC"
        or doc.retention_tombstoned_at is not None or not doc.source_url
        or end is None or fact.filed is None or not end <= fact.filed <= cutoff
    ):
        return False
    # The existing SEC ingestion links an issuer-level EDGAR document and stores
    # the exact filing accession/date on each fact. A generic URL alone is never proof.
    exact_url = sec_filing_url(None, fact.accession_number, company.cik)
    if exact_url is None:
        return False
    try:
        linked = urlsplit(doc.source_url)
        if (
            linked.scheme != "https" or linked.hostname not in {"www.sec.gov", "sec.gov"}
            or linked.username is not None or linked.password is not None or linked.port not in {None, 443}
        ):
            return False
    except ValueError:
        return False
    if linked.path == "/cgi-bin/browse-edgar":
        # Exact normalized-ingestion query shape. Duplicates, alternate CIKs
        # and missing issuer evidence cannot vouch for a fact's accession.
        try:
            query = parse_qs(linked.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
        except ValueError:
            return False
        return (
            not linked.fragment and query == {"action": ["getcompany"], "ticker": [company.ticker.upper()], "type": ["10-K"]}
            and (doc.metadata_ or {}).get("provider") == "SEC" and (doc.metadata_ or {}).get("normalized") is True
        )
    # If the persisted document is a specific filing, require the URL and its
    # publication date to agree with the stored fact rather than borrowing them.
    return (
        linked.path == urlsplit(exact_url).path
        and doc.published_at is not None and doc.published_at.date() == fact.filed
    )


def _capex_filing_sources(
    value: TtmValue, facts_by_id: dict[int, FinancialFact], company: Company, cutoff: date,
) -> list[str] | None:
    """Fail closed for ambiguous merged snapshots or invalid cash outflows."""
    if (
        value.value is None or not value.value.is_finite() or value.value > 0
        or not value.fact_ids or not value.unit
        or any(not q.value.is_finite() or q.value > 0 or not q.fact_ids for q in value.quarters)
    ):
        return None
    for fact_id in value.fact_ids:
        fact = facts_by_id.get(fact_id)
        if (
            fact is None or fact.metric != "capital_expenditure" or fact.unit != value.unit
            or not fact.value.is_finite() or fact.value > 0 or not _capex_sec_input(fact, company, cutoff)
        ):
            return None
    return ["SEC"]


def build_company_ttm(db: Session, company: Company) -> dict[str, Any]:
    """Respuesta del endpoint ``GET /api/companies/{ticker}/ttm``."""
    metrics = set(FLOW_METRICS) | set(POINT_METRICS)
    facts = list(
        db.scalars(
            select(FinancialFact)
            .where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric.in_(sorted(metrics)),
            )
            .options(selectinload(FinancialFact.source))
        ).all()
    )
    if not facts:
        facts = shared_public_facts(
            db,
            company.id,
            extra_where=(FinancialFact.metric.in_(sorted(metrics)),),
            load_source=True,
        )
    cutoff = date.today()
    results = compute_company_ttm(
        facts,
        split_events_by_company(db, [company.id]).get(company.id, []),
        cutoff,
    )
    reviewed_ids = {f.id for f in facts if is_reviewed_eps_adjustment(f)}
    for value in results.values():
        if reviewed_ids.intersection(value.fact_ids):
            value.note = NOTE + ((" " + value.note) if value.note else "")
    fcf_note = _fcf_capex_note(results)
    if fcf_note:
        fcf_value = results["free_cash_flow"]
        fcf_value.note = (fcf_value.note + " " if fcf_value.note else "") + fcf_note
    metrics_out = [_serialize(results[m]) for m in TTM_METRICS if m in results]
    capex_facts = {fact.id: fact for fact in facts if fact.metric == "capital_expenditure"}
    for metric in metrics_out:
        if metric["metric"] == "capital_expenditure":
            metric["capex_filing_sources"] = _capex_filing_sources(
                results["capital_expenditure"], capex_facts, company, cutoff,
            )
            break
    ttm_ends = [v.period_end for v in results.values() if v.basis == "TTM" and v.period_end]
    return {
        "ticker": company.ticker,
        "as_of": max(ttm_ends) if ttm_ends else None,
        "formula": (
            "Flujos: suma de los 4 últimos trimestres consecutivos "
            "(Q4 = FY − 9 meses cuando no hay 10-Q del cuarto trimestre). "
            "Balance: último trimestre. Sin 4 trimestres: último FY."
        ),
        "metrics": metrics_out,
    }

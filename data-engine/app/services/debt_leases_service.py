"""Deuda neta con y sin arrendamientos operativos, del MISMO cierre, MISMA divisa y con fuente.

Veracidad: solo hechos reportados (SEC/ESEF/CNMV) en divisa ISO consistente con fuente https,
del ultimo cierre publicado (trimestral Q1-Q4 o anual FY, A17: antes solo FY y la cifra
OFICIAL podia ir ~11 meses por detras existiendo 10-Q posteriores, mientras el panel TTM
mostraba otra deuda/caja mas reciente). Todas las partidas de una cifra deben ser del mismo
cierre, el mismo tipo de periodo y la misma moneda; se elige el cierre completo (deuda +
caja) mas reciente y, a igual fecha, el FY auditado sobre el trimestral. Si ningun cierre
tiene deuda y caja, no se mezcla entre cierres ni divisas: ``SIN_DATOS``. El tipo de cierre
viaja en ``period_kind`` para que la UI y la tesis lo declaren junto a la fecha.
El pasivo por arrendamiento operativo se suma aparte y solo si el emisor lo declara en ese cierre y
moneda; sin el, no hay cifra "con arrendamientos" (no se supone cero). El detalle de cada partida
lleva su URL y fecha de presentacion.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.tenancy import tenant_filters
from app.models import Company, Document, FinancialFact
from app.valuation.currency import is_currency_code

METRICS = ("total_debt", "cash_and_equivalents", "short_term_investments", "operating_lease_liabilities")
OFFICIAL_SOURCES = {"SEC", "ESEF", "CNMV"}
PERIOD_KINDS = {"FY", "Q1", "Q2", "Q3", "Q4"}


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
    # Por cierre/métrica manda la presentación (filed) más reciente, no la
    # ingesta más reciente: reingerir el filing original tras una corrección
    # (amendment) resucitaba la cifra vieja como OFICIAL (A22). Sin filed,
    # desempata el id (ingesta), como antes.
    rows = sorted(rows, key=lambda f: (f.filed or date.min, f.id or 0), reverse=True)
    by_close: dict[tuple[str, str, str], dict[str, dict[str, Any]]] = {}
    for fact in rows:
        url = _https_url(fact.source.source_url) if fact.source is not None else None
        unit = (fact.unit or "").strip().upper()
        kind = (fact.fiscal_quarter or "").strip().upper()
        if (
            url is None
            or not fact.is_reported
            or fact.source_type not in OFFICIAL_SOURCES
            or not is_currency_code(unit, allow_subunits=False)
            or kind not in PERIOD_KINDS
            # El sufijo del periodo debe coincidir con el tipo declarado:
            # un hecho Q1 con periodo :FY (o al reves) es ingesta incoherente.
            or not fact.period.endswith(f":{kind}")
            or not fact.value.is_finite()
            # Partidas de balance no negativas: un signo invertido de ingesta
            # no es una deuda/caja oficial, es un dato corrupto.
            or fact.value < 0
            # Presentado en el futuro: ingesta incoherente, no evidencia hoy.
            or (fact.filed is not None and fact.filed > today)
        ):
            continue
        try:
            end = date.fromisoformat(fact.period.split(":")[0])
        except ValueError:
            continue
        if end > today:
            continue
        by_close.setdefault((end.isoformat(), unit, kind), {}).setdefault(fact.metric, _evidence(fact, url))
    company_ccy = (getattr(company, "currency", None) or "").strip().upper()
    default_unit = company_ccy if is_currency_code(company_ccy, allow_subunits=False) else "USD"
    # as_of es la fecha del CIERRE que sostiene la cifra, no hoy: con
    # as_of=hoy una deuda de enero se leía como actual en diciembre.
    # checked_at declara cuándo se hizo la lectura; sin cierre, as_of
    # es None (no hay dato fechado que afirmar).
    base = {
        "ticker": company.ticker,
        "as_of": None,
        "checked_at": today.isoformat(),
        "unit": default_unit,
    }
    debt_closes = [key for key, m in by_close.items() if "total_debt" in m]
    if not debt_closes:
        return {
            **base, "status": "SIN_DATOS", "date": None, "period_kind": None,
            "parts": {}, "reason": "sin_deuda_total",
        }

    def _close_rank(key: tuple[str, str, str]) -> tuple[str, bool, bool, bool, str]:
        # Cierre mas reciente; a igual fecha, FY (auditado) sobre trimestral;
        # si hay varias divisas, la de la empresa (si no, USD, y si no orden alfabetico).
        close, unit, kind = key
        return (close, kind == "FY", unit == default_unit, unit == "USD", unit)

    # El cierre completo (deuda + caja) mas reciente manda: un trimestral
    # recien ingerido a medias (deuda sin caja todavia) no debe tumbar a
    # SIN_DATOS una cifra FY completa y fechada; la fecha se declara igual.
    complete = [k for k in debt_closes if "cash_and_equivalents" in by_close[k]]
    close, unit, kind = max(complete or debt_closes, key=_close_rank)
    base["unit"] = unit
    parts = by_close[(close, unit, kind)]
    if "cash_and_equivalents" not in parts:
        return {
            **base,
            "as_of": close,
            "status": "SIN_DATOS",
            "date": close,
            "period_kind": kind,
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
        "as_of": close,
        "status": "OFICIAL",
        "date": close,
        "period_kind": kind,
        "parts": parts,
        # Contrato de cifra: deuda − caja − STI si declaradas en el mismo
        # cierre, ex-arrendamientos (la misma definición del EV del Informe,
        # el TTM y el puente del DCF; con arrendamientos es otra cifra).
        "definition_version": "net_debt.ex_leases.v2",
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

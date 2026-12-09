"""Partidas no recurrentes que el emisor etiqueta en su 10-K, con fuente y fecha.

Veracidad: solo se listan hechos FY reportados (SEC/ESEF/CNMV) con fuente https y
fecha de cierre pasada. No se infiere ninguna partida a partir de movimientos del
beneficio: lo que el emisor no etiqueta no aparece (el bloque lo dice). "No
recurrente" es la categoria del concepto XBRL, no un juicio sobre si se repetira.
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

# metrica -> (etiqueta, tipo). "charge": el emisor la etiqueta como gasto (positivo =
# reduce beneficio). "gain_loss": con signo (positivo = plusvalia).
ITEMS: dict[str, tuple[str, str]] = {
    "restructuring_charges": ("Reestructuración", "charge"),
    "goodwill_impairment": ("Deterioro de fondo de comercio", "charge"),
    "asset_impairment": ("Deterioro de activos", "charge"),
    "gain_on_sale_business": ("Venta de un negocio", "gain_loss"),
}
OFFICIAL_SOURCES = {"SEC", "ESEF", "CNMV"}
DEFAULT_YEARS = 10
COVERAGE_NOTE = (
    "Solo partidas que el emisor etiqueta con estos conceptos, en moneda de reporte "
    "consistente (p. ej. USD, EUR, GBP, CHF, CAD) y de fuentes oficiales (SEC, ESEF, CNMV); "
    "lo no etiquetado o sin moneda válida no aparece y no significa que no exista."
)


def _https_url(value: str | None) -> str | None:
    try:
        parsed = urlsplit(value or "")
    except ValueError:
        return None
    return value if parsed.scheme == "https" and parsed.hostname else None


def _direction(kind: str, value: float) -> str:
    if value > 0:
        return "cargo" if kind == "charge" else "plusvalia"
    if value < 0:
        return "signo_inesperado" if kind == "charge" else "minusvalia"
    return "nulo"


def build_non_recurring(
    db: Session, company: Company, today: date | None = None, years: int = DEFAULT_YEARS
) -> dict[str, Any]:
    today = today or date.today()
    metrics = [*ITEMS, "net_income"]
    rows = db.scalars(
        select(FinancialFact)
        .options(selectinload(FinancialFact.source).load_only(Document.source_url, Document.published_at))
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_(metrics),
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.id.desc())
    ).all()
    found: dict[tuple[str, str, str], dict[str, Any]] = {}
    for fact in rows:
        doc = fact.source
        url = _https_url(doc.source_url) if doc is not None else None
        unit = (fact.unit or "").strip().upper()
        if (
            url is None
            or not fact.is_reported
            or fact.source_type not in OFFICIAL_SOURCES
            or not is_currency_code(unit, allow_subunits=False)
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
        found.setdefault(
            (fact.metric, end.isoformat(), unit),
            {
                "value": float(fact.value),
                "unit": unit,
                "fact_id": fact.id,
                "source": fact.source_type,
                "source_url": url,
                "reported_on": fact.filed.isoformat() if fact.filed else None,
            },
        )
    cutoff = today.year - years
    items = []
    for (metric, end, unit), ev in found.items():
        if metric == "net_income" or int(end[:4]) <= cutoff:
            continue
        label, kind = ITEMS[metric]
        net = found.get(("net_income", end, unit))
        pct = None
        if net is not None and net["value"] > 0 and ev["value"] != 0:
            pct = abs(ev["value"]) / net["value"] * 100
        items.append(
            {
                "date": end,
                "metric": metric,
                "label": label,
                "kind": kind,
                "direction": _direction(kind, ev["value"]),
                "amount": ev["value"],
                "unit": unit,
                "pct_of_net_income": pct,
                "pct_status": "DERIVADO" if pct is not None else "SIN_DATOS",
                "status": "OFICIAL",
                "fact_id": ev["fact_id"],
                "source": ev["source"],
                "source_url": ev["source_url"],
                "reported_on": ev["reported_on"],
            }
        )
    items.sort(key=lambda i: (i["date"], i["metric"]), reverse=True)
    return {
        "ticker": company.ticker,
        "status": "OFICIAL" if items else "SIN_DATOS",
        "as_of": today.isoformat(),
        "coverage_note": COVERAGE_NOTE,
        "items": items,
    }

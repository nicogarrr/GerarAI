"""Margenes anuales y su cambio en puntos porcentuales frente al ejercicio anterior.

Veracidad: solo hechos FY reportados (SEC/ESEF/CNMV) en divisa ISO consistente con fuente https.
Un margen usa ingresos y beneficio del MISMO cierre y la MISMA divisa; sin alguno de los dos en
la misma moneda no hay margen (no se rellena con otro cierre ni se mezclan divisas). El cambio en
puntos solo se calcula contra el cierre anterior consecutivo (350 a 380 dias antes) en la misma
moneda; con un hueco de ejercicios no se compara. Ingresos <= 0 no dan margen.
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

MARGINS = {
    "gross_margin": ("gross_profit", "Margen bruto"),
    "operating_margin": ("operating_income", "Margen operativo"),
    "net_margin": ("net_income", "Margen neto"),
}
METRICS = ("revenue", *(num for num, _ in MARGINS.values()))
OFFICIAL_SOURCES = {"SEC", "ESEF", "CNMV"}
DEFAULT_CLOSES = 5
PRIOR_MIN_DAYS = 350
PRIOR_MAX_DAYS = 380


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


def build_margin_trend(
    db: Session, company: Company, today: date | None = None, closes: int = DEFAULT_CLOSES
) -> dict[str, Any]:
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
    by_close_unit: dict[tuple[date, str], dict[str, dict[str, Any]]] = {}
    for fact in rows:
        url = _https_url(fact.source.source_url) if fact.source is not None else None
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
        by_close_unit.setdefault((end, unit), {}).setdefault(fact.metric, _evidence(fact, url))
    rev_keys = [k for k, parts in by_close_unit.items() if "revenue" in parts]
    company_ccy = (getattr(company, "currency", None) or "").strip().upper()
    preferred_ccy = company_ccy if is_currency_code(company_ccy, allow_subunits=False) else "USD"
    reporting_unit: str | None = None
    if rev_keys:
        latest_rev_date, _ = max(rev_keys, key=lambda k: k[0])
        units_at_latest = [u for d, u in rev_keys if d == latest_rev_date]
        if preferred_ccy in units_at_latest:
            reporting_unit = preferred_ccy
        elif "USD" in units_at_latest:
            reporting_unit = "USD"
        else:
            reporting_unit = sorted(units_at_latest)[0]
    by_close: dict[date, dict[str, dict[str, Any]]] = (
        {end: parts for (end, unit), parts in by_close_unit.items() if unit == reporting_unit}
        if reporting_unit is not None
        else {}
    )
    computed: dict[date, dict[str, float | None]] = {}
    for end, parts in by_close.items():
        revenue = parts.get("revenue")
        row = {
            key: (
                parts[num]["value"] / revenue["value"] * 100
                if revenue is not None and revenue["value"] > 0 and num in parts
                else None
            )
            for key, (num, _label) in MARGINS.items()
        }
        # Coherencia: el bruto no puede salir de [-100, 100] con ingresos
        # positivos (coste de ventas >= 0); fuera de ahi hay escalas mezcladas
        # entre hechos y ningun margen de ese cierre es fiable. El operativo
        # tampoco puede superar al bruto en mas de 100 pp por la misma razon.
        gross = row["gross_margin"]
        if gross is not None and not -100.0 <= gross <= 100.0:
            row = dict.fromkeys(row)
        elif (
            gross is not None
            and row["operating_margin"] is not None
            and row["operating_margin"] - gross > 100.0
        ):
            row["operating_margin"] = None
        computed[end] = row
    series = []
    for end in sorted((e for e in computed if "revenue" in by_close[e]), reverse=True)[:closes]:
        candidates = [p for p in computed if PRIOR_MIN_DAYS <= (end - p).days <= PRIOR_MAX_DAYS]
        # Con dos cierres en la ventana gana el mas cercano a un ano; a igual distancia, el mas reciente.
        prior = min(candidates, key=lambda p: (abs((end - p).days - 365), -p.toordinal()), default=None)
        margins = {}
        for key, (num, label) in MARGINS.items():
            value = computed[end][key]
            before = computed[prior][key] if prior is not None else None
            delta = value - before if value is not None and before is not None else None
            margins[key] = {
                "label": label,
                "pct": value,
                "prior_pct": before,
                "change_pp": delta,
                "change_status": "DERIVADO" if delta is not None else "SIN_DATOS",
                "status": "DERIVADO" if value is not None else "SIN_DATOS",
                "evidence": {
                    "revenue": by_close[end]["revenue"],
                    num: by_close[end].get(num),
                }
                if value is not None
                else None,
            }
        series.append(
            {
                "date": end.isoformat(),
                "prior_date": prior.isoformat() if prior is not None else None,
                "margins": margins,
            }
        )
    return {
        "ticker": company.ticker,
        "status": "DERIVADO" if series else "SIN_DATOS",
        "as_of": today.isoformat(),
        "unit": reporting_unit or preferred_ccy,
        "unit_change": "pp",
        "series": series,
        "note": (
            "Margen = beneficio / ingresos del mismo cierre. El cambio en puntos solo compara "
            "con el ejercicio anterior consecutivo. El beneficio neto es el atribuible a la "
            "dominante tal como se ingiere: en US-GAAP NetIncomeLoss, con ProfitLoss (total) como "
            "segundo alias si falta; en IFRS el atribuible a la dominante, y ProfitLoss solo si el "
            "emisor no informa minoritarios. Puede ser el total en esos casos."
        ),
    }

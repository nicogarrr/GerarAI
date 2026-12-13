"""Research-only, precomputed alignment evidence. No network or thesis inputs."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.source_urls import linkable_source_url, sec_filing_url
from app.core.tenancy import tenant_filters
from app.models.entities import (
    Company,
    CorporateAction,
    Document,
    FinancialFact,
    InsiderFiling,
    InsiderTransaction,
    ManagementAlignmentSnapshot,
)
from app.services.insider_summary import (
    OPEN_MARKET,
    dedupe_transactions,
    effective_trade_day,
    insider_row,
    load_insider_pairs,
    months_before,
    published_insider_rows,
)

VERSION = 2
METRICS = {
    "shares_outstanding", "shares_diluted", "stock_based_compensation",
    "common_stock_repurchased", "common_stock_issued", "revenue",
    "operating_cash_flow", "capital_expenditure",
}


def _date(raw: object) -> date | None:
    try:
        return date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None


def _url(raw: str | None) -> bool:
    try:
        parts = urlsplit(raw or "")
        return parts.scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        return False


def _round(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _ratio(a: dict | None, b: dict | None, *, change: bool = False) -> dict:
    if not a or not b:
        return {"value": None, "reason": "Falta una cifra con fuente y fecha para comparar."}
    if not change and a["date"] != b["date"]:
        return {"value": None, "reason": "Los datos no corresponden al mismo cierre fiscal."}
    if a["unit"] != b["unit"] or b["value"] <= 0:
        return {"value": None, "reason": "Unidades incompatibles o denominador no positivo."}
    return {"value": _round((a["value"] / b["value"] - int(change)) * 100), "sources": [a, b]}


def _source_date(raw: object) -> date | None:
    try:
        return date.fromisoformat(str(raw or "")[:10])
    except ValueError:
        return None


def _filed_or_known(fact: FinancialFact, url: str) -> tuple[date | None, date | None]:
    """(fecha de depósito, fecha en que la cifra ya era pública) de un hecho.

    SEC: el depósito del propio hecho. ESEF/CNMV: filings.xbrl.org no da fecha de depósito; el NSM de la FCA sí
    (``submitted_date`` del informe citado). Sin ella, la descarga del snapshot (``snapshot_fetched_at``) prueba
    que el informe ya era público ese día: sirve de cota contra la mirada al futuro, nunca como fecha de depósito.
    """
    if fact.filed is not None:
        return fact.filed, fact.filed
    meta = getattr(fact.source, "metadata_", None) or {}
    filed = None
    for src in meta.get("filing_sources") or []:
        if isinstance(src, dict) and str(src.get("url") or "").strip() == url:
            filed = _source_date(src.get("submitted_date"))
            break
    return filed, filed or _source_date(meta.get("snapshot_fetched_at"))


def reporting_currency(facts: list[FinancialFact], company: Company) -> str:
    """Moneda en la que presenta sus informes: la de los ingresos anuales reportados más recientes.

    No es la de cotización: un ADR o un 40-F (TSM en TWD, CNQ en CAD) cotiza en USD y presenta en su moneda; un
    emisor ESEF lo deja en ``metadata.reporting_currency``. Sin ingresos reportados, la de cotización.
    """
    rows = [f for f in facts if f.metric == "revenue" and f.is_reported and f.fiscal_quarter == "FY"
            and f.source_type in {"SEC", "ESEF", "CNMV"} and len(str(f.unit or "")) == 3 and str(f.unit).isalpha()]
    if rows:
        latest = max(rows, key=lambda f: (f.period, f.filed or date.min, f.id or 0))
        return str(latest.unit).upper()
    for f in facts:
        ccy = str((getattr(f.source, "metadata_", None) or {}).get("reporting_currency") or "")
        if f.source_type == "ESEF" and len(ccy) == 3 and ccy.isalpha():
            return ccy.upper()
    return company.currency


def _evidence(fact: FinancialFact, company: Company, today: date, *, allow_dei: bool = False,
              currency: str | None = None) -> dict | None:
    end = _date(fact.period)
    if (end is None or end > today or not fact.value.is_finite()
            or not fact.is_reported or fact.source_type not in {"SEC", "ESEF", "CNMV"}
            or not (fact.fiscal_quarter == "FY" and fact.period.endswith(":FY")
                    or allow_dei and fact.metric == "shares_outstanding" and fact.period.endswith(":DEI"))):
        return None
    doc = fact.source
    if fact.source_type == "SEC":
        # SEC accession, not the generic company listing or another year's document.
        cik = company.cik
        if not cik and doc is not None and doc.company_id == company.id:
            cik = (doc.metadata_ or {}).get("cik")
        url = sec_filing_url(None, fact.accession_number, cik)
    else:
        # Only the fact's linked document is evidence, not a nearby filing.
        url = linkable_source_url(doc.source_url) if doc is not None else None
    if not _url(url):
        return None
    filed, known = _filed_or_known(fact, str(url))
    # SEC exige su fecha de depósito; un informe ESEF sin ella entra si consta cuándo ya era público.
    if (fact.source_type == "SEC" and filed is None) or known is None or known > today:
        return None
    unit = "shares" if fact.metric in {"shares_outstanding", "shares_diluted"} else (currency or company.currency)
    if fact.unit != unit:
        return None
    return {"value": float(fact.value), "unit": fact.unit, "date": end.isoformat(),
            "filed": filed.isoformat() if filed else None, "url": url, "metric": fact.metric, "fact_id": fact.id,
            "basis": "dei" if fact.period.endswith(":DEI") else fact.metric}


def dilution_years(facts: list[FinancialFact], company: Company, splits: list[CorporateAction], today: date) -> list[dict]:
    """Annual evidence, never subtract cash repurchases from shares or fabricate issuance."""
    by_year: dict[int, dict[str, dict]] = {}
    annual_year: dict[str, int] = {}
    annual_end: dict[str, date] = {}
    currency = reporting_currency(facts, company)
    # One annual filing repeats comparative years. A cover belongs to its latest
    # verified close, not whichever comparative happens to be returned last.
    for f in facts:
        if f.accession_number and f.fiscal_year and f.fiscal_quarter == "FY" and _evidence(f, company, today, currency=currency):
            end = date.fromisoformat(f.period[:10])
            if f.accession_number not in annual_end or end > annual_end[f.accession_number]:
                annual_end[f.accession_number] = end
                annual_year[f.accession_number] = f.fiscal_year
    for fact in sorted(facts, key=lambda f: (not f.period.endswith(":DEI"), f.filed or date.min, f.id or 0), reverse=True):
        evidence = _evidence(fact, company, today, allow_dei=fact.accession_number in annual_year, currency=currency)
        if evidence is not None:
            if fact.period.endswith(":DEI") and not (annual_end[fact.accession_number] <= date.fromisoformat(evidence["date"]) <= annual_end[fact.accession_number] + timedelta(days=180)):
                continue
            year = annual_year[fact.accession_number] if fact.period.endswith(":DEI") else (fact.fiscal_year or int(evidence["date"][:4]))
            by_year.setdefault(year, {}).setdefault(fact.metric, evidence)
    result: list[dict] = []
    previous = None
    for year, metrics in sorted(by_year.items()):
        # Weighted average is a distinct basis, never compared with point-in-time shares.
        shares = metrics.get("shares_outstanding") or metrics.get("shares_diluted")
        sbc, revenue = metrics.get("stock_based_compensation"), metrics.get("revenue")
        repurchases = metrics.get("common_stock_repurchased")
        issued = metrics.get("common_stock_issued")
        delta = {"value": None, "reason": "Falta el ejercicio anterior con la misma base de acciones."}
        if previous and shares and previous["year"] == year - 1:
            prior = previous["shares"]
            if prior and prior["basis"] == shares["basis"]:
                delta = _ratio(shares, prior, change=True)
                if any(s.action_type in {"split", "reverse_split"} and prior["date"] < s.effective_date.isoformat() <= shares["date"] for s in splits):
                    delta = {"value": None, "reason": "Hay un split entre los saldos; no se comparan acciones sin ajustar."}
        fcf = None
        ocf, capex = metrics.get("operating_cash_flow"), metrics.get("capital_expenditure")
        if ocf and capex and ocf["unit"] == capex["unit"] and ocf["date"] == capex["date"] and capex["value"] <= 0:
            # The existing ingestion stores capex as negative cash flow.
            fcf = {**ocf, "value": ocf["value"] + capex["value"]}
        fcf_ratio = _ratio(sbc, fcf)
        if fcf_ratio.get("value") is not None:
            fcf_ratio["sources"] = [sbc, ocf, capex]
        row = {"year": year, "shares": shares, "shares_change_pct": delta,
               "share_basis": shares["basis"] if shares else None,
               "sbc": sbc, "sbc_revenue_pct": _ratio(sbc, revenue),
               "sbc_fcf_pct": fcf_ratio, "repurchases": repurchases,
               "repurchases_label": "Recompras (bruto)",
               "change_label": "Dilución neta anual" if repurchases and issued else "Variación de acciones",
               "warnings": []}
        if shares and shares["value"] <= 0:
            row["warnings"].append("Saldo de acciones no positivo; revisar el dato reportado.")
        if not sbc:
            row["warnings"].append("Sin datos de SBC con fuente y fecha en los hechos anuales persistidos; no implica que no exista SBC.")
        if not repurchases:
            row["warnings"].append("Recompras N/D: falta el importe anual con fuente y fecha; no equivale a cero.")
        if shares and shares["metric"] == "shares_diluted":
            row["warnings"].append("Base alternativa: promedio ponderado diluido, no saldo de acciones al cierre.")
        if delta.get("value") is not None and abs(delta["value"]) > 40:
            row["warnings"].append("Variación abrupta: podría haber un split, una fusión o un cambio de perímetro no registrado. Revisar la fuente.")
        if sbc and sbc["value"] < 0 or repurchases and repurchases["value"] < 0 or capex and capex["value"] > 0:
            row["warnings"].append("Signo inusual en un flujo reportado; revisar la fuente. No se ha ocultado la cifra.")
        row["quality_warnings"] = [w for w in row["warnings"] if not w.startswith("Sin datos de SBC") and not w.startswith("Recompras N/D")]
        result.append(row)
        previous = row
    return result[-5:]


def insider_windows(rows: list[tuple[InsiderTransaction, InsiderFiling | str | None]], today: date) -> list[dict]:
    """Use the same persisted rows and eligibility as the Insiders table."""
    published = published_insider_rows([insider_row(tx, filing) for tx, filing in rows], today)
    eligible, _ = dedupe_transactions(published)
    windows = []
    for months in (6, 12):
        trades = []
        warnings = []
        cutoff = months_before(today, months)
        for row in eligible:
            if row["nature"] not in OPEN_MARKET:
                continue
            effective = effective_trade_day(row)
            if effective is None:
                warnings.append("Operación P/S sin fecha; no se asigna a una ventana.")
                continue
            if not (cutoff < effective <= today):
                continue
            value = row["value"]
            if row["form"] == "PDMR":
                warnings.append("Precio e importe PDMR sin verificar; no se suman al flujo.")
            reported_value = None
            if value is not None and (not Decimal(str(value)).is_finite() or value < 0):
                warnings.append("Importe P/S inválido; se conserva la operación sin sumarlo al flujo.")
                reported_value = str(value)
                value = None
            source = row["source_url"]
            trades.append({"code": row["code"], "plan": row["_plan"], "value": value,
                           "reported_value": reported_value, "date": effective.isoformat(), "url": source if _url(source) else None,
                           "accession": row["accession_number"], "form": row["form"]})
        if any(not t["url"] for t in trades):
            warnings.append("Hay operaciones sin enlace de origen; el agregado no se publica como cifra verificable.")
        if any(t["form"] in {"4/A", "5/A"} for t in trades):
            warnings.append("Hay enmiendas sin vínculo al original; no se publica un flujo que podría duplicarlo.")
        values_complete = all(t["value"] is not None for t in trades)
        traceable = bool(trades) and all(t["url"] for t in trades)
        amended = any(t["form"] in {"4/A", "5/A"} for t in trades)
        groups = {"buys": [t for t in trades if t["code"] == "P"],
                  "planned_sales": [t for t in trades if t["code"] == "S" and t["plan"] is True],
                  "unplanned_sales": [t for t in trades if t["code"] == "S" and t["plan"] is False],
                  "unknown_sales": [t for t in trades if t["code"] == "S" and t["plan"] is None]}
        net = None
        discretionary = None
        if traceable and not amended and values_complete:
            net = sum(t["value"] * (1 if t["code"] == "P" else -1) for t in trades)
            if not groups["unknown_sales"]:
                discretionary = sum(t["value"] for t in groups["buys"]) - sum(t["value"] for t in groups["unplanned_sales"])
        windows.append({"months": months, "from": cutoff.isoformat(),
                        "to": today.isoformat(), "groups": groups, "net_value": net,
                        "discretionary_net_value": discretionary, "warnings": list(dict.fromkeys(warnings)),
                        "status": "ok" if traceable and not amended else "sin_datos",
                        "reason": "No hay P/S no derivados, fechados y enlazados en los registros persistidos de esta ventana." if not trades else "La procedencia o las enmiendas impiden un agregado completo."})
    return windows


def recompute_alignment(db: Session, company: Company, *, today: date | None = None) -> ManagementAlignmentSnapshot:
    today = today or date.today()
    facts = list(db.scalars(select(FinancialFact).options(selectinload(FinancialFact.source).load_only(Document.source_url, Document.company_id, Document.metadata_)).where(
        FinancialFact.company_id == company.id, FinancialFact.metric.in_(METRICS), *tenant_filters(db, FinancialFact))))
    splits = list(db.scalars(select(CorporateAction).where(CorporateAction.company_id == company.id,
        CorporateAction.action_type.in_(("split", "reverse_split")), *tenant_filters(db, CorporateAction))))
    rows = load_insider_pairs(db, company.ticker.strip().upper())
    years = dilution_years(facts, company, splits, today)
    windows = insider_windows(rows, today)
    from app.services.research_quality import management_track_record

    payload = {"ticker": company.ticker, "computed_at": datetime.now(UTC).isoformat(), "as_of": today.isoformat(),
               "years": years, "insiders": windows,
               "track_record": management_track_record(years, windows),
               "dilution_reason": "No hay hechos anuales con fuente, fecha, unidad y periodo verificables en la base persistida. La cobertura XBRL puede ser parcial." if not years else None}
    record = db.scalar(select(ManagementAlignmentSnapshot).where(
        ManagementAlignmentSnapshot.company_id == company.id, *tenant_filters(db, ManagementAlignmentSnapshot)))
    if record is None:
        record = ManagementAlignmentSnapshot(company_id=company.id, tenant_id=db.info.get("tenant_id"))
        db.add(record)
    record.payload = payload
    record.version = VERSION
    db.flush()
    return record


def read_alignment(db: Session, company: Company, *, today: date | None = None) -> dict:
    record = db.scalar(select(ManagementAlignmentSnapshot).where(
        ManagementAlignmentSnapshot.company_id == company.id, *tenant_filters(db, ManagementAlignmentSnapshot)))
    if record is None or record.version != VERSION:
        return {"status": "pendiente", "ticker": company.ticker,
                "reason": "El job de agregación todavía no ha generado una instantánea compatible para esta empresa."}
    payload = dict(record.payload)
    if "track_record" not in payload:
        # Instantáneas anteriores: el resumen se deriva de la evidencia
        # ya persistida en el payload, sin recomputar ni inventar.
        from app.services.research_quality import management_track_record

        payload["track_record"] = management_track_record(
            payload.get("years") or [], payload.get("insiders") or []
        )
    computed_date = _date(payload.get("as_of"))
    payload["stale"] = computed_date is None or computed_date < (today or date.today()) - timedelta(days=1)
    return {"status": "ok", **payload}

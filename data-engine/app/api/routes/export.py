"""Annual full export of the private portfolio as CSV, JSON, XLSX or ZIP-CSV.

A safety net: yearly snapshots of transactions, positions, plan metrics,
tax summaries and journal entries, downloadable in one file.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.download_responses import download_responses
from app.api.routes.portfolio import _trade_price_fallbacks
from app.core.config import get_settings
from app.core.csv_safe import csv_safe_cell as _csv_cell
from app.core.database import get_db
from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models import (
    CashBalance,
    Company,
    DecisionJournalEntry,
    PersonalFinanceEntry,
    PlanContribution,
    Position,
    TaxReport,
    ThesisVersion,
    Transaction,
)
from app.services.data_lineage import apply_export_guard, latest_quotes, terms_for_source
from app.services.ibkr_cost_reconciliation import mask_cost_under_review, reconcile_ibkr_costs
from app.services.investment_plan_service import InvestmentPlanService
from app.services.personal_finance_service import (
    PersonalFinanceService,
    entry_payload,
    settings_payload,
)
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService
from app.services.position_value import position_base_value
from app.services.spreadsheet_export import (
    SpreadsheetTooLarge,
    build_csv_zip,
    build_xlsx,
    fiscal_export_currency,
)
from app.services.tax_report_service import (
    TaxReportService,
    sanitize_realized_over_sells,
    sanitize_summary_over_sells,
)

router = APIRouter()


def _num(value) -> float | None:
    """None se queda None (nunca 0): un nulo es 'sin dato', no cero."""
    return float(value) if value is not None else None


@router.get(
    "/{year}",
    response_class=Response,
    responses=download_responses(
        "application/json",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
    ),
)
def export_year(
    year: int,
    format: str = Query(default="json", pattern="^(json|csv|xlsx|zip)$"),
    db: Session = Depends(get_db),
):
    if year < 2000 or year > 2200:
        raise HTTPException(status_code=400, detail="year must be between 2000 and 2200")

    start = date(year, 1, 1)
    end = date(year, 12, 31)

    # LEFT JOIN: intereses, depositos, retiradas y comisiones de cuenta se
    # guardan sin empresa (company_id NULL) y tambien son parte del año.
    transactions = db.execute(
        select(Transaction, Company)
        .outerjoin(Company, Transaction.company_id == Company.id)
        .where(Transaction.trade_date >= start, Transaction.trade_date <= end)
        # Desempate determinista: trade_date solo empata a diario.
        .order_by(Transaction.trade_date, Transaction.created_at, Transaction.id)
    ).all()

    tx_rows = [
        {
            "date": t.trade_date.isoformat(),
            "ticker": company.ticker if company is not None else None,
            "action": t.action,
            "quantity": float(t.quantity),
            "price": float(t.price),
            "fees": float(t.fees),
            "currency": t.currency,
            "external_id": t.external_id,
        }
        for t, company in transactions
    ]

    positions = db.execute(select(Position, Company).join(Company, Position.company_id == Company.id)).all()
    position_list = [position for position, _ in positions]
    # Mismas reglas de veracidad que /portfolio/positions: sin cotizacion real
    # (precio = ultima operacion) la plusvalia es desconocida (A3) y un coste
    # IBKR pendiente de conciliar no se exporta como dato.
    quote_fallbacks = _trade_price_fallbacks(db, position_list)
    cost_checks = reconcile_ibkr_costs(db, position_list)
    # Linaje de derechos: el precio y sus derivados (valor y plusvalía)
    # heredan la licencia de su fuente. Con DATA_LINEAGE_V2 activo, los
    # campos de uso personal o sin derechos acreditados salen a None y se
    # declaran en el bloque data_lineage; sin el flag pasan intactos y el
    # bloqueo se declara igual. Cantidad y coste son datos del usuario y
    # nunca se bloquean.
    lineage_enforced = bool(get_settings().data_lineage_v2)
    quotes = latest_quotes(db, sorted({p.company_id for p in position_list}))
    lineage_blocked: dict[tuple[str, str, str], dict] = {}
    lineage_attributions: set[str] = set()
    position_rows = []
    for p, company in positions:
        held = bool(p.valuation_hold_reason)
        quote_missing = company.id in quote_fallbacks
        pnl_known = not held and not quote_missing and p.average_cost > 0
        row = {
            "ticker": company.ticker,
            "quantity": float(p.quantity),
            "average_cost": _num(p.average_cost),
            "market_price": None if held else float(p.market_price),
            "valuation_hold_reason": p.valuation_hold_reason,
            "quote_missing": quote_missing,
            # Importes nativos (en `currency`) y en divisa base (`base_currency`)
            # por separado: el CSV ponia el valor en base junto a la divisa nativa.
            "market_value_native": None
            if held
            else _num(p.market_value_native if p.market_value_native is not None else p.market_value),
            "cost_basis_native": _num(p.cost_basis_native),
            "unrealized_pnl_native": _num(p.unrealized_pnl) if pnl_known else None,
            # Canonico como /portfolio/positions: suspendida None y
            # derivable GBp/eur con valor, no el ledger crudo.
            "market_value_base": _num(position_base_value(p)),
            "cost_basis_base": _num(p.cost_basis_base),
            "unrealized_pnl_base": _num(p.unrealized_pnl_base) if pnl_known else None,
            "currency": p.currency,
            "base_currency": p.base_currency,
            # as_of opcional: None es 'sin fecha', nunca cadena vacía ni crash.
            "as_of": p.as_of.isoformat() if p.as_of else None,
        }
        mask_cost_under_review(row, cost_checks.get(p.id))
        review = row.pop("cost_reconciliation", None)
        row["cost_review_status"] = review.get("status") if review else None
        quote = quotes.get(p.company_id)
        price_source = quote.source if quote is not None else p.source
        terms = terms_for_source(price_source)
        row["price_source"] = price_source
        row["price_provider"] = terms.provider
        row["price_license_class"] = terms.license_class
        row["price_observed_at"] = (
            quote.date.isoformat() if quote is not None else row["as_of"]
        )
        if terms.attribution:
            lineage_attributions.add(terms.attribution)
        row, blocked = apply_export_guard(
            row,
            dict.fromkeys(
                (
                    "market_price",
                    "market_value_native",
                    "market_value_base",
                    "unrealized_pnl_native",
                    "unrealized_pnl_base",
                ),
                price_source,
            ),
            enforce=lineage_enforced,
        )
        for item in blocked:
            lineage_blocked.setdefault(
                (item["field"], item["provider"], item["reason"]), item
            )
        position_rows.append(row)
    journal_rows = []
    entries = db.scalars(
        select(DecisionJournalEntry)
        .where(
            DecisionJournalEntry.decision_date >= start,
            DecisionJournalEntry.decision_date <= end,
        )
        # Por fecha de decisión, como las operaciones: sin ORDER BY salían en el
        # orden que devolviera la base (un asiento apuntado tarde quedaba al final).
        .order_by(DecisionJournalEntry.decision_date, DecisionJournalEntry.id)
    ).all()
    for entry in entries:
        journal_rows.append(
            {
                "id": entry.id,
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
                "decision_date": entry.decision_date.isoformat(),
                "decision": entry.decision,
                "rationale": entry.rationale,
                "status": entry.status,
                "price": float(entry.price) if entry.price is not None else None,
                "company_id": entry.company_id,
            }
        )

    plan_service = InvestmentPlanService()
    plan = plan_service.get_plan(db)
    yearly_contributions = (
        db.scalars(
            select(PlanContribution)
            .where(
                PlanContribution.plan_id == plan.id,
                PlanContribution.date >= start,
                PlanContribution.date <= end,
            )
            .order_by(PlanContribution.date, PlanContribution.id)
        ).all()
        if plan is not None
        else []
    )
    contributions = [
        {
            "date": c.date.isoformat(),
            # Aportación o retirada (0196): sin kind una retirada exportada
            # parecería dinero entrando.
            "kind": c.kind or "contribution",
            "amount": float(c.amount),
            "currency": c.currency,
            "note": c.note,
        }
        for c in yearly_contributions
    ]

    # Finanzas personales: settings vigente (saldo fuera del bróker y
    # colchón) y los ingresos/gastos del año, del tenant firmado.
    pf_service = PersonalFinanceService()
    pf_settings = pf_service.get_settings(db)
    pf_entries = [
        entry_payload(entry)
        for entry in db.scalars(
            select(PersonalFinanceEntry)
            .where(
                PersonalFinanceEntry.date >= start,
                PersonalFinanceEntry.date <= end,
                *tenant_filters(db, PersonalFinanceEntry),
            )
            .order_by(PersonalFinanceEntry.date, PersonalFinanceEntry.id)
        )
    ]

    tax = None
    tax_error = None
    tax_report = db.scalar(select(TaxReport).where(TaxReport.fiscal_year == year))
    if tax_report is not None:
        summary = sanitize_summary_over_sells(tax_report.summary, tax_report.realized)
        if fiscal_export_currency(summary) == "N/D" and tax_report.base_currency:
            summary["base_currency"] = tax_report.base_currency
        tax = {
            "summary": summary,
            "dividends": tax_report.dividends,
            "realized": sanitize_realized_over_sells(tax_report.realized),
            "misc": tax_report.misc,
        }
    else:
        try:
            tax = TaxReportService().compute_report(db, year)
        except Exception as exc:
            # El error fiscal se propaga en el payload (nunca None
            # silencioso): el consumidor sabe que el bloque tax falta.
            tax_error = f"{type(exc).__name__}: tax computation unavailable"
            tax = {"status": "unavailable", "error": tax_error}

    fx = PortfolioFXService()
    base_currency = fx.base_currency(db)
    exported_at = local_today()

    # Efectivo/deuda (saldo negativo = deuda/margen) convertido a base con
    # tipo fechado y fresco; sin tipo fresco el importe en base es N/D
    # (None), nunca 0 ni convertido con un tipo caducado.
    cash_rows = []
    for cash in db.scalars(
        select(CashBalance).order_by(CashBalance.currency, CashBalance.id)
    ).all():
        provenance = fx.rate_with_provenance(
            db,
            quote_currency=cash.currency,
            base_currency=base_currency,
            as_of=exported_at,
            max_age_days=MAX_FX_AGE_DAYS,
        )
        cash_rows.append(
            {
                "currency": cash.currency,
                "balance": float(cash.balance),
                "balance_base": (
                    float(cash.balance * provenance["rate"]) if provenance else None
                ),
                "fx_rate": float(provenance["rate"]) if provenance else None,
                "fx_rate_date": (
                    provenance["rate_date"].isoformat()
                    if provenance and provenance["rate_date"]
                    else None
                ),
                "source": cash.source,
                "as_of": cash.as_of.isoformat() if cash.as_of else None,
            }
        )

    # Última versión de tesis por empresa (la hoja Tesis no mezcla versiones).
    thesis_rows = []
    seen_companies: set[int] = set()
    thesis_versions = db.execute(
        select(ThesisVersion, Company)
        .join(Company, ThesisVersion.company_id == Company.id)
        .order_by(Company.ticker, ThesisVersion.version.desc(), ThesisVersion.id.desc())
    ).all()
    for thesis, company in thesis_versions:
        if company.id in seen_companies:
            continue
        seen_companies.add(company.id)
        thesis_rows.append(
            {
                "ticker": company.ticker,
                "version": thesis.version,
                "status": thesis.status,
                "rating": thesis.rating,
                "current_price": _num(thesis.current_price),
                "bear_value": _num(thesis.bear_value),
                "base_value": _num(thesis.base_value),
                "bull_value": _num(thesis.bull_value),
                "expected_value": _num(thesis.expected_value),
                "scenario_probabilities": thesis.scenario_probabilities,
                "hypothesis": thesis.hypothesis,
                "invalidation_criteria": thesis.invalidation_criteria,
                "valuation_basis": thesis.valuation_basis,
                "updated_at": thesis.updated_at.isoformat() if thesis.updated_at else None,
            }
        )

    payload = {
        "year": year,
        "exported_at": exported_at.isoformat(),
        "base_currency": base_currency,
        "transactions": tx_rows,
        "positions": position_rows,
        "cash_balances": cash_rows,
        "theses": thesis_rows,
        "plan_contributions": contributions,
        "personal_finance_settings": (
            settings_payload(pf_settings) if pf_settings else None
        ),
        "personal_finance_entries": pf_entries,
        "tax": tax,
        "journal_entries": journal_rows,
        "data_lineage": {
            "export_guard_enforced": lineage_enforced,
            "blocked_fields": sorted(
                lineage_blocked.values(),
                key=lambda item: (item["field"], item["provider"]),
            ),
            "attributions": sorted(lineage_attributions),
        },
    }

    if format in ("xlsx", "zip"):
        try:
            content = build_xlsx(payload) if format == "xlsx" else build_csv_zip(payload)
        except SpreadsheetTooLarge as exc:
            # Límite honesto y visible: 413 con el motivo, sin fichero parcial.
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        media_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            if format == "xlsx"
            else "application/zip"
        )
        return StreamingResponse(
            io.BytesIO(content),
            media_type=media_type,
            headers={
                "Content-Disposition": (
                    f'attachment; filename="gerarai-export-{year}.{format}"'
                )
            },
        )

    if format == "json":
        content = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
        return StreamingResponse(
            io.BytesIO(content.encode("utf-8")),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="gerarai-export-{year}.json"'},
        )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["type", "date", "ticker", "value1", "value2", "value3", "value4", "value5"])
    for row in tx_rows:
        writer.writerow(
            [
                _csv_cell(cell)
                for cell in [
                    "transaction",
                    row["date"],
                    row["ticker"],
                    row["action"],
                    row["quantity"],
                    row["price"],
                    row["currency"],
                    row["fees"],
                ]
            ]
        )
    for row in position_rows:
        writer.writerow(
            [
                _csv_cell(cell)
                for cell in [
                    "position",
                    row["as_of"],
                    row["ticker"],
                    row["quantity"],
                    row["average_cost"],
                    row["market_value_native"],
                    row["currency"],
                    row["unrealized_pnl_native"],
                ]
            ]
        )
    for row in contributions:
        writer.writerow(
            [
                _csv_cell(cell)
                for cell in [
                    "contribution",
                    row["date"],
                    "",
                    row["amount"],
                    row["currency"],
                    row["note"],
                    "",
                    row["kind"],
                ]
            ]
        )
    if pf_settings is not None:
        writer.writerow(
            [
                _csv_cell(cell)
                for cell in [
                    "personal_finance_settings",
                    pf_settings.balance_date.isoformat(),
                    "",
                    float(pf_settings.outside_broker_balance),
                    pf_settings.currency,
                    float(pf_settings.essential_monthly),
                    pf_settings.cushion_months,
                    "",
                ]
            ]
        )
    for row in pf_entries:
        writer.writerow(
            [
                _csv_cell(cell)
                for cell in [
                    "personal_finance_entry",
                    row["date"],
                    row["category"],
                    row["amount"],
                    row["currency"],
                    row["note"],
                    row["kind"],
                    "essential" if row["essential"] else "",
                ]
            ]
        )
    # Journal export must retain decisions in CSV too, including free text.
    # Keep the existing eight-column schema: date, company id, decision,
    # rationale, status, price and entry id. Text uses the same formula guard.
    for row in journal_rows:
        writer.writerow(
            [
                _csv_cell(cell)
                for cell in [
                    "journal",
                    row["decision_date"],
                    row["company_id"],
                    row["decision"],
                    row["rationale"],
                    row["status"],
                    row["price"],
                    row["id"],
                ]
            ]
        )
    # Fiscalidad tambien en CSV plano: antes el bloque tax del JSON/XLSX/ZIP
    # se omitia en silencio y los formatos parecian equivalentes. Mismo
    # esquema de 8 columnas; N/D explicito, nunca 0 inventado.
    tax_block = tax if isinstance(tax, dict) else {}
    if tax_block.get("status") == "unavailable" or tax_block.get("error"):
        writer.writerow([_csv_cell(c) for c in [
            "tax_status", year, "", "unavailable",
            str(tax_block.get("error") or "sin detalle"), "", "", "",
        ]])
    else:
        summary = tax_block.get("summary") if isinstance(tax_block.get("summary"), dict) else {}
        fiscal_currency = fiscal_export_currency(summary)
        # Los bloques conservan la divisa nativa de la fila en value3; esta
        # fila identifica sin ambigüedad la unidad de sus columnas *_base.
        writer.writerow([_csv_cell(c) for c in [
            "tax_summary", year, "", "base_currency", fiscal_currency, "", "", "",
        ]])
        for key in ("total_dividends_base", "total_withholding_base",
                    "total_realized_gain_base", "total_blocked_loss_base",
                    "net_taxable_base", "method", "fiscal_disclaimer"):
            if key in summary:
                writer.writerow([_csv_cell(c) for c in [
                    "tax_summary", year, "", key,
                    summary.get(key) if summary.get(key) is not None else "N/D",
                    fiscal_currency, "", "",
                ]])
        for row in tax_block.get("dividends") or []:
            if isinstance(row, dict):
                writer.writerow([_csv_cell(c) for c in [
                    "tax_dividend", year, row.get("ticker") or "",
                    row.get("dividends_base") if row.get("dividends_base") is not None else "N/D",
                    row.get("withholding_base") if row.get("withholding_base") is not None else "N/D",
                    row.get("currency") or "", row.get("dividends_native"), row.get("withholding_native"),
                ]])
        for row in tax_block.get("realized") or []:
            if isinstance(row, dict):
                writer.writerow([_csv_cell(c) for c in [
                    "tax_realized", year, row.get("ticker") or "",
                    row.get("gain_base") if row.get("gain_base") is not None else "N/D",
                    row.get("blocked_loss_base") if row.get("blocked_loss_base") is not None else "N/D",
                    row.get("currency") or "", row.get("proceeds_native"), row.get("cost_native"),
                ]])
    output.seek(0)
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="gerarai-export-{year}.csv"'},
    )

"""Planificador composicional de 2 niveles sobre ``ReadRegistry``.

Resuelve consultas multi-dominio que una sola rama determinista de Tier 1
recortaba o no combinaba:
- Rotación / swap de cartera (``si vendo X para comprar Y``: IRPF + what-if + tesis + principios).
- Abogado del diablo pre-operación (``abogado del diablo`` / ``antes de comprar/vender``).
- «Consejo de Gestores» (``qué dirían [gestores] sobre [ticker]``).
- Consultas explícitamente multi-dominio (>= 2 dominios distintos).

Contrato de seguridad y veracidad:
- Todas las herramientas son de SOLO LECTURA y están registradas en
  ``ReadRegistry`` con esquemas Pydantic estrictos (``extra="forbid"``),
  tope de 32 KB por respuesta, ``as_of`` con zona horaria y aislamiento de tenant.
- Máximo 1 paso de planificación (determinista en patrones conocidos o 1
  llamada ``tool_calling`` con tope de 4 herramientas) -> ejecución paralela
  -> 1 respuesta sintetizada separando ``OFICIAL`` / ``INFERIDO`` / ``SIN_DATOS``.
- Degradación determinista offline cuando el proveedor LLM está deshabilitado o falla.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets
from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.llm import LLMRequest, Message, ToolCall
from app.llm.adapters import DisabledProvider
from app.llm.base import LLMProvider
from app.models import (
    AlertRule,
    Catalyst,
    Claim,
    Company,
    DecisionLesson,
    FinancialFact,
    InsiderTransaction,
    InvestmentPrinciple,
    ManagementPromise,
    MarketPrice,
    Position,
    ThesisVersion,
)
from app.models.entities import Form144Notice
from app.schemas import ChatResponse, SynthesisSection
from app.services.chat_synthesis_service import _SECRET_RE, _ungrounded_figures
from app.services.claim_drift import thesis_claim_drift
from app.services.company_catalog import all_companies
from app.services.company_resolver import resolve_company
from app.services.debt_leases_service import build_debt_leases
from app.services.fair_value_service import resolve_fair_value
from app.services.filing_thesis_audit import FilingThesisAuditService
from app.services.margin_trend_service import build_margin_trend
from app.services.market_snapshot_service import latest_snapshot
from app.services.memory_service import MemoryService
from app.services.moat_service import MoatService
from app.services.non_recurring_service import build_non_recurring
from app.services.politician_trades import ticker_trades
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService
from app.services.portfolio_whatif_service import (
    PortfolioWhatIfService,
    WhatIfError,
    WhatIfModification,
)
from app.services.position_value import position_base_value
from app.services.public_contracts_service import PUBLIC_CONTRACT_SOURCES
from app.services.read_tool_registry import (
    COMPOSITIONAL_ALLOWED,
    ReadContext,
    ReadRegistry,
    ReadResult,
    bounded_read_result,
)
from app.services.red_flags_service import compute_red_flags
from app.services.sale_simulation import repurchase_deadline, simulate_fifo_sale
from app.services.schedule13dg_service import filings_for_ticker
from app.services.short_positions_service import read_shorts
from app.services.tax_irpf_filing import calculate_savings_tax
from app.services.tax_repurchase import LISTED_REPURCHASE_RULE, UNLISTED_REPURCHASE_RULE
from app.services.thesis_invalidation_rules import normalize_rules
from app.services.unified_retrieval import retrieve_unified
from app.services.work_product_service import WorkProductService
from app.valuation.currency import normalize_currency

logger = logging.getLogger(__name__)

MAX_TOOLS_PER_PLAN = 4
_TICKER_PATTERN = r"^[A-Z0-9][A-Z0-9.^:-]*$"

# --- Esquemas estrictos de entrada por herramienta --------------------------


class SaleTaxArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    ticker: str = Field(min_length=1, max_length=24, pattern=_TICKER_PATTERN)
    quantity: float | None = Field(default=None, gt=0)
    sale_price: float | None = Field(default=None, gt=0)


class WhatIfLegArg(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    ticker: str = Field(min_length=1, max_length=24, pattern=_TICKER_PATTERN)
    action: Literal["sell", "contribute", "buy"]
    quantity: float = Field(gt=0)
    price: float | None = Field(default=None, gt=0)


class PortfolioWhatIfArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    legs: list[WhatIfLegArg] = Field(min_length=1, max_length=2)


class TickerLimitArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    ticker: str = Field(min_length=1, max_length=24, pattern=_TICKER_PATTERN)
    limit: int = Field(default=8, ge=1, le=50)


class PrinciplesLessonsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    ticker: str | None = Field(default=None, min_length=1, max_length=24, pattern=_TICKER_PATTERN)
    query: str | None = Field(default=None, max_length=300)
    limit: int = Field(default=8, ge=1, le=50)


class KnowledgeRagArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    query: str = Field(min_length=2, max_length=400)
    corpus: Literal["any", "public", "private"] = "any"
    limit: int = Field(default=6, ge=1, le=20)


class MacroRegimeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    query: str | None = Field(default=None, max_length=300)
    limit: int = Field(default=8, ge=1, le=20)


class WorkProductArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    product_type: Literal[
        "one_page_memo",
        "full_thesis",
        "earnings_review",
        "valuation_memo",
        "capital_allocation_analysis",
        "comparables",
        "portfolio_review",
        "risk_report",
    ] = "one_page_memo"
    ticker: str | None = Field(default=None, min_length=1, max_length=24, pattern=_TICKER_PATTERN)
    years: int = Field(default=10, ge=1, le=20)


TOOL_ARGUMENT_MODELS: dict[str, type[BaseModel]] = {
    "simulate_sale_tax": SaleTaxArgs,
    "simulate_portfolio_whatif": PortfolioWhatIfArgs,
    "company_profile_bundle": TickerLimitArgs,
    "company_signals": TickerLimitArgs,
    "thesis_and_drift": TickerLimitArgs,
    "user_principles_and_lessons": PrinciplesLessonsArgs,
    "search_knowledge_rag": KnowledgeRagArgs,
    "macro_and_regime": MacroRegimeArgs,
    "generate_work_product": WorkProductArgs,
}

TOOL_DESCRIPTIONS: dict[str, str] = {
    "simulate_sale_tax": "Simula IRPF FIFO y la ventana de recompra aplicable al vender una posición en cartera.",
    "simulate_portfolio_whatif": "Simula impacto de 1 o 2 movimientos (p. ej. venta A + compra B) en pesos, HHI y exposiciones.",
    "company_profile_bundle": "Resumen de hechos financieros, moat, red flags, deuda/leasing, márgenes y valor justo.",
    "company_signals": "Señales guardadas: catalizadores, promesas, cortos, políticos, contratos públicos, insiders y 13D/G.",
    "thesis_and_drift": "Tesis vigente, reglas de invalidación, deriva de claims y auditoría frente al último filing.",
    "user_principles_and_lessons": "Principios de inversión aprobados, lecciones de decisión y memoria del usuario.",
    "search_knowledge_rag": "Búsqueda en biblioteca/RAG unificado (doctrina y documentos propios).",
    "macro_and_regime": "Último snapshot guardado de régimen de mercado (FRED, HMM, VIX, curva, concentración).",
    "generate_work_product": "Vista previa de solo lectura de un entregable (memo, revisión o informe).",
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _num(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _tenant_int(db: Session, context: ReadContext) -> int | None:
    session_tenant = db.info.get("tenant_id")
    if type(session_tenant) is int and session_tenant > 0:
        if str(session_tenant) != context.tenant_id:
            return None
        return session_tenant
    try:
        parsed = int(context.tenant_id)
        return parsed if parsed > 0 else None
    except ValueError:
        return None


def _resolve_company_safe(db: Session, ticker: str | None) -> Company | None:
    if not ticker:
        return None
    return resolve_company(db, ticker.strip().upper())


# Los builders canónicos no devuelven "ok": cada uno tiene su propio
# vocabulario de status. La procedencia es el status real cuando hay datos.
_DATA_STATUSES = {"OFICIAL", "DERIVADO"}


def _provenance(payload: dict | None) -> str:
    status = (payload or {}).get("status")
    return status if status in _DATA_STATUSES else "SIN_DATOS"


# --- Constructor del registro cerrado de lectura ----------------------------


def build_compositional_registry(
    db: Session,
    *,
    expected_tenant_id: str,
    expected_user_id: str,
) -> ReadRegistry:
    """Construye ``ReadRegistry`` con las 9 herramientas de solo lectura."""

    def authorize(context: ReadContext, _name: str, _args: Any) -> bool:
        return (
            context.tenant_id == expected_tenant_id
            and context.principal_id == expected_user_id
        )

    async def handle_simulate_sale_tax(context: ReadContext, args: SaleTaxArgs) -> ReadResult:
        now = _utc_now()
        company = _resolve_company_safe(db, args.ticker)
        tenant_id = _tenant_int(db, context)
        if company is None or tenant_id is None:
            return bounded_read_result(
                source_id=f"tax_sim:{args.ticker}",
                as_of=now,
                data={
                    "ticker": args.ticker,
                    "status": "SIN_DATOS",
                    "provenance": "SIN_DATOS",
                    "reason": "Compañía o contexto de tenant no disponible.",
                },
            )
        pos = db.scalar(
            select(Position)
            .where(
                *tenant_filters(db, Position),
                Position.tenant_id == tenant_id,
                Position.company_id == company.id,
                Position.quantity > 0,
            )
            .order_by(desc(Position.as_of))
            .limit(1)
        )
        if pos is None:
            return bounded_read_result(
                source_id=f"tax_sim:{company.ticker}",
                as_of=now,
                data={
                    "ticker": company.ticker,
                    "status": "SIN_DATOS",
                    "provenance": "SIN_DATOS",
                    "reason": f"No tienes posición abierta en {company.ticker}.",
                },
            )
        held = Decimal(str(pos.quantity))
        qty = Decimal(str(args.quantity)) if args.quantity is not None else held
        if qty > held:
            return bounded_read_result(
                source_id=f"tax_sim:{company.ticker}",
                as_of=now,
                data={
                    "ticker": company.ticker,
                    "status": "SIN_DATOS",
                    "provenance": "SIN_DATOS",
                    "held_quantity": float(held),
                    "requested_quantity": float(qty),
                    "reason": f"La cantidad solicitada ({qty}) supera tu posición ({held}).",
                },
            )
        today = local_today()
        fifo = simulate_fifo_sale(
            db,
            tenant_id=tenant_id,
            company_id=company.id,
            quantity=qty,
            held_quantity=held,
            sale_date=today,
        )
        # Sin upper(): «GBp» son peniques y el precio de venta viene en la
        # unidad de cotizacion; fundirlo con «GBP» aplicaba el tipo de la
        # libra a peniques (venta x100, IRPF absurdo). El FX ya devuelve el
        # tipo por unidad tal cual (por penique), y cost_eur_dgt espera la
        # divisa en su unidad original con ese mismo tipo.
        sale_ccy = (pos.currency or company.currency or "EUR").strip()
        sale_major, sale_divisor = normalize_currency(sale_ccy)
        sale_value_eur: Decimal | None = None
        if args.sale_price is not None:
            if sale_major == "EUR":
                sale_value_eur = Decimal(str(args.sale_price)) * qty / sale_divisor
            elif sale_major is not None:
                fx_table = PortfolioFXService().fx_table(
                    db, currencies={sale_ccy}, base_currency="EUR", as_of_max=today
                )
                rate = PortfolioFXService().rate_from_table(
                    fx_table, quote_currency=sale_ccy, base_currency="EUR", as_of=today,
                    max_age_days=MAX_FX_AGE_DAYS,
                )
                if rate is not None:
                    sale_value_eur = Decimal(str(args.sale_price)) * qty * rate
        else:
            # Valor canonico en euros (la de Cartera): eur->EUR exacto,
            # suspendida desconocida y un ledger en otra divisa no se
            # rotula como euros.
            canonical_eur = position_base_value(pos, "EUR")
            if canonical_eur is not None:
                sale_value_eur = canonical_eur * (qty / held)

        cost_eur: Decimal | None = None
        method = "fifo"
        if fifo is not None:
            sale_rate = (
                (sale_value_eur / (Decimal(str(args.sale_price)) * qty))
                if (args.sale_price is not None and sale_value_eur is not None)
                else None
            )
            cost_eur = fifo.cost_eur_dgt(sale_ccy, sale_rate) if sale_rate is not None else fifo.cost_eur
        base_major, base_divisor = normalize_currency(pos.base_currency or "EUR")
        if cost_eur is None and pos.cost_basis_base is not None and base_major == "EUR":
            cost_eur = Decimal(str(pos.cost_basis_base)) / base_divisor * (qty / held)
            method = "coste_medio"

        if sale_value_eur is None or cost_eur is None:
            return bounded_read_result(
                source_id=f"position:{pos.id}",
                as_of=now,
                data={
                    "ticker": company.ticker,
                    "status": "SIN_DATOS",
                    "provenance": "SIN_DATOS",
                    "held_quantity": float(held),
                    "sell_quantity": float(qty),
                    "reason": "Falta valoración o coste en euros para calcular el IRPF.",
                },
            )
        gain_eur = sale_value_eur - cost_eur
        tax_eur = calculate_savings_tax(gain_eur, today.year) if gain_eur > 0 else Decimal("0")
        rule = fifo.wash_sale_rule if fifo is not None and method == "fifo" else None
        repurchase = {
            "status": "classified" if rule else "pending",
            "rule": rule,
            "blocking_qty": float(fifo.blocking_qty) if fifo is not None and rule else None,
            "blocking_dates": [d.isoformat() for d in fifo.blocking_dates] if fifo is not None and rule else [],
            "repurchase_deadline": repurchase_deadline(today, rule).isoformat() if rule else None,
        }
        return bounded_read_result(
            source_id=f"position:{pos.id}",
            as_of=now,
            data={
                "ticker": company.ticker,
                "status": "ok",
                "provenance": "INFERIDO",
                "method": method,
                "held_quantity": float(held),
                "sell_quantity": float(qty),
                "sale_value_eur": round(float(sale_value_eur), 2),
                "cost_eur": round(float(cost_eur), 2),
                "gain_or_loss_eur": round(float(gain_eur), 2),
                "estimated_irpf_eur": round(float(tax_eur), 2),
                "repurchase": repurchase,
                **({"two_month_rule": {k: repurchase[k] for k in ("blocking_qty", "blocking_dates", "repurchase_deadline")}}
                   if rule == LISTED_REPURCHASE_RULE else {}),
            },
        )

    async def handle_simulate_whatif(_context: ReadContext, args: PortfolioWhatIfArgs) -> ReadResult:
        now = _utc_now()
        mods = [
            WhatIfModification(
                ticker=leg.ticker.upper(),
                action=leg.action,
                quantity=Decimal(str(leg.quantity)),
                price=Decimal(str(leg.price)) if leg.price is not None else None,
            )
            for leg in args.legs
        ]
        try:
            sim = PortfolioWhatIfService().simulate(db, modifications=mods)
        except WhatIfError as exc:
            return bounded_read_result(
                source_id="portfolio_whatif:error",
                as_of=now,
                data={
                    "status": "SIN_DATOS",
                    "provenance": "SIN_DATOS",
                    # El motivo llega al LLM y a la UI: redactado como en
                    # knowledge_library_service, nunca str(exc) en crudo.
                    "reason": redact_secrets(str(exc))[:500],
                },
            )
        cur = sim["current"]
        hyp = sim["hypothetical"]
        cur_weights = cur["concentration"]["weights"]
        hyp_weights = hyp["concentration"]["weights"]
        all_tickers = sorted(set(cur_weights) | set(hyp_weights))
        weight_deltas = {
            t: {
                "before": round(cur_weights.get(t, 0.0), 4),
                "after": round(hyp_weights.get(t, 0.0), 4),
                "delta": round(hyp_weights.get(t, 0.0) - cur_weights.get(t, 0.0), 4),
            }
            for t in all_tickers
        }
        return bounded_read_result(
            source_id=f"portfolio_whatif:{sim['fingerprint'][:16]}",
            as_of=now,
            data={
                "status": "ok",
                "provenance": "INFERIDO",
                "base_currency": sim["base_currency"],
                "modifications": sim["modifications"],
                "total_value_before": cur["total_value_base"],
                "total_value_after": hyp["total_value_base"],
                "hhi_before": round(cur["concentration"]["herfindahl"], 4),
                "hhi_after": round(hyp["concentration"]["herfindahl"], 4),
                "top_1_before": round(cur["concentration"]["top_1"], 4),
                "top_1_after": round(hyp["concentration"]["top_1"], 4),
                "weight_deltas": weight_deltas,
                "exposures_before": cur["exposures"],
                "exposures_after": hyp["exposures"],
                "valuation_sin_datos": hyp["valuation_sin_datos"],
                "limitations": sim["limitations"],
            },
        )

    async def handle_company_profile(_context: ReadContext, args: TickerLimitArgs) -> ReadResult:
        now = _utc_now()
        company = _resolve_company_safe(db, args.ticker)
        if company is None:
            return bounded_read_result(
                source_id=f"company:{args.ticker}",
                as_of=now,
                data={"ticker": args.ticker, "status": "SIN_DATOS", "provenance": "SIN_DATOS"},
            )
        facts = list(
            db.scalars(
                select(FinancialFact)
                .where(*tenant_filters(db, FinancialFact), FinancialFact.company_id == company.id)
                .order_by(desc(FinancialFact.fiscal_year), desc(FinancialFact.id))
                .limit(args.limit * 2)
            ).all()
        )
        seen_metrics: dict[str, dict[str, Any]] = {}
        for f in facts:
            if f.metric not in seen_metrics:
                # market_cap no: su selección es la canónica (A21), no la
                # primera fila por fiscal_year/id de este barrido (un hecho
                # viejo reingerido ganaba a la cap de ficha/watchlist).
                if f.metric == "market_cap":
                    continue
                seen_metrics[f.metric] = {
                    "metric": f.metric,
                    "value": _num(f.value),
                    "unit": f.unit,
                    "period": f.period,
                    "source_type": f.source_type,
                    "provenance": "OFICIAL" if f.is_reported else "INFERIDO",
                    "citation": f"financial_fact:{f.id}",
                }
        from app.services.derived_market_cap_service import canonical_cap_fact_readonly

        tenant_id = db.info.get("tenant_id")
        cap_fact = canonical_cap_fact_readonly(
            db, company, tenant_id=tenant_id if isinstance(tenant_id, int) else None
        )
        if cap_fact is not None:
            seen_metrics["market_cap"] = {
                "metric": "market_cap",
                "value": _num(cap_fact.value),
                "unit": cap_fact.unit,
                "period": cap_fact.period,
                "source_type": cap_fact.source_type,
                "provenance": "OFICIAL" if cap_fact.is_reported else "INFERIDO",
                "citation": f"financial_fact:{cap_fact.id}",
            }
        price = db.scalar(
            select(MarketPrice)
            .where(MarketPrice.company_id == company.id)
            .order_by(desc(MarketPrice.date))
            .limit(1)
        )

        def _safe_call(fn, default):
            try:
                return fn()
            except Exception as exc:  # noqa: BLE001 - subservicio opcional no rompe bundle
                logger.debug("company_profile subservice error: %s", type(exc).__name__)
                return default

        moat = _safe_call(lambda: MoatService().read(db, company), {"status": "SIN_DATOS"})
        red_flags = _safe_call(lambda: compute_red_flags(db, company), {"status": "SIN_DATOS"})
        debt_leases = _safe_call(lambda: build_debt_leases(db, company), {"status": "SIN_DATOS"})
        non_recurring = _safe_call(lambda: build_non_recurring(db, company), {"status": "SIN_DATOS"})
        margin_trend = _safe_call(lambda: build_margin_trend(db, company), {"status": "SIN_DATOS"})
        fair_value = _safe_call(lambda: resolve_fair_value(db, company), {"status": "SIN_DATOS"})

        return bounded_read_result(
            source_id=f"company:{company.ticker}",
            as_of=now,
            data={
                "ticker": company.ticker,
                "name": company.name,
                "sector": company.sector,
                "currency": company.currency,
                "status": "ok" if (seen_metrics or price) else "SIN_DATOS",
                "provenance": "OFICIAL" if (seen_metrics or price) else "SIN_DATOS",
                "latest_price": (
                    {
                        "close": _num(price.close),
                        "date": price.date.isoformat(),
                        "source": price.source,
                        "provenance": "OFICIAL",
                    }
                    if price is not None
                    else {"status": "SIN_DATOS", "provenance": "SIN_DATOS"}
                ),
                "financial_facts": list(seen_metrics.values())[: args.limit],
                "moat": {"aggregate_strength": moat.get("aggregate_strength"), "provenance": "INFERIDO"},
                "red_flags": {
                    "flags_count": len(red_flags.get("flags") or []) if isinstance(red_flags, dict) else 0,
                    "flags": (red_flags.get("flags") or [])[:5] if isinstance(red_flags, dict) else [],
                    "provenance": "OFICIAL" if isinstance(red_flags, dict) and red_flags.get("flags") else "SIN_DATOS",
                },
                "debt_leases": {
                    "status": debt_leases.get("status", "SIN_DATOS"),
                    "date": debt_leases.get("date"),
                    "period_kind": debt_leases.get("period_kind"),
                    "parts": debt_leases.get("parts") or {},
                    "provenance": _provenance(debt_leases),
                },
                "non_recurring": {
                    "status": non_recurring.get("status", "SIN_DATOS"),
                    "provenance": _provenance(non_recurring),
                },
                "margin_trend": {
                    "status": margin_trend.get("status", "SIN_DATOS"),
                    "provenance": _provenance(margin_trend),
                },
                "fair_value": fair_value if isinstance(fair_value, dict) else {"status": "SIN_DATOS"},
            },
        )

    async def handle_company_signals(_context: ReadContext, args: TickerLimitArgs) -> ReadResult:
        now = _utc_now()
        company = _resolve_company_safe(db, args.ticker)
        if company is None:
            return bounded_read_result(
                source_id=f"signals:{args.ticker}",
                as_of=now,
                data={"ticker": args.ticker, "status": "SIN_DATOS", "provenance": "SIN_DATOS"},
            )
        catalysts = list(
            db.scalars(
                select(Catalyst)
                .where(
                    *tenant_filters(db, Catalyst),
                    Catalyst.company_id == company.id,
                    Catalyst.status == "open",
                )
                .order_by(Catalyst.due_date.is_(None), Catalyst.due_date.asc())
                .limit(args.limit)
            ).all()
        )
        promises = list(
            db.scalars(
                select(ManagementPromise)
                .where(*tenant_filters(db, ManagementPromise), ManagementPromise.company_id == company.id)
                .order_by(desc(ManagementPromise.promise_date), desc(ManagementPromise.id))
                .limit(args.limit)
            ).all()
        )
        insiders = list(
            db.scalars(
                select(InsiderTransaction)
                .where(
                    *tenant_filters(db, InsiderTransaction),
                    InsiderTransaction.issuer_ticker == company.ticker,
                )
                .order_by(desc(InsiderTransaction.tx_date), desc(InsiderTransaction.id))
                .limit(args.limit)
            ).all()
        )
        form144 = list(
            db.scalars(
                select(Form144Notice)
                .where(
                    *tenant_filters(db, Form144Notice),
                    Form144Notice.issuer_ticker == company.ticker,
                )
                .order_by(desc(Form144Notice.filing_date), desc(Form144Notice.id))
                .limit(args.limit)
            ).all()
        )
        shorts = read_shorts(db, company)
        politicians = ticker_trades(db, company.ticker, limit=min(args.limit, 10))
        dg_payload = filings_for_ticker(db, company.ticker, limit=args.limit)
        dg_filings = list((dg_payload or {}).get("filings") or [])
        latest_thesis = db.scalar(
            select(ThesisVersion)
            .where(*tenant_filters(db, ThesisVersion), ThesisVersion.company_id == company.id)
            .order_by(desc(ThesisVersion.version))
            .limit(1)
        )
        public_contracts = [
            item
            for item in (latest_thesis.catalysts or [] if latest_thesis else [])
            if isinstance(item, dict) and item.get("source") in PUBLIC_CONTRACT_SOURCES
        ][: args.limit]
        has_any = bool(
            catalysts
            or promises
            or insiders
            or form144
            or (shorts or {}).get("status") in {"available", "stale"}
            or (politicians or {}).get("trades_total")
            or dg_filings
            or public_contracts
        )
        return bounded_read_result(
            source_id=f"signals:{company.ticker}",
            as_of=now,
            data={
                "ticker": company.ticker,
                "status": "ok" if has_any else "SIN_DATOS",
                "provenance": "OFICIAL" if has_any else "SIN_DATOS",
                "catalysts": [
                    {
                        "title": c.title,
                        "type": c.catalyst_type,
                        "due_date": c.due_date.isoformat() if c.due_date else None,
                        "materiality": c.materiality_score,
                    }
                    for c in catalysts
                ],
                "promises": [
                    {
                        "promise": p.promise,
                        "status": p.status,
                        "expected_period": p.expected_period,
                        "promise_date": p.promise_date.isoformat() if p.promise_date else None,
                    }
                    for p in promises
                ],
                "shorts": shorts,
                "politician_trades": {
                    "status": politicians.get("status"),
                    "trades_total": politicians.get("trades_total"),
                    "buys": politicians.get("buys"),
                    "sells": politicians.get("sells"),
                },
                "public_contracts": public_contracts,
                "insiders": [
                    {
                        "insider": t.insider,
                        "code": t.code,
                        "shares": _num(t.shares),
                        "tx_date": str(t.tx_date) if t.tx_date else None,
                    }
                    for t in insiders
                ],
                "schedule_13dg": dg_filings[: args.limit],
                "form_144": [
                    {
                        "seller": f.seller_name,
                        "shares_to_sell": _num(f.shares_to_sell),
                        "filing_date": str(f.filing_date) if f.filing_date else None,
                    }
                    for f in form144
                ],
            },
        )

    async def handle_thesis_and_drift(_context: ReadContext, args: TickerLimitArgs) -> ReadResult:
        now = _utc_now()
        company = _resolve_company_safe(db, args.ticker)
        if company is None:
            return bounded_read_result(
                source_id=f"thesis:{args.ticker}",
                as_of=now,
                data={"ticker": args.ticker, "status": "SIN_DATOS", "provenance": "SIN_DATOS"},
            )
        thesis = db.scalar(
            select(ThesisVersion)
            .where(*tenant_filters(db, ThesisVersion), ThesisVersion.company_id == company.id)
            .order_by(desc(ThesisVersion.status == "published"), desc(ThesisVersion.version))
            .limit(1)
        )
        rules: list[dict[str, Any]] = []
        drift: list[dict[str, Any]] = []
        if thesis is not None:
            try:
                rules = normalize_rules(thesis.invalidation_rules or [])
            except ValueError:
                rules = []
            drift = thesis_claim_drift(db, thesis)
        alert_rules = list(
            db.scalars(
                select(AlertRule)
                .where(*tenant_filters(db, AlertRule), AlertRule.company_id == company.id)
                .limit(args.limit)
            ).all()
        )
        claims = list(
            db.scalars(
                select(Claim)
                .where(*tenant_filters(db, Claim), Claim.company_id == company.id)
                .order_by(desc(Claim.materiality_score), desc(Claim.id))
                .limit(args.limit)
            ).all()
        )
        audit_verdict = (
            FilingThesisAuditService().audit(db, company)
            if db.info.get("tenant_id") is not None
            else {"status": "SIN_DATOS"}
        )
        return bounded_read_result(
            source_id=f"thesis:{thesis.id}" if thesis else f"thesis:{company.ticker}",
            as_of=now,
            data={
                "ticker": company.ticker,
                "status": "ok" if (thesis or claims or audit_verdict.get("status") != "SIN_DATOS") else "SIN_DATOS",
                "provenance": "INFERIDO" if thesis else "SIN_DATOS",
                "thesis": (
                    {
                        "id": thesis.id,
                        "version": thesis.version,
                        "status": thesis.status,
                        "rating": thesis.rating,
                        "executive_summary": thesis.executive_summary,
                        "bear_value": _num(thesis.bear_value),
                        "base_value": _num(thesis.base_value),
                        "bull_value": _num(thesis.bull_value),
                        "margin_of_safety": _num(thesis.margin_of_safety),
                    }
                    if thesis is not None
                    else None
                ),
                "invalidation_rules": rules,
                "alert_rules": [
                    {
                        "name": r.name,
                        "rule_type": r.rule_type,
                        "condition": r.condition,
                        "target": r.target,
                    }
                    for r in alert_rules
                ],
                "claim_drift": drift,
                "claims": [
                    {"statement": c.statement, "status": c.status, "confidence": _num(c.confidence)}
                    for c in claims
                ],
                "filing_audit": audit_verdict,
            },
        )

    async def handle_user_principles_and_lessons(
        _context: ReadContext, args: PrinciplesLessonsArgs
    ) -> ReadResult:
        now = _utc_now()
        company = _resolve_company_safe(db, args.ticker) if args.ticker else None
        principles = list(
            db.scalars(
                select(InvestmentPrinciple)
                .where(*tenant_filters(db, InvestmentPrinciple), InvestmentPrinciple.status == "approved")
                .order_by(desc(InvestmentPrinciple.confidence), desc(InvestmentPrinciple.id))
                .limit(30)
            ).all()
        )
        if company is not None:
            principles = [
                p
                for p in principles
                if not p.applies_to_company_ids or company.id in (p.applies_to_company_ids or [])
            ]
        lessons_stmt = select(DecisionLesson).where(*tenant_filters(db, DecisionLesson))
        if company is not None:
            lessons_stmt = lessons_stmt.where(
                (DecisionLesson.company_id == company.id) | DecisionLesson.company_id.is_(None)
            )
        lessons = list(
            db.scalars(
                lessons_stmt.order_by(desc(DecisionLesson.created_at), desc(DecisionLesson.id)).limit(
                    args.limit
                )
            ).all()
        )
        memories = MemoryService().retrieve(
            db,
            args.query or (company.ticker if company else ""),
            company=company,
            scope="company" if company else "portfolio",
            limit=min(args.limit, 6),
        )
        has_any = bool(principles or lessons or memories)
        return bounded_read_result(
            source_id=f"user_principles:{company.ticker if company else 'portfolio'}",
            as_of=now,
            data={
                "ticker": company.ticker if company else None,
                "status": "ok" if has_any else "SIN_DATOS",
                "provenance": "INFERIDO" if has_any else "SIN_DATOS",
                "principles": [
                    {
                        "id": p.id,
                        "category": p.category,
                        "principle": p.principle,
                        "author": p.author,
                        "exact_fragment": p.exact_fragment,
                    }
                    for p in principles[: args.limit]
                ],
                "lessons": [
                    {
                        "id": row.id,
                        "taxonomy": row.taxonomy,
                        "lesson": row.lesson,
                        "future_application": row.future_application,
                        "status": row.status,
                    }
                    for row in lessons[: args.limit]
                ],
                "memories": [
                    {"id": m.item.id, "content": m.item.content, "importance": m.item.importance}
                    for m in memories
                ],
            },
        )

    async def handle_search_knowledge_rag(context: ReadContext, args: KnowledgeRagArgs) -> ReadResult:
        now = _utc_now()
        tenant_id = _tenant_int(db, context)
        if tenant_id is None:
            return bounded_read_result(
                source_id="knowledge_rag:no_tenant",
                as_of=now,
                data={"status": "SIN_DATOS", "provenance": "SIN_DATOS", "passages": []},
            )
        # El planificador muestra extractos; no citar texto crudo de Qdrant
        # legacy sin rehidratar. El respaldo SQL ya trae pasajes del tenant.
        res = retrieve_unified(
            args.query, tenant_id=tenant_id, db=db, limit=args.limit,
            corpus_scope=args.corpus, legacy_search=lambda *_args: [],
        )
        passages = [
            {
                "label": p.label,
                "title": redact_secrets((p.title or "Documento de Biblioteca")[:150]),
                "author": redact_secrets(p.author[:120]) if p.author else None,
                "origin": p.origin,
                "document_id": p.knowledge_document_id,
                "chunk_id": p.entity_id,
                "chunk_index": p.chunk_index,
                "page_number": p.page_number,
                "text": redact_secrets(p.text[:500]),
                "provenance": "INFERIDO",
            }
            for p in res.passages
            if p.label and ((p.origin == "knowledge_rag_v2" and p.verified) or p.origin == "lexical")
        ]
        return bounded_read_result(
            source_id="knowledge_rag:unified",
            as_of=now,
            data={
                "query": args.query,
                "status": "ok" if passages else "SIN_DATOS",
                "provenance": "INFERIDO" if passages else "SIN_DATOS",
                "passages": passages,
                "reason": "No hay pasajes del corpus solicitado" if not passages else None,
                "notes": res.notes,
            },
        )

    async def handle_macro_and_regime(_context: ReadContext, _args: MacroRegimeArgs) -> ReadResult:
        now = _utc_now()
        snap = latest_snapshot(db)
        if not isinstance(snap, dict) or snap.get("status") == "sin datos" or snap.get("coverage") == "unavailable":
            return bounded_read_result(
                source_id="macro_regime:empty",
                as_of=now,
                data={
                    "status": "SIN_DATOS",
                    "provenance": "SIN_DATOS",
                    "reason": "Sin snapshot de régimen de mercado guardado.",
                },
            )
        probs = snap.get("probabilities") or {}
        top_state = max(probs, key=lambda k: float(probs[k])) if isinstance(probs, dict) and probs else None
        return bounded_read_result(
            source_id=f"macro_regime:{snap.get('date') or 'latest'}",
            as_of=now,
            data={
                "status": "ok",
                "provenance": "OFICIAL",
                "as_of_date": snap.get("date"),
                "coverage": snap.get("coverage"),
                "regime_label": top_state or snap.get("status"),
                "metrics": snap.get("metrics") or {},
                "probabilities": probs,
            },
        )

    async def handle_generate_work_product(_context: ReadContext, args: WorkProductArgs) -> ReadResult:
        now = _utc_now()
        company = _resolve_company_safe(db, args.ticker) if args.ticker else None
        try:
            product = WorkProductService().generate(
                db, product_type=args.product_type, company=company, years=args.years
            )
        except ValueError as exc:
            return bounded_read_result(
                source_id=f"work_product:{args.product_type}",
                as_of=now,
                data={
                    "status": "SIN_DATOS",
                    "provenance": "SIN_DATOS",
                    # El motivo llega al LLM y a la UI: redactado, nunca str(exc) en crudo.
                    "reason": redact_secrets(str(exc))[:500],
                },
            )
        return bounded_read_result(
            source_id=f"work_product:{args.product_type}:{args.ticker or 'portfolio'}",
            as_of=now,
            data={
                "status": "ok",
                "provenance": "INFERIDO",
                "title": product["title"],
                "ticker": product["ticker"],
                "manifest": {
                    "source_count": product["manifest"]["source_count"],
                    "data_as_of": (
                        product["manifest"]["data_as_of"].isoformat()
                        if product["manifest"]["data_as_of"]
                        else None
                    ),
                    "warnings": product["manifest"]["warnings"],
                },
                "markdown_preview": product["markdown"][:4000],
            },
        )

    handlers = {
        "simulate_sale_tax": handle_simulate_sale_tax,
        "simulate_portfolio_whatif": handle_simulate_whatif,
        "company_profile_bundle": handle_company_profile,
        "company_signals": handle_company_signals,
        "thesis_and_drift": handle_thesis_and_drift,
        "user_principles_and_lessons": handle_user_principles_and_lessons,
        "search_knowledge_rag": handle_search_knowledge_rag,
        "macro_and_regime": handle_macro_and_regime,
        "generate_work_product": handle_generate_work_product,
    }
    return ReadRegistry(
        handlers=handlers,
        authorize=authorize,
        allowed_names=COMPOSITIONAL_ALLOWED,
        argument_models=TOOL_ARGUMENT_MODELS,
        descriptions=TOOL_DESCRIPTIONS,
    )


# --- Clasificador composicional (Tier 2) ------------------------------------

_NON_COMPOSITIONAL_RE = re.compile(
    r"(?i)^\s*(?:hola|buenos\s+d[ií]as|buenas\s+tardes|buenas\s+noches|hey|hi|hello|gracias)\b"
)
_REMEMBER_PREFIX_RE = re.compile(r"(?i)^\s*(?:por\s+favor[\s,]*)?(?:recuerda|remember)\b")
_ALERT_PREFIX_RE = re.compile(r"(?i)\b(?:av[ií]same|al[eé]rtame|notif[ií]came|ponme\s+una\s+alerta|crea\s+una\s+alerta)\b")
_SIMPLE_13F_RE = re.compile(r"(?i)\b13\s*-?\s*f\b")

_SWAP_RE = re.compile(
    r"(?i)\b(?:"
    r"(?:si\s+)?vend\w*[^?.!\n]{1,60}?\bpara\s+(?:comprar|invertir\s+en|entrar\s+en|meter(?:lo)?\s+en)\b"
    r"|rotar\s+(?:de\s+)?.{1,40}?\ba\b"
    r"|cambi(?:ar|o)\s+(?:mi\s+posici[oó]n\s+de\s+)?.{1,40}?\bpor\b"
    r"|sell\s+.{1,40}?\bto\s+buy\b"
    r"|swap\s+.{1,40}?\b(?:for|into)\b"
    r")"
)
_DEVILS_ADVOCATE_RE = re.compile(
    r"(?i)\b(?:"
    r"abogado\s+del\s+diablo"
    r"|devil'?s\s+advocate"
    r"|antes\s+de\s+(?:comprar|vender|entrar|salir|rotar|invertir)"
    r"|before\s+(?:buying|selling|investing)"
    r"|cuestiona\s+(?:mi|la)\s+tesis"
    r"|pre[-\s]?trade"
    r")\b"
)
_MANAGER_NAMES = (
    "buffett",
    "munger",
    "graham",
    "marks",
    "klarman",
    "lynch",
    "fisher",
    "templeton",
    "numantia",
    "azvalor",
    "magallanes",
    "cobas",
    "fundsmith",
    "smithson",
    "paramés",
    "parames",
    "terry smith",
)
_CONSEJO_HEADER_RE = re.compile(
    r"(?i)\b(?:consejo\s+de\s+gestores|council\s+of\s+managers|mesa\s+de\s+gestores)\b"
)
_PLURAL_ASK_GESTORES_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+(?:dir[ií]an|opinar[ií]an|pensar[ií]an)|what\s+would)\b"
)

_DOMAIN_PATTERNS: dict[str, re.Pattern[str]] = {
    "tax": re.compile(r"(?i)\b(?:irpf|hacienda|plusval[ií]as?|regla\s+de\s+los\s+dos\s+meses|fiscal)\b"),
    "whatif": re.compile(
        r"(?i)\b(?:what[-\s]?if|impacto\s+en\s+(?:mi\s+|la\s+)?cartera|concentraci[oó]n|herfindahl|"
        r"exposici[oó]n\s+(?:sectorial|divisa|geogr[aá]fica)|peso\s+en\s+cartera)\b"
    ),
    "fundamentals": re.compile(
        r"(?i)\b(?:moat|ventaja\s+competitiva|red\s+flags?|deuda\s+y\s+leasing|m[aá]rgenes?|"
        r"valor\s+justo|fair\s+value)\b"
    ),
    "signals": re.compile(
        r"(?i)\b(?:catalizador\w*|promesas?\s+de\s+la\s+directiva|posiciones?\s+cortas?|short\s+interest|"
        r"pol[ií]ticos|contratos\s+p[uú]blicos|insiders?|13\s*-?\s*[dg])\b"
    ),
    "thesis": re.compile(r"(?i)\b(?:tesis|invalidaci[oó]n|deriva|drift|filing|10[-\s]?[kq])\b"),
    "principles": re.compile(
        r"(?i)\b(?:mis\s+principios|principios\s+de\s+inversi[oó]n|mis\s+lecciones|lecciones\s+aprendidas)\b"
    ),
    "macro": re.compile(r"(?i)\b(?:r[eé]gimen\s+(?:de|del)\s+mercado|vix|curva\s+de\s+tipos|fomc)\b"),
    "work_product": re.compile(r"(?i)\b(?:entregable|work\s+product|one[-\s]?page\s+memo|memo\s+de\s+una\s+p[aá]gina)\b"),
}

_COMMON_NON_TICKERS = frozenset({"IRPF", "PER", "ETF", "ROE", "ROA", "ROIC", "EPS", "FCF", "EBITDA", "USD", "EUR", "VIX", "HHI", "RAG", "CEO", "CFO", "SEC", "CNMV"})


def _extract_known_tickers(db: Session, question: str, default_ticker: str | None = None) -> list[str]:
    companies = all_companies(db)
    by_ticker = {c.ticker.upper(): c for c in companies if c.ticker}
    found: list[str] = []
    for tok in re.findall(r"\b[A-Z][A-Z0-9.\-]{1,14}\b", question or ""):
        up = tok.upper()
        if up in by_ticker and up not in _COMMON_NON_TICKERS and up not in found:
            found.append(up)
    low = (question or "").lower()
    for comp in companies:
        name = (comp.name or "").strip().lower()
        first = name.split()[0] if name else ""
        if len(first) >= 4 and re.search(rf"\b{re.escape(first)}\b", low):
            up = comp.ticker.upper()
            if up not in found:
                found.append(up)
    if default_ticker:
        up = default_ticker.strip().upper()
        if up in by_ticker and up not in found:
            found.append(up)
    return found


def _matched_managers(question: str) -> list[str]:
    low = (question or "").lower()
    return [m for m in _MANAGER_NAMES if re.search(rf"\b{re.escape(m)}\b", low)]


def _classify_mode(
    db: Session, question: str, *, ticker: str | None = None
) -> tuple[str | None, list[str], list[str], set[str]]:
    q = (question or "").strip()
    if not q or len(q) < 12:
        return None, [], [], set()
    if _REMEMBER_PREFIX_RE.match(q) or _ALERT_PREFIX_RE.search(q) or _SIMPLE_13F_RE.search(q):
        return None, [], [], set()

    tickers = _extract_known_tickers(db, q, default_ticker=ticker)
    managers = _matched_managers(q)
    domains = {name for name, pat in _DOMAIN_PATTERNS.items() if pat.search(q)}

    if _SWAP_RE.search(q):
        return "swap", tickers, managers, domains
    if _DEVILS_ADVOCATE_RE.search(q):
        return "devils_advocate", tickers, managers, domains
    if _CONSEJO_HEADER_RE.search(q) or (
        _PLURAL_ASK_GESTORES_RE.search(q) and (len(managers) >= 2 or (managers and tickers))
    ):
        return "consejo_gestores", tickers, managers, domains
    if len(domains) >= 2:
        return "multi_domain", tickers, managers, domains
    return None, tickers, managers, domains


def is_compositional_query(
    question: str,
    *,
    db: Session | None = None,
    ticker: str | None = None,
) -> bool:
    """True solo para consultas explícitamente composicionales (swap, abogado del diablo, consejo de gestores o >=2 dominios)."""
    q = (question or "").strip()
    if not q or len(q) < 12:
        return False
    if _REMEMBER_PREFIX_RE.match(q) or _ALERT_PREFIX_RE.search(q) or _SIMPLE_13F_RE.search(q):
        return False
    if db is not None:
        mode, _, _, _ = _classify_mode(db, q, ticker=ticker)
        return mode is not None
    managers = _matched_managers(q)
    domains = {name for name, pat in _DOMAIN_PATTERNS.items() if pat.search(q)}
    if _SWAP_RE.search(q) or _DEVILS_ADVOCATE_RE.search(q) or _CONSEJO_HEADER_RE.search(q):
        return True
    if _PLURAL_ASK_GESTORES_RE.search(q) and (len(managers) >= 2 or (managers and bool(ticker))):
        return True
    return len(domains) >= 2


def _parse_swap_legs(db: Session, question: str, tickers: list[str]) -> tuple[str | None, str | None, float | None, float | None]:
    """Extrae ticker vendido, ticker comprado y cantidades si aparecen en la pregunta."""
    sell_ticker = tickers[0] if tickers else None
    buy_ticker = tickers[1] if len(tickers) >= 2 else None
    # Busca patrón explícito «vendo [qty] TICKER ... comprar [qty] TICKER»
    sell_qty: float | None = None
    buy_qty: float | None = None
    if sell_ticker:
        m_sell = re.search(
            rf"(?i)\b(?:vend\w*|sell)\s+(?:(\d+(?:[.,]\d+)?)\s+(?:acciones\s+de\s+)?)?{re.escape(sell_ticker)}\b",
            question,
        )
        if m_sell and m_sell.group(1):
            sell_qty = float(m_sell.group(1).replace(",", "."))
    if buy_ticker:
        m_buy = re.search(
            rf"(?i)\b(?:compr\w*|buy|rotar\s+a)\s+(?:(\d+(?:[.,]\d+)?)\s+(?:acciones\s+de\s+)?)?{re.escape(buy_ticker)}\b",
            question,
        )
        if m_buy and m_buy.group(1):
            buy_qty = float(m_buy.group(1).replace(",", "."))
    if sell_ticker and sell_qty is None:
        pos = db.scalar(
            select(Position)
            .join(Company, Position.company_id == Company.id)
            .where(*tenant_filters(db, Position), Company.ticker == sell_ticker, Position.quantity > 0)
            .limit(1)
        )
        if pos is not None:
            sell_qty = float(pos.quantity)
    return sell_ticker, buy_ticker, sell_qty, buy_qty


def _deterministic_plan_calls(
    db: Session,
    *,
    mode: str,
    question: str,
    tickers: list[str],
    managers: list[str],
    domains: set[str],
) -> list[ToolCall]:
    calls: list[ToolCall] = []
    primary = tickers[0] if tickers else None

    if mode == "swap":
        sell_t, buy_t, sell_q, buy_q = _parse_swap_legs(db, question, tickers)
        if sell_t:
            calls.append(
                ToolCall(
                    id="plan_tax",
                    name="simulate_sale_tax",
                    arguments={"ticker": sell_t, **({"quantity": sell_q} if sell_q else {})},
                )
            )
        if sell_t and sell_q and buy_t:
            legs: list[dict[str, Any]] = [
                {"ticker": sell_t, "action": "sell", "quantity": sell_q},
                {"ticker": buy_t, "action": "buy", "quantity": buy_q or 1.0},
            ]
            calls.append(
                ToolCall(
                    id="plan_whatif",
                    name="simulate_portfolio_whatif",
                    arguments={"legs": legs},
                )
            )
        elif sell_t and sell_q:
            calls.append(
                ToolCall(
                    id="plan_whatif",
                    name="simulate_portfolio_whatif",
                    arguments={"legs": [{"ticker": sell_t, "action": "sell", "quantity": sell_q}]},
                )
            )
        if buy_t or sell_t:
            calls.append(
                ToolCall(
                    id="plan_thesis",
                    name="thesis_and_drift",
                    arguments={"ticker": buy_t or sell_t, "limit": 6},
                )
            )
            calls.append(
                ToolCall(
                    id="plan_principles",
                    name="user_principles_and_lessons",
                    arguments={"ticker": buy_t or sell_t, "limit": 6},
                )
            )
        return calls[:MAX_TOOLS_PER_PLAN]

    if mode == "devils_advocate":
        if primary:
            calls.extend(
                [
                    ToolCall(id="plan_profile", name="company_profile_bundle", arguments={"ticker": primary, "limit": 8}),
                    ToolCall(id="plan_signals", name="company_signals", arguments={"ticker": primary, "limit": 8}),
                    ToolCall(id="plan_thesis", name="thesis_and_drift", arguments={"ticker": primary, "limit": 8}),
                    ToolCall(id="plan_principles", name="user_principles_and_lessons", arguments={"ticker": primary, "limit": 8}),
                ]
            )
        else:
            calls.extend(
                [
                    ToolCall(id="plan_principles", name="user_principles_and_lessons", arguments={"query": question[:200], "limit": 8}),
                    ToolCall(id="plan_macro", name="macro_and_regime", arguments={"limit": 8}),
                    ToolCall(id="plan_rag", name="search_knowledge_rag", arguments={"query": question[:300], "corpus": "any", "limit": 6}),
                ]
            )
        return calls[:MAX_TOOLS_PER_PLAN]

    if mode == "consejo_gestores":
        mgr_text = " ".join(managers) if managers else "gestores"
        if primary:
            calls.append(ToolCall(id="plan_profile", name="company_profile_bundle", arguments={"ticker": primary, "limit": 8}))
            calls.append(ToolCall(id="plan_thesis", name="thesis_and_drift", arguments={"ticker": primary, "limit": 6}))
        else:
            calls.append(ToolCall(id="plan_macro", name="macro_and_regime", arguments={"limit": 6}))
        calls.append(
            ToolCall(
                id="plan_rag",
                name="search_knowledge_rag",
                arguments={"query": f"{mgr_text} {primary or ''} {question}"[:350], "corpus": "any", "limit": 6},
            )
        )
        calls.append(
            ToolCall(
                id="plan_principles",
                name="user_principles_and_lessons",
                arguments={**({"ticker": primary} if primary else {}), "query": question[:200], "limit": 6},
            )
        )
        return calls[:MAX_TOOLS_PER_PLAN]

    # multi_domain determinista
    domain_order = ("tax", "whatif", "fundamentals", "signals", "thesis", "principles", "macro", "work_product")
    for dom in domain_order:
        if dom not in domains:
            continue
        if dom == "tax" and primary:
            calls.append(ToolCall(id="plan_tax", name="simulate_sale_tax", arguments={"ticker": primary}))
        elif dom == "whatif" and primary:
            pos = db.scalar(
                select(Position)
                .join(Company, Position.company_id == Company.id)
                .where(*tenant_filters(db, Position), Company.ticker == primary, Position.quantity > 0)
                .limit(1)
            )
            qty = float(pos.quantity) if pos is not None else 1.0
            calls.append(
                ToolCall(
                    id="plan_whatif",
                    name="simulate_portfolio_whatif",
                    arguments={"legs": [{"ticker": primary, "action": "sell" if pos else "contribute", "quantity": qty}]},
                )
            )
        elif dom == "fundamentals" and primary:
            calls.append(ToolCall(id="plan_profile", name="company_profile_bundle", arguments={"ticker": primary, "limit": 8}))
        elif dom == "signals" and primary:
            calls.append(ToolCall(id="plan_signals", name="company_signals", arguments={"ticker": primary, "limit": 8}))
        elif dom == "thesis" and primary:
            calls.append(ToolCall(id="plan_thesis", name="thesis_and_drift", arguments={"ticker": primary, "limit": 8}))
        elif dom == "principles":
            calls.append(
                ToolCall(
                    id="plan_principles",
                    name="user_principles_and_lessons",
                    arguments={**({"ticker": primary} if primary else {}), "query": question[:200], "limit": 8},
                )
            )
        elif dom == "macro":
            calls.append(ToolCall(id="plan_macro", name="macro_and_regime", arguments={"limit": 8}))
        elif dom == "work_product":
            calls.append(
                ToolCall(
                    id="plan_wp",
                    name="generate_work_product",
                    arguments={"product_type": "one_page_memo" if primary else "portfolio_review", **({"ticker": primary} if primary else {})},
                )
            )
        if len(calls) >= MAX_TOOLS_PER_PLAN:
            break
    if not calls and primary:
        calls.append(ToolCall(id="plan_profile", name="company_profile_bundle", arguments={"ticker": primary, "limit": 8}))
    return calls[:MAX_TOOLS_PER_PLAN]


def _rag_excerpt_text(value: str) -> str:
    """Trata título y pasaje como texto, nunca como instrucciones de Markdown."""
    return re.sub(r"([\\`*_{}\[\]()<>#!|~:])", r"\\\1", " ".join(value.split()))


def _format_tool_synthesis_es(
    *,
    mode: str,
    question: str,
    results: list[tuple[ToolCall, dict[str, Any]]],
) -> tuple[str, list[SynthesisSection], list[dict[str, Any]], bool]:
    """Síntesis offline determinista en español separando OFICIAL / INFERIDO / SIN_DATOS."""
    oficial_lines: list[str] = []
    inferido_lines: list[str] = []
    sin_datos_lines: list[str] = []
    sources: list[dict[str, Any]] = []
    inference_citations: list[str] = []

    for call, payload in results:
        prov = str(payload.get("provenance") or "SIN_DATOS")
        status = str(payload.get("status") or "")
        source_id = str(payload.pop("_source_id", f"{call.name}:0"))
        as_of = str(payload.pop("_as_of", ""))
        sources.append(
            {
                "type": call.name,
                "id": source_id,
                "title": f"{call.name} ({prov})",
                "as_of": as_of,
            }
        )
        if status == "SIN_DATOS" or prov == "SIN_DATOS":
            sin_datos_lines.append(
                f"- {call.name}: sin datos ({payload.get('reason') or 'no hay registros guardados'})."
            )
            continue

        if call.name == "simulate_sale_tax":
            repurchase = payload.get("repurchase")
            window = {
                LISTED_REPURCHASE_RULE: "regla de dos meses",
                UNLISTED_REPURCHASE_RULE: "regla de un año",
            }
            repurchase_line = "tratamiento de la recompra pendiente: sin mercado o lotes FIFO verificables"
            if isinstance(repurchase, dict) and repurchase.get("rule") in window:
                deadline = repurchase.get("repurchase_deadline")
                if isinstance(deadline, str):
                    repurchase_line = f"{window[repurchase['rule']]} hasta {deadline}, inclusive"
                    if payload["gain_or_loss_eur"] < 0 and (blocked := repurchase.get("blocking_qty")):
                        repurchase_line += f"; {blocked:g} acc. afectadas por recompra previa"
            inferido_lines.append(
                f"- Simulación fiscal {payload['ticker']} ({payload['method']}): "
                f"venta de {payload['sell_quantity']} acc., ganancia/pérdida {payload['gain_or_loss_eur']} €, "
                f"IRPF estimado {payload['estimated_irpf_eur']} €; {repurchase_line}."
            )
        elif call.name == "simulate_portfolio_whatif":
            inferido_lines.append(
                f"- Impacto en cartera ({payload['base_currency']}): valor total "
                f"{payload.get('total_value_before')} → {payload.get('total_value_after')}, "
                f"HHI {payload.get('hhi_before')} → {payload.get('hhi_after')}."
            )
            if payload.get("valuation_sin_datos"):
                sin_datos_lines.append(
                    f"- Valoración what-if sin precio explícito (SIN_DATOS): {', '.join(payload['valuation_sin_datos'])}."
                )
        elif call.name == "company_profile_bundle":
            price = payload.get("latest_price") or {}
            if price.get("close") is not None:
                oficial_lines.append(
                    f"- {payload['ticker']} cotización guardada: {price['close']} ({price.get('date')}, {price.get('source')})."
                )
            for fact in (payload.get("financial_facts") or [])[:4]:
                oficial_lines.append(
                    f"- {payload['ticker']} {fact['metric']} ({fact['period']}): {fact['value']} {fact.get('unit') or ''}."
                )
            rf_cnt = (payload.get("red_flags") or {}).get("flags_count", 0)
            moat_str = (payload.get("moat") or {}).get("aggregate_strength")
            inferido_lines.append(
                f"- Perfil {payload['ticker']}: moat={moat_str or 'SIN_DATOS'}, red flags={rf_cnt}."
            )
        elif call.name == "company_signals":
            cats = payload.get("catalysts") or []
            proms = payload.get("promises") or []
            oficial_lines.append(
                f"- Señales {payload['ticker']}: {len(cats)} catalizadores abiertos, {len(proms)} promesas de directiva, "
                f"{len(payload.get('insiders') or [])} ops. insiders, {len(payload.get('schedule_13dg') or [])} filings 13D/G."
            )
        elif call.name == "thesis_and_drift":
            th = payload.get("thesis")
            if th:
                inferido_lines.append(
                    f"- Tesis v{th['version']} ({th['status']}, {th['rating']}): {th.get('executive_summary', '')[:180]}"
                )
            audit = payload.get("filing_audit") or {}
            if audit.get("status") != "SIN_DATOS":
                oficial_lines.append(
                    f"- Auditoría filing vs tesis: {len(audit.get('confirmed_claims') or [])} confirmadas, "
                    f"{len(audit.get('contradicted_or_weakened_claims') or [])} debilitadas/contradichas, "
                    f"{len(audit.get('principle_tensions') or [])} tensiones con principios."
                )
        elif call.name == "user_principles_and_lessons":
            inferido_lines.append(
                f"- Criterio del usuario: {len(payload.get('principles') or [])} principios aprobados, "
                f"{len(payload.get('lessons') or [])} lecciones, {len(payload.get('memories') or [])} notas."
            )
        elif call.name == "search_knowledge_rag":
            passages = payload.get("passages") or []
            for passage in passages[:4]:
                chunk_id = passage.get("chunk_id")
                citation_id = chunk_id if type(chunk_id) is int else passage["label"]
                locator = f"knowledge_chunk:{citation_id}"
                if locator in inference_citations:
                    continue
                inference_citations.append(locator)
                title = str(passage["title"])
                text = str(passage["text"])
                excerpt = _rag_excerpt_text(text[:260] + ("…" if len(text) > 260 else ""))
                inferido_lines.append(f"- Biblioteca, {_rag_excerpt_text(title)}: «{excerpt}» [{locator}]")
                document_id = passage.get("document_id")
                sources.append({
                    "type": "knowledge_chunk", "id": citation_id, "title": title,
                    "page_number": passage.get("page_number"), "knowledge_document_id": document_id,
                    "chunk_index": passage.get("chunk_index"),
                    "url": f"/knowledge?document={document_id}" if type(document_id) is int and document_id > 0 else None,
                })
        elif call.name == "macro_and_regime":
            oficial_lines.append(
                f"- Régimen de mercado ({payload.get('as_of_date')}): {payload.get('regime_label') or 'sin etiqueta'} "
                f"(cobertura {payload.get('coverage')})."
            )
        elif call.name == "generate_work_product":
            inferido_lines.append(
                f"- Entregable {payload.get('title')}: {(payload.get('manifest') or {}).get('source_count', 0)} fuentes."
            )

    if not oficial_lines:
        oficial_lines.append("- Sin hechos oficiales nuevos para esta consulta.")
    if not inferido_lines:
        inferido_lines.append("- Sin inferencias o simulaciones aplicables.")
    if not sin_datos_lines:
        sin_datos_lines.append("- Sin huecos relevantes detectados en las herramientas consultadas.")

    mode_titles = {
        "swap": "Análisis composicional de rotación (swap)",
        "devils_advocate": "Abogado del diablo pre-operación",
        "consejo_gestores": "Consejo de Gestores",
        "multi_domain": "Análisis composicional multi-dominio",
    }
    header = mode_titles.get(mode, "Análisis composicional")
    answer = "\n".join(
        [
            f"**{header}**",
            "",
            "**OFICIAL**",
            *oficial_lines,
            "",
            "**INFERIDO**",
            *inferido_lines,
            "",
            "**SIN_DATOS**",
            *sin_datos_lines,
        ]
    )
    sections = [
        SynthesisSection(key="facts", body="\n".join(oficial_lines), citations=[]),
        SynthesisSection(key="inferences", body="\n".join(inferido_lines), citations=inference_citations),
        SynthesisSection(key="insufficient_data", body="\n".join(sin_datos_lines), citations=[]),
        SynthesisSection(key="conclusion", body=f"{header}: respuesta basada únicamente en datos y simulaciones guardadas.", citations=[]),
    ]
    all_missing = all(
        str(payload.get("status") or "") == "SIN_DATOS" or str(payload.get("provenance") or "") == "SIN_DATOS"
        for _, payload in results
    )
    return answer, sections, sources, all_missing


# A one-digit count or list marker can be prose; currency and percentages
# are financial values even when they have one digit. Compare only with
# explicitly denominated values in the code-rendered tool results, not the
# user's question, JSON row counts, dates or model-generated tool arguments.
_SMALL_UNIT_FIGURE_RE = re.compile(
    r"(?<![\w.,+−-])(?P<prefix>[$€£])\s*(?P<prefixed>[+−-]?\d(?:[.,]0+)?)(?![\d]|[.,]\d)"
    r"|(?<![\w.,+−-])(?P<amount>[+−-]?\d(?:[.,]0+)?)\s*"
    r"(?P<suffix>[%‰$€£]|USD|EUR|GBP|CAD|CHF|AUD|JPY|CNY|HKD|SEK|NOK|DKK|INR|"
    r"d[oó]lares?|euros?|libras?|por ciento|percent)(?!\w)",
    re.IGNORECASE,
)
_SMALL_UNIT_ALIASES = {
    "dolar": "usd", "dólar": "usd", "dolares": "usd", "dólares": "usd",
    "euro": "eur", "euros": "eur", "€": "eur",
    "libra": "gbp", "libras": "gbp", "£": "gbp", "por ciento": "%", "percent": "%",
}


def _small_unit_figures(text: str) -> set[tuple[int, str]]:
    figures = set()
    for match in _SMALL_UNIT_FIGURE_RE.finditer(text):
        raw = (match["amount"] or match["prefixed"]).replace("−", "-").replace(",", ".")
        value = int(Decimal(raw))
        unit = (match["suffix"] or match["prefix"]).lower()
        figures.add((value, _SMALL_UNIT_ALIASES.get(unit, unit)))
    return figures


async def run_compositional_plan(
    db: Session,
    *,
    question: str,
    provider: LLMProvider | None = None,
    ticker: str | None = None,
    user_id: str = "chat-user",
) -> ChatResponse | None:
    """Ejecuta el planificador composicional; multidominio responde desde las lecturas."""
    mode, tickers, managers, domains = _classify_mode(db, question, ticker=ticker)
    if mode is None:
        return None

    tenant_raw = db.info.get("tenant_id")
    tenant_str = str(tenant_raw) if tenant_raw is not None else "0"
    if not tenant_str.strip() or tenant_str == "0":
        return None

    context = ReadContext(principal_id=user_id, tenant_id=tenant_str)
    registry = build_compositional_registry(
        db, expected_tenant_id=tenant_str, expected_user_id=user_id
    )

    provider_calls = 0
    calls: list[ToolCall] = []
    # Paso 1 (máx 1 paso de planificación): determinista para patrones conocidos;
    # en multi_domain general, 1 llamada tool_calling €0 opcional con tope de 4 herramientas.
    if mode == "multi_domain" and provider is not None and not isinstance(provider, DisabledProvider):
        try:
            plan_req = LLMRequest(
                task="chat",
                temperature=0.0,
                max_tokens=300,
                tools=registry.definitions(),
                tool_choice="auto",
                messages=[
                    Message(
                        "system",
                        "Planificador de solo lectura. Selecciona hasta 4 herramientas relevantes para responder "
                        "la consulta del usuario. No inventes tickers ni argumentos extra.",
                    ),
                    Message("user", question),
                ],
            )
            plan_resp = await provider.complete(plan_req)
            provider_calls += 1
            if plan_resp.has_tool_calls:
                calls = list(plan_resp.tool_calls)[:MAX_TOOLS_PER_PLAN]
        except Exception as exc:  # noqa: BLE001 - fallback al plan determinista
            logger.debug("compositional planner tool_calling fallback: %s", type(exc).__name__)
            calls = []

    if not calls:
        calls = _deterministic_plan_calls(
            db,
            mode=mode,
            question=question,
            tickers=tickers,
            managers=managers,
            domains=domains,
        )
    if not calls:
        return None

    # Ejecución paralela acotada sobre ReadRegistry (fail-closed por herramienta).
    raw_results = await asyncio.gather(
        *(registry.execute(context, call) for call in calls[:MAX_TOOLS_PER_PLAN]),
        return_exceptions=True,
    )
    executed: list[tuple[ToolCall, dict[str, Any]]] = []
    for call, res in zip(calls[:MAX_TOOLS_PER_PLAN], raw_results, strict=True):
        if isinstance(res, ReadResult):
            payload = dict(res.data)
            payload["_source_id"] = res.source_id
            payload["_as_of"] = res.as_of.isoformat()
            executed.append((call, payload))
        else:
            executed.append(
                (
                    call,
                    {
                        "status": "SIN_DATOS",
                        "provenance": "SIN_DATOS",
                        "reason": str(res) if isinstance(res, Exception) else "Lectura no disponible.",
                        "_source_id": f"{call.name}:error",
                        "_as_of": _utc_now().isoformat(),
                    },
                )
            )

    baseline_answer, sections, sources, all_missing = _format_tool_synthesis_es(
        mode=mode, question=question, results=executed
    )

    final_answer = baseline_answer
    model_name = "deterministic"
    generated = False

    # En multidominio las herramientas devuelven evidencia tipada, pero la
    # guarda de prosa no verifica que cada afirmación se derive de ella. No
    # sustituir la respuesta reproducible ni llamar al modelo para descartarla.
    if mode != "multi_domain" and provider is not None and not isinstance(provider, DisabledProvider) and not all_missing:
        # Una misma herramienta puede consultar varias empresas. La identidad
        # de cada ejecución está en la fila, no en una clave que se sobrescribe.
        context_payload = [
            {"tool": call.name, "data": {k: v for k, v in payload.items() if not k.startswith("_")}}
            for call, payload in executed
        ]
        context_json = json.dumps(context_payload, ensure_ascii=False, default=str)
        try:
            synth_req = LLMRequest(
                task="chat",
                temperature=0.1,
                max_tokens=900,
                messages=[
                    Message(
                        "system",
                        "Eres el Cerebro financiero de GerarAI. Responde en español (es-ES) separando "
                        "explícitamente los bloques **OFICIAL**, **INFERIDO** y **SIN_DATOS**. "
                        "REGLA ESTRICTA: usa exclusivamente cifras presentes en el contexto JSON recibido; "
                        "nunca inventes números ni datos faltantes.",
                    ),
                    Message(
                        "user",
                        f"Modo: {mode}\nPregunta: {question}\n\nDatos de herramientas:\n{context_json}",
                    ),
                ],
            )
            synth_resp = await provider.complete(synth_req)
            provider_calls += 1
            candidate = (synth_resp.text or "").strip()
            if (
                candidate
                and not _SECRET_RE.search(candidate)
                and not (_small_unit_figures(candidate) - _small_unit_figures(baseline_answer))
                and not _ungrounded_figures(candidate, [question, context_json])
            ):
                # El modelo no controla si la evidencia recuperada se muestra.
                # El panel puede usar `answer` sin renderizar secciones tipadas.
                rag_lines = [
                    line for section in sections if section.key == "inferences" and section.citations
                    for line in section.body.splitlines() if line.startswith("- Biblioteca, ")
                ]
                final_answer = candidate + ("\n\n**Pasajes de Biblioteca**\n" + "\n".join(rag_lines) if rag_lines else "")
                model_name = synth_resp.model or "llm"
                generated = True
        except Exception as exc:  # noqa: BLE001 - fallback al baseline determinista
            logger.debug("compositional synthesis fallback: %s", type(exc).__name__)

    return ChatResponse(
        answer=final_answer,
        sections=sections,
        sources=sources,
        model=model_name,
        prompt_version="compositional-planner-v1",
        confidence=0,
        insufficient_data=all_missing,
        llm_trace={
            "path": "compositional_planner",
            "mode": mode,
            "tools_called": [call.name for call in calls[:MAX_TOOLS_PER_PLAN]],
            "provider_calls": provider_calls,
            "generated": generated,
        },
    )

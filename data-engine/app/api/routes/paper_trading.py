import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.ui_errors import ui_error
from app.models.paper_trading import PaperTrade
from app.schemas.paper_trading import PaperProposal
from app.services.llm_proposal_runner import QuotaExceeded, generate_proposal
from app.services.llm_proposal_service import ProposalRejected
from app.services.paper_calibration_service import calibration
from app.services.paper_cost_service import current_assumptions
from app.services.paper_thesis_anchor import thesis_anchors
from app.services.paper_trading_service import (
    UnknownProposalCurrency,
    close_position,
    create_proposal,
    refresh_trades,
    scoreboard,
    trade_out,
    utc,
)

if TYPE_CHECKING:  # solo para anotar; el import real va dentro de la funcion
    from app.services.trade_committee import TradeFacts

#: Plazo total del debate del comite; el cliente espera 120 s.
DEBATE_BUDGET_S = 90.0

router = APIRouter()


@router.post("/proposals", status_code=201)
def propose(body: PaperProposal, db: Session = Depends(get_db)) -> dict:
    try:
        return trade_out(create_proposal(db, body))
    except UnknownProposalCurrency as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Clave de propuesta duplicada o en conflicto") from exc


class LLMProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticker: str = Field(min_length=1, max_length=20)


@router.post("/llm-proposals", status_code=201)
async def llm_propose(body: LLMProposalRequest, db: Session = Depends(get_db)) -> dict:
    """Genera UNA propuesta simulada con el LLM, validada y con cuota diaria. No ejecuta nada."""
    try:
        return trade_out(await generate_proposal(db, body.ticker))
    except QuotaExceeded as exc:
        db.rollback()
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ProposalRejected as exc:
        db.rollback()
        status = 503 if exc.reason in {"llm_deshabilitado", "presupuesto_agotado", "modelo_no_gratuito", "modelo_no_verificable", "fallback_no_gratuito"} else 422
        raise ui_error(status, "proposal_rejected", reason=exc.reason) from exc
    except UnknownProposalCurrency as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (ValueError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Clave de propuesta duplicada o en conflicto") from exc


@router.get("/proposals")
def proposals(
    limit: int = Query(100, ge=1, le=500),
    ticker: str | None = Query(None, min_length=1, max_length=20, description="Solo las propuestas de este ticker (ficha de empresa)."),
    db: Session = Depends(get_db),
) -> list[dict]:
    statement = select(PaperTrade)
    if ticker is not None:
        statement = statement.where(PaperTrade.ticker == ticker.strip().upper())
    rows = db.scalars(statement.order_by(PaperTrade.id.desc()).limit(limit)).all()
    anchors = thesis_anchors(db, rows)
    return [{**trade_out(row), "thesis_anchor": anchors.get(row.thesis_version_id)} for row in rows]


def committee_facts(db: Session, row: PaperTrade) -> "TradeFacts":
    """Hechos del comité desde la fila y su tesis anclada. Nada se supone."""
    from app.services.paper_thesis_anchor import prompt_context
    from app.services.trade_committee import TradeFacts

    age_h: float | None = None
    if row.mark_at is not None:
        age_h = max(0.0, (datetime.now(UTC) - utc(row.mark_at)).total_seconds() / 3600.0)
    db_facts = _market_facts(db, row)
    dca_level, beta = _dca_and_beta(db, row.ticker)
    excerpt = ""
    if row.thesis_version_id is not None:
        from app.models.entities import ThesisVersion

        thesis = db.scalar(select(ThesisVersion).where(ThesisVersion.id == row.thesis_version_id))
        if thesis is not None:
            context = prompt_context(db, thesis)
            if context.get("publicable"):
                excerpt = str(context.get("resumen") or "")
    return TradeFacts(
        ticker=row.ticker,
        direction=row.direction,
        horizon=row.horizon,
        # Tras un split, paper_corporate_actions ajusta entry_price, stop y
        # objetivo pero no proposed_entry: mezclar la entrada original con los
        # niveles ajustados daría un riesgo falso. entry_price manda si existe.
        entry=Decimal(str(row.entry_price if row.entry_price is not None else row.proposed_entry)),
        stop=Decimal(str(row.stop)),
        target=Decimal(str(row.target)),
        conviction=Decimal(str(row.conviction)),
        thesis_excerpt=excerpt,
        quote=Decimal(str(row.mark_price)) if row.mark_price is not None else None,
        quote_age_h=age_h,
        dca_level=dca_level,
        beta=beta,
        portfolio_weight_pct=db_facts["portfolio_weight_pct"],
        dividend_yield_pct=db_facts["dividend_yield_pct"],
        news_materiality=db_facts["news_materiality"],
        tax_pct=db_facts["tax_pct"],
    )


async def _consensus_gap(row: PaperTrade) -> float | None:
    """Potencial (%) hasta el precio objetivo medio del consenso, o ``None``.

    Usa ``AnalystTargetsService`` (caché en memoria y Redis, plazo propio) con
    un tope de 2,5 s: el debate no espera a Yahoo. Sin consenso, sin precio de
    referencia o con divisa distinta a la de la propuesta, no hay dato.
    """
    try:
        from app.services.analyst_targets_service import analyst_targets_service

        # Singleton del modulo: su cache en memoria solo sirve si se reutiliza.
        targets = await asyncio.wait_for(analyst_targets_service.get(row.ticker), timeout=2.5)
        mean = targets.consensus.mean if targets.consensus is not None else None
        reference = targets.reference_price
        if mean is None or not reference or reference <= 0:
            return None
        if row.currency and targets.currency and targets.currency.upper() != row.currency.upper():
            return None
        return round((mean / reference - 1) * 100, 2)
    except Exception:  # noqa: BLE001 - sin consenso el hecho queda a None
        return None


def _dca_and_beta(db: Session, ticker: str) -> tuple[float | None, float | None]:
    """Nivel DCA y beta 252d del valor, si sus motores tienen dato. Sin dato, None."""
    from datetime import date as _date

    dca_level: float | None = None
    beta: float | None = None
    tenant_id = db.info.get("tenant_id")
    if tenant_id is not None:
        try:
            from app.services.dca_level_reader import read_dca_levels

            levels = read_dca_levels(db, tenant_id, [ticker])
            reading = (levels or {}).get(ticker.upper())
            if reading is not None:
                dca_level = float(reading.level)
        except Exception:  # noqa: BLE001 - sin motor DCA el hecho queda a None
            dca_level = None
    try:
        from app.models.entities import Company
        from app.services.beta_regression import regression_beta

        company = db.scalar(select(Company).where(Company.ticker == ticker.upper()))
        if company is not None:
            beta_result = regression_beta(db, company, _date.today())
            if beta_result:
                beta = float(beta_result["beta"])
    except Exception:  # noqa: BLE001 - sin histórico suficiente el hecho queda a None
        beta = None
    return dca_level, beta


def _market_facts(db: Session, row: PaperTrade) -> dict[str, float | int | None]:
    """Hechos que la app ya tiene en sus tablas: cartera, dividendos, noticias y fiscal.

    Cada lectura va aislada y sin red: un motor caído, una tabla vacía o una
    divisa mezclada deja el hecho a ``None`` y el agente correspondiente se
    abstiene. Nunca se rellena un dato a ojo.
    """
    facts: dict[str, float | int | None] = {
        "portfolio_weight_pct": None,
        "dividend_yield_pct": None,
        "news_materiality": None,
        "tax_pct": None,
    }
    from app.models.entities import Company, DividendRecord, NewsEvent, Position

    company = db.scalar(select(Company).where(Company.ticker == row.ticker.upper()))
    if company is None:
        return facts

    # Cartera: mismo peso que el donut de Cartera (base bruta, signo conservado).
    try:
        from app.services.position_value import gross_weight_pct, position_base_value

        positions = list(db.scalars(select(Position)).all())
        values = [position_base_value(position) for position in positions]
        own = next((value for position, value in zip(positions, values) if position.company_id == company.id), None)
        facts["portfolio_weight_pct"] = gross_weight_pct(own, values)
    except Exception:  # noqa: BLE001 - sin cartera legible el peso queda a None
        facts["portfolio_weight_pct"] = None

    # Dividendos: TTM declarado sobre el último precio, solo en la misma divisa.
    try:
        cutoff = datetime.now(UTC).date() - timedelta(days=365)
        records = list(db.scalars(select(DividendRecord).where(
            DividendRecord.company_id == company.id,
            DividendRecord.ex_date > cutoff,
        )).all())
        price = row.mark_price
        currencies = {record.currency for record in records}
        if records and price and len(currencies) == 1 and row.currency in (None, next(iter(currencies))):
            total = sum((Decimal(str(record.amount)) for record in records), Decimal(0))
            facts["dividend_yield_pct"] = float(total / Decimal(str(price)) * 100)
    except Exception:  # noqa: BLE001 - sin dividendos legibles el yield queda a None
        facts["dividend_yield_pct"] = None

    # Noticias: materialidad máxima de los últimos 10 días (0 = ninguna material).
    try:
        since = datetime.now(UTC) - timedelta(days=10)
        score = db.scalar(select(func.max(NewsEvent.materiality_score)).where(
            NewsEvent.company_id == company.id,
            NewsEvent.date >= since,
        ))
        facts["news_materiality"] = int(score) if score is not None else None
    except Exception:  # noqa: BLE001 - sin noticias legibles el hecho queda a None
        facts["news_materiality"] = None

    # Fiscal: tipo efectivo del IRPF del ahorro si vendieras hoy (cálculo del código).
    try:
        from app.services.tax_irpf_filing import calculate_savings_tax

        position = db.scalar(select(Position).where(Position.company_id == company.id))
        gain = getattr(position, "unrealized_pnl_base", None) if position is not None else None
        if gain is not None and Decimal(str(gain)) > 0:
            gain_d = Decimal(str(gain))
            tax = calculate_savings_tax(gain_d, datetime.now(UTC).year)
            facts["tax_pct"] = float(tax / gain_d * 100)
    except Exception:  # noqa: BLE001 - sin posición o sin tramos el hecho queda a None
        facts["tax_pct"] = None

    return facts


@router.get("/scoreboard")
def score(db: Session = Depends(get_db)) -> dict:
    rows = list(db.scalars(select(PaperTrade)).all())
    return {**scoreboard(rows), "calibracion": calibration(rows)}


@router.post("/refresh", status_code=202)
def refresh(db: Session = Depends(get_db)) -> dict:
    from app.workers.dramatiq_app import refresh_paper_trades

    message = refresh_paper_trades.send(db.info.get("tenant_id"), db.info.get("user_id"))
    return {"status": "queued", "message_id": str(message.message_id)}


@router.post("/feed", status_code=202)
def feed(db: Session = Depends(get_db)) -> dict:
    """Encola un lote de propuestas LLM (INFERIDO). Comparte la cuota diaria con /llm-proposals."""
    from app.workers.dramatiq_app import propose_paper_trades

    message = propose_paper_trades.send(db.info.get("tenant_id"), db.info.get("user_id"))
    return {"status": "queued", "message_id": str(message.message_id)}


@router.post("/proposals/{proposal_id}/debate")
async def debate_proposal(proposal_id: int, db: Session = Depends(get_db)) -> dict:
    """Comité de 21 agentes sobre una propuesta: ¿se toma o no la operación?

    Solo lee: no ejecuta nada, no cambia la propuesta y no persiste el acta.
    Los hechos salen de la fila y de la tesis anclada; lo que no hay se queda a
    None y el agente correspondiente se abstiene en vez de inventarlo.
    """
    from app.llm.free_interactive import FreeLLMUnavailable, create_free_interactive_provider
    from app.services.trade_committee import debate_trade

    row = db.scalar(select(PaperTrade).where(PaperTrade.id == proposal_id))
    if row is None:
        raise HTTPException(status_code=404, detail=ui_error(404, "proposal_not_found").detail)
    # Lecturas sincronas fuera del event loop, como en debate_thesis_endpoint.
    facts = await run_in_threadpool(committee_facts, db, row)
    # Suelta la transacción de lectura antes de la red (la llamada dura decenas de segundos).
    await run_in_threadpool(db.commit)
    # Consenso: servicio con caché y plazo corto; si falla, el agente se abstiene.
    facts = replace(facts, analyst_gap_pct=await _consensus_gap(row))
    try:
        provider = create_free_interactive_provider()
    except FreeLLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    # Un solo plazo para todo el debate (3 lotes + juez), por debajo de los
    # 120 s que espera el cliente: si se pasa, se responde 503 en vez de dejar
    # al usuario esperando una respuesta que ya no va a llegar.
    try:
        result = await asyncio.wait_for(debate_trade(facts, provider=provider, db=db, timeout_s=DEBATE_BUDGET_S), timeout=DEBATE_BUDGET_S)
    except TimeoutError:
        raise ui_error(503, "debate_timeout") from None
    return {**result, "proposal_id": row.id}


@router.post("/proposals/{proposal_id}/close")
def close(proposal_id: int, db: Session = Depends(get_db)) -> dict:
    row = db.scalar(select(PaperTrade).where(PaperTrade.id == proposal_id))
    if row is None:
        raise HTTPException(status_code=404, detail=ui_error(404, "proposal_not_found").detail)
    if row.status == "closed":
        return trade_out(row)
    # Drop the read transaction before provider work. refresh_trades locks only
    # during application; the final close revalidates under its own row lock.
    db.commit()
    refresh_trades(db, only_id=proposal_id)
    db.refresh(row, with_for_update=True)
    if row.status == "closed":
        return trade_out(row)
    out = trade_out(row)
    if row.status != "open" or out["quote_status"] != "available" or row.mark_at is None or row.mark_price is None:
        raise HTTPException(status_code=409, detail=ui_error(409, "no_real_price_to_close").detail)
    if row.entry_at == row.mark_at:
        raise ui_error(409, "missing_quote_after_entry")
    close_position(row, row.mark_price, row.mark_at, "manual", current_assumptions())
    db.commit()
    return trade_out(row, datetime.now(UTC))

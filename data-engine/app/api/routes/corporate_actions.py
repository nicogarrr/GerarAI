"""Corporate actions: splits, reverse splits, ticker changes."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.tenancy import tenant_filters
from app.models import Company, CorporateAction, DividendRecord, Position
from app.services.async_bridge import run_from_any_context
from app.services.corporate_actions_service import CorporateActionService
from app.services.display_es import fecha_es as _fecha_es
from app.services.display_es import source_label as _source_label
from app.services.dividend_records import resolve_yahoo_events
from app.services.split_ingestion_service import SplitIngestionService

router = APIRouter()


class CorporateActionInput(BaseModel):
    ticker: str = Field(min_length=1, max_length=20)
    action_type: str = Field(pattern="^(split|reverse_split|ticker_change|merger|spin_off)$")
    effective_date: date
    ratio: float = Field(gt=0, le=1_000_000)
    description: str = Field(default="", max_length=500)
    apply_now: bool = Field(default=True)


def _payload(
    action,
    ticker: str | None,
    first_trade_date=None,
    has_holding: bool = True,
    in_portfolio: bool | None = None,
) -> dict:
    return {
        "id": action.id,
        "ticker": ticker,
        "action_type": action.action_type,
        "effective_date": action.effective_date.isoformat(),
        "ratio": float(action.ratio),
        "description": action.description,
        "applied": action.applied,
        "applied_at": action.applied_at.isoformat() if action.applied_at else None,
        # Split anterior a la primera operacion: ya reflejado, sin boton Aplicar.
        "historical": (not action.applied)
        and CorporateActionService.is_historical(action, first_trade_date),
        # Empresa fuera de cartera (sin posicion ni operaciones): nada que ajustar.
        # También si ya se aplicó: una aplicada ajena no es «de mi cartera»
        # y con el filtro por defecto se colaba en la lista y en la cuenta.
        "no_position": not has_holding,
        # Posición actual (cantidad > 0): alcance de «solo mi cartera».
        # Distinto de no_position: una posición cerrada con operaciones
        # tiene libro ajustable pero ya no es cartera.
        "in_portfolio": has_holding if in_portfolio is None else in_portfolio,
    }


def _declared_dividends(db: Session, *, days: int = 120) -> list[dict]:
    """Dividendos DECLARADOS (ingestados del proveedor) de posiciones abiertas.

    Solo lectura: no se aplican al libro (el cobro se registra a mano). Cada
    fila lleva fuente y fechas reales del registro; nada proyectado.
    """
    since = date.today() - timedelta(days=days)
    rows = db.execute(
        select(DividendRecord, Company)
        .join(Company, Company.id == DividendRecord.company_id)
        .where(
            DividendRecord.ex_date >= since,
            DividendRecord.company_id.in_(
                select(Position.company_id).where(
                    Position.quantity > 0,
                    *tenant_filters(db, Position),
                )
            ),
            *tenant_filters(db, DividendRecord),
        )
        .order_by(DividendRecord.ex_date.desc(), Company.ticker)
    ).all()
    kept, uncertain = resolve_yahoo_events(
        [record for record, _ in rows]
    )
    kept_ids = {id(record) for record in kept}
    tickers = {company.id: company.ticker for _, company in rows}
    rows = [(record, company) for record, company in rows if id(record) in kept_ids]
    out = []
    for record, company in rows:
        pay = f" · pago {_fecha_es(record.pay_date)}" if record.pay_date else ""
        out.append(
            {
                "id": None,
                "ticker": company.ticker,
                "action_type": "dividend",
                "effective_date": record.ex_date.isoformat(),
                "ratio": None,
                "description": (
                    f"Dividendo de {record.amount.normalize():f} {record.currency} por acción"
                    f"{pay} · fuente {_source_label(record.source)}"
                    f"{' (importe ajustado por splits)' if record.source == 'yahoo_finance' else ''}"
                ),
                "applied": None,
                "applied_at": None,
                "historical": False,
                "no_position": False,
                "in_portfolio": True,
                "declared": True,
                "amount_per_share": float(record.amount),
                "currency": record.currency,
                "pay_date": record.pay_date.isoformat() if record.pay_date else None,
                "source": record.source,
            }
        )
    for event in uncertain:
        amounts = ", ".join(f"{a.normalize():f}" for a in event.amounts)
        out.append(
            {
                "id": None,
                "ticker": tickers.get(event.company_id, ""),
                "action_type": "dividend",
                "effective_date": event.ex_date.isoformat(),
                "ratio": None,
                "description": (
                    f"Importe incierto: {amounts} {event.currency} en la misma fecha ex"
                ),
                "applied": None,
                "applied_at": None,
                "historical": False,
                "no_position": False,
                "in_portfolio": True,
                "declared": False,
                "amount_per_share": None,
                "currency": event.currency,
                "pay_date": None,
                "source": "yahoo_finance",
            }
        )
    out.sort(key=lambda item: item["effective_date"], reverse=True)
    return out


@router.post("/splits/sync")
async def sync_portfolio_splits(db: Session = Depends(get_db)) -> dict:
    """Ingest historical splits for held companies from the data provider.

    Rows arrive UNAPPLIED with source provenance; apply them explicitly via
    /corporate-actions/{id}/apply after verifying against issuer/exchange
    notices. Provider failures mark the symbol unavailable.
    """
    # La ingesta mezcla sqlalchemy y el proveedor entre sus awaits: hilo del
    # pool con la corutina puenteado, no el event loop.
    return await run_in_threadpool(
        lambda: run_from_any_context(SplitIngestionService().sync_portfolio(db))
    )




@router.get("/sync-status")
def sync_status(db: Session = Depends(get_db)) -> dict:
    """Última importación REAL de datos por fuente (None = nunca importó nada).

    Es la fecha del último registro importado del proveedor (fetched_at): una
    sincronización que no trajo filas nuevas no deja huella, así que no se
    presenta como "última comprobación".
    """
    dividends = db.scalar(
        select(func.max(DividendRecord.fetched_at)).where(
            *tenant_filters(db, DividendRecord)
        )
    )
    splits = db.scalar(
        select(func.max(CorporateAction.fetched_at)).where(
            CorporateAction.fetched_at.is_not(None),
            *tenant_filters(db, CorporateAction),
        )
    )
    return {
        "dividends_last_import": dividends.isoformat() if dividends else None,
        "splits_last_import": splits.isoformat() if splits else None,
    }


@router.get("")
def list_actions(
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    db: Session = Depends(get_db),
) -> list[dict]:
    service = CorporateActionService()
    actions = service.list_actions(db, limit=limit)
    # Lote: tickers en 1 query (anti N+1 de db.get por acción).
    company_ids = {action.company_id for action in actions if action.company_id}
    tickers = (
        {
            row[0]: row[1]
            for row in db.execute(
                select(Company.id, Company.ticker).where(Company.id.in_(company_ids))
            ).all()
        }
        if company_ids
        else {}
    )
    firsts = service.first_trade_dates(db, company_ids)
    held = service.companies_with_holding(db, company_ids)
    in_portfolio = service.companies_in_portfolio(db, company_ids)
    payload = [
        _payload(
            action,
            tickers.get(action.company_id),
            firsts.get(action.company_id),
            action.company_id in held,
            action.company_id in in_portfolio,
        )
        for action in actions
    ]
    # Orden único por fecha: los dividendos declarados se añadían al final
    # sin importar su fecha ex, rompiendo el orden de la lista.
    merged = payload + _declared_dividends(db)
    merged.sort(
        key=lambda item: (item["effective_date"] or "", item["ticker"] or ""),
        reverse=True,
    )
    return merged


@router.post("", status_code=201)
def create_action(payload: CorporateActionInput, db: Session = Depends(get_db)) -> dict:
    service = CorporateActionService()
    try:
        action = service.create_action(
            db,
            ticker=payload.ticker,
            action_type=payload.action_type,
            effective_date=payload.effective_date,
            ratio=Decimal(str(payload.ratio)),
            description=payload.description,
            apply_now=payload.apply_now,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    company = db.get(Company, action.company_id)
    held = service.companies_with_holding(db, {action.company_id}) if action.company_id else set()
    in_portfolio = service.companies_in_portfolio(db, {action.company_id}) if action.company_id else set()
    return _payload(
        action,
        company.ticker if company else None,
        has_holding=action.company_id in held,
        in_portfolio=action.company_id in in_portfolio,
    )


@router.post("/{action_id}/apply")
def apply_action(action_id: int, db: Session = Depends(get_db)) -> dict:
    service = CorporateActionService()
    try:
        action = service.apply_action(db, action_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    company = db.get(Company, action.company_id)
    held = service.companies_with_holding(db, {action.company_id}) if action.company_id else set()
    in_portfolio = service.companies_in_portfolio(db, {action.company_id}) if action.company_id else set()
    return _payload(
        action,
        company.ticker if company else None,
        has_holding=action.company_id in held,
        in_portfolio=action.company_id in in_portfolio,
    )


@router.delete("/{action_id}", status_code=204)
def delete_action(action_id: int, db: Session = Depends(get_db)) -> None:
    service = CorporateActionService()
    try:
        if not service.delete_action(db, action_id):
            raise HTTPException(status_code=404, detail="Corporate action not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
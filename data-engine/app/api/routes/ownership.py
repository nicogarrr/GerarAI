"""Institutional ownership endpoints (SEC Form 13F, reviewed managers only,
y SC 13D/13G de titulares >5% ya ingeridos)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.ui_errors import ui_error
from app.schemas.api import (
    ManagerChangesOut,
    ManagerHoldingsOut,
    OwnershipManagersOut,
    Schedule13DGResponseOut,
)
from app.services import schedule13dg_monitor, schedule13dg_service
from app.services.manager_holding_ingestion_service import (
    LIMITATIONS,
    REVIEWED_MANAGERS,
    ManagerHoldingIngestionService,
)

router = APIRouter()


@router.get("/managers", response_model=OwnershipManagersOut)
def list_managers() -> dict:
    """Reviewed managers available for 13F sync (exact CIK, never inferred)."""
    return {
        "managers": [{"cik": cik, "name": name} for cik, name in REVIEWED_MANAGERS.items()],
        "limitations": LIMITATIONS,
    }


@router.post("/managers/sync-async", status_code=202)
def sync_managers_async(db: Session = Depends(get_db)) -> dict:
    """Encola el actor semanal de carteras para este tenant y responde de inmediato.

    La primera carga de una cuenta nueva no espera al cron del lunes 04:20 ni
    bloquea la peticion durante los minutos que tarda la descarga de la SEC:
    el actor `sync_investor_holdings` hace el trabajo con el contexto de
    tenant del solicitante.
    """
    from app.workers.dramatiq_app import sync_investor_holdings

    message = sync_investor_holdings.send(
        tenant_id=db.info.get("tenant_id"),
        user_id=db.info.get("user_id"),
    )
    return {"status": "queued", "broker_message_id": str(message.message_id)}


@router.post("/managers/sync")
def sync_managers(
    cik: str | None = None,
    periods: Annotated[int, Query(ge=2, le=40)] = 2,
    db: Session = Depends(get_db),
) -> dict:
    """Sync the latest 13F reports (2 periods by default; up to 40 for a backfill).

    Sin ``cik`` recorre todos los gestores revisados dentro de la misma peticion
    HTTP: con periods alto (hasta 40) es lento; para un backfill usar ``cik``.
    """
    service = ManagerHoldingIngestionService()
    extra = {} if periods == 2 else {"periods": periods}
    if cik:
        return service.sync_manager(db, cik=cik, **extra)
    return service.sync_all(db, **extra)


@router.get("/managers/{cik}/changes", response_model=ManagerChangesOut)
def manager_changes(cik: str, db: Session = Depends(get_db)) -> dict:
    """Quarter-over-quarter 13F position changes for a reviewed manager."""
    return ManagerHoldingIngestionService().changes(db, cik=cik)


@router.get("/managers/{cik}/holdings", response_model=ManagerHoldingsOut)
def manager_holdings(cik: str, db: Session = Depends(get_db)) -> dict:
    """Latest 13F report holdings for a reviewed manager, as filed."""
    from app.services.investor_autosync import maybe_autosync_holdings

    maybe_autosync_holdings(db)
    return ManagerHoldingIngestionService().latest_holdings(db, cik=cik)


@router.get("/institutions/{ticker}")
def institutional_holders_route(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Todos los gestores 13F de una acción (SEC Form 13F Data Sets): mayores
    tenedores, quién compra y quién vende frente al trimestre anterior."""
    from app.services.institutional_holders import institutional_holders

    result = institutional_holders(db, ticker)
    if result is None:
        raise HTTPException(status_code=404, detail="company not found")
    return result


@router.get("/institutions/{ticker}/activity")
def institutional_activity_route(
    ticker: str,
    status: Literal["all", "aumenta", "reduce", "nuevo", "vende_todo"] = "all",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict:
    """Stored activity only. Never refresh, recalculate or enqueue from GET."""
    from app.services.institutional_activity import institutional_activity

    result = institutional_activity(db, ticker, status=status, page=page, page_size=page_size)
    if result is None:
        raise HTTPException(status_code=404, detail="company not found")
    return result


@router.get("/funds/{ticker}")
def fund_holders_route(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Fondos y ETF de EE. UU. que tienen la acción, con su peso (SEC Form N-PORT
    Data Sets): los de más acciones y aquellos donde más pesa."""
    from app.services.fund_holders import fund_holders

    result = fund_holders(db, ticker)
    if result is None:
        raise HTTPException(status_code=404, detail="company not found")
    return result


@router.get("/schedule-13dg", response_model=Schedule13DGResponseOut)
def schedule_13dg(
    ticker: str = Query(min_length=1, max_length=20),
    db: Session = Depends(get_db),
) -> dict:
    """Filings SC 13D/13G persistidos del ticker; campos no parseados = N/D."""
    return schedule13dg_service.filings_for_ticker(db, ticker)


@router.post("/schedule-13dg/sync")
def schedule_13dg_sync(
    ticker: str = Query(min_length=1, max_length=20),
    db: Session = Depends(get_db),
) -> dict:
    """Ingesta acotada de SC 13D/13G para UN ticker SEGUIDO.

    "Seguido" = watchlist o cartera del tenant (misma definicion que el
    monitor diario); cualquier otro ticker se rechaza con 404 en lugar de
    gastar peticiones a la SEC en un emisor que el usuario no sigue.
    """
    from app.services.insider_monitor import watchlist_tickers

    tenant_id = db.info.get("tenant_id")
    normalized = ticker.strip().upper()
    if normalized not in watchlist_tickers(db, tenant_id):
        raise HTTPException(
            status_code=404,
            detail=ui_error(404, "ownership_scope_limited", ticker=normalized).detail,
        )
    return schedule13dg_monitor.scan(
        db,
        tenant_id=tenant_id,
        tickers=[normalized],
    )

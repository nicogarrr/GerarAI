"""Tesis viva al dia: hitos, linea temporal desde publicacion y decision."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.company_resolver import resolve_company
from app.services.thesis_watch import decide_watch_event, watch_enabled, watch_timeline

router = APIRouter()


class WatchDecisionRequest(BaseModel):
    decision: str  # mantener | actualizar | descartar
    actor: str | None = None


@router.get("/{ticker}/thesis-watch")
def get_thesis_watch(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    timeline = watch_timeline(db, company)
    timeline["enabled"] = watch_enabled()
    return timeline


@router.post("/{ticker}/thesis-watch/events/{event_id}/decision")
def post_watch_decision(
    ticker: str,
    event_id: int,
    payload: WatchDecisionRequest,
    db: Session = Depends(get_db),
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        return decide_watch_event(
            db,
            event_id,
            decision=payload.decision,
            actor=payload.actor,
            company_id=company.id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Event not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

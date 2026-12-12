"""Eventos de producto propios y panel interno de recurrencia.

POST /product-metrics/events: el frontend firmado registra una accion de
la allowlist (ver app.services.product_metrics). Sin texto libre.
GET /product-metrics/summary: agregados DAU/WAU/MAU, activacion,
retencion y cohortes. Solo el propietario (GLOBAL_ALERT_OWNER_USER_ID);
sin esa variable configurada responde 403 (fail-closed): un agregado
cross-tenant nunca se sirve a un usuario normal.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.local_date import local_today
from app.core.tenancy import session_tenant_id
from app.models import ProductEvent
from app.services.product_metrics import EventRow, record_event, summarize

router = APIRouter()

# Ventana maxima del panel: cohortes D30 + activacion anual caben de sobra
# y la consulta queda acotada aunque la tabla crezca.
_SUMMARY_WINDOW_DAYS = 400


class ProductEventIn(BaseModel):
    event: str = Field(min_length=1, max_length=60)
    props: dict[str, str] = Field(default_factory=dict)


@router.post("/events", status_code=201)
def create_product_event(payload: ProductEventIn, db: Session = Depends(get_db)) -> dict:
    user_id = db.info.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="sin identidad de usuario")
    try:
        row = record_event(
            db,
            tenant_id=session_tenant_id(db),
            user_id=str(user_id),
            event=payload.event,
            props=payload.props,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"id": row.id, "event": row.event}


@router.get("/summary")
def product_metrics_summary(db: Session = Depends(get_db)) -> dict:
    owner = get_settings().global_alert_owner_user_id
    if not owner or str(db.info.get("user_id") or "") != owner:
        raise HTTPException(status_code=403, detail="solo el propietario")
    since = datetime.now(UTC) - timedelta(days=_SUMMARY_WINDOW_DAYS)
    stmt = (
        select(
            ProductEvent.actor_key,
            ProductEvent.event,
            ProductEvent.occurred_at,
            ProductEvent.props,
        )
        .where(ProductEvent.occurred_at >= since)
        .execution_options(include_all_tenants=True)
    )
    rows = [EventRow(*row) for row in db.execute(stmt).all()]
    return summarize(rows, today=local_today())

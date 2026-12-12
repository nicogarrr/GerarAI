"""Public Deals: deals cash US explicados para principiantes (tras flag).

Con ``PUBLIC_DEALS_ENABLED`` apagado (defecto) todo responde 404: la sección
no existe hasta que el dueño la encienda. La lista solo sirve deals completos
(precio cash verificado en el filing) y anunciados.
"""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.public_deal import PublicDeal
from app.services import public_deals as service

router = APIRouter()


def _require_enabled() -> None:
    if not service.public_deals_enabled():
        raise HTTPException(status_code=404, detail="public_deals_disabled")


@router.get("")
def list_public_deals(
    sort: str = Query(default="spread", pattern="^(spread|annualized|announced)$"),
    db: Session = Depends(get_db),
) -> dict:
    _require_enabled()
    return service.list_deals(db, sort=sort)


@router.get("/{deal_id}")
def get_public_deal(deal_id: int, db: Session = Depends(get_db)) -> dict:
    _require_enabled()
    row = db.get(PublicDeal, deal_id)
    # Fail-closed tambien por id: un incompleto no se publica ni adivinando
    # la URL; solo completos (anunciado/cerrado/roto, con su estado).
    if row is None or row.completeness != "completo":
        raise HTTPException(status_code=404, detail="deal_not_found")
    payload = service.deal_payload(db, row, today=datetime.now(UTC).date())
    payload["disclaimer"] = service.DISCLAIMER
    return payload

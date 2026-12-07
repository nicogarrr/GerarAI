"""GET /moat/ranking: ranking cross-empresa de foso (solo lectura, datos propios)."""

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.moat_ranking_service import MoatRankingService

router = APIRouter()


@router.get("/ranking")
def moat_ranking(
    sector: str | None = Query(default=None),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    format: str = Query(default="json", pattern="^(json|csv)$"),
    db: Session = Depends(get_db),
):
    service = MoatRankingService()
    payload = service.ranking(db, sector=sector, min_confidence=min_confidence)
    if format == "csv":
        return Response(
            content=service.ranking_csv(payload),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="moat-ranking.csv"'},
        )
    return payload

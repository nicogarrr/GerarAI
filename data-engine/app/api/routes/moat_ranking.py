"""GET /moat/ranking: ranking cross-empresa de foso (solo lectura, datos propios)."""

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.moat_ranking_service import MoatRankingService

router = APIRouter()


class MoatRankingMarketStructureOut(BaseModel):
    structure: str
    label: str


class MoatRankingEntryOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    ticker: str
    name: str | None = None
    sector: str | None = None
    country: str | None = None
    market_structure: MoatRankingMarketStructureOut
    assessed_categories: int
    score_versions: list[str]
    current_policy_only: bool
    evaluated_categories: int | None = None
    aggregate: float | None = None
    reason: str | None = None


class MoatRankingFiltersOut(BaseModel):
    sector: str | None = None
    min_confidence: float | None = None


class MoatRankingOut(BaseModel):
    method: str
    basis: str
    filters: MoatRankingFiltersOut
    evaluated: list[MoatRankingEntryOut]
    not_evaluable: list[MoatRankingEntryOut]


@router.get("/ranking", response_model=MoatRankingOut, response_model_exclude_unset=True)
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

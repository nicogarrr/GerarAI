"""GET /short-volume/ranking: ranking cross-empresa de volumen corto diario
FINRA, solo lectura sobre filas persistidas (sin llamadas a proveedor)."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.short_volume_ranking_service import ShortVolumeRankingService

router = APIRouter()


class ShortVolumeCoverageOut(BaseModel):
    companies_ranked: int
    companies_not_ranked: int
    trade_dates: list[str]
    scope_note: str


class ShortVolumeRankedOut(BaseModel):
    ticker: str
    name: str
    trade_date: str
    short_volume: int | None = None
    total_volume: int | None = None
    short_volume_ratio: float
    markets: str | None = None
    stale: bool
    fetched_at: str


class ShortVolumeNotRankedOut(BaseModel):
    ticker: str
    reason: str


class ShortVolumeRankingOut(BaseModel):
    method: str
    basis: str
    generated_at: str
    coverage: ShortVolumeCoverageOut
    ranked: list[ShortVolumeRankedOut]
    not_ranked: list[ShortVolumeNotRankedOut]


@router.get("/ranking", response_model=ShortVolumeRankingOut)
def short_volume_ranking(db: Session = Depends(get_db)):
    return ShortVolumeRankingService().ranking(db)

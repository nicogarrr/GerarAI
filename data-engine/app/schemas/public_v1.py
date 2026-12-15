"""Published response documentation for the public v1 API."""
from typing import Literal

from pydantic import BaseModel, Field


class PublicV1Meta(BaseModel):
    request_id: str


class PublicWatchlistItem(BaseModel):
    symbol: str
    company: str | None
    added_at: str | None = Field(description="Fecha y hora registradas en ISO 8601, si constan.")
    api_path: str


class PublicWatchlistPage(BaseModel):
    items: list[PublicWatchlistItem]
    total: int = Field(ge=0, description="Número de filas devueltas, no el total de la lista.")
    limit: int = Field(ge=1, le=500)
    offset: int = Field(ge=0)
    has_more: bool
    next_offset: int | None = Field(description="Offset de la página siguiente; null si no queda otra.")
    source: Literal["GerarAI"]
    api_path: Literal["/api/v1/watchlist"]


class PublicWatchlistResponse(BaseModel):
    data: PublicWatchlistPage
    meta: PublicV1Meta

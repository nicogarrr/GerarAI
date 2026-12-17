"""Perfil inversor opt-in, seguir inversor y copiar cartera pública.

Todo exige sesión: el perfil es público solo para miembros que han
iniciado sesión, no para internet abierto. Sin opt-in del titular el
perfil responde 404, igual que uno inexistente.
"""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.routes.shared_lists import SharedListOut
from app.core.database import get_db
from app.services import community_profiles as service
from app.services.thesis_comments import CommentError


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(dependencies=[Depends(_private)])


class ProfileSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bio: str = Field(default="", max_length=280)
    profile_public: bool = False
    portfolio_public: bool = False


class ProfileSettingsOut(BaseModel):
    username: str | None = None
    bio: str
    profile_public: bool
    portfolio_public: bool
    exists: bool


class PortfolioItem(BaseModel):
    symbol: str
    company: str | None = None
    weight_pct: float | None = None


class PublicPortfolio(BaseModel):
    items: list[PortfolioItem]
    items_total: int = 0
    truncated: bool = False
    note: str
    weights_unavailable_reason: Literal["mixed_valuation_bases"] | None = None


class ProfileThesis(BaseModel):
    # ticker nulo: publicación de comunidad sin empresa asociada.
    ticker: str | None = None
    company: str | None = None
    version: int
    rating: str
    updated_at: datetime
    # Solo publicaciones subidas a Comunidad: título y destino de
    # lectura (/comunidad?leer=<publication_id>). Generadas: nulos.
    title: str | None = None
    publication_id: int | None = None
    visibility: Literal["public", "paid"] | None = None


class InvestorProfileOut(BaseModel):
    username: str
    bio: str
    mine: bool
    following: bool
    followers: int
    following_count: int
    portfolio_public: bool
    portfolio: PublicPortfolio | None = None
    theses: list[ProfileThesis]
    lists: list[SharedListOut]
    updated_at: datetime


class ProfileSummary(BaseModel):
    username: str
    bio: str
    mine: bool
    following: bool
    followers: int
    portfolio_public: bool


class ProfilesOut(BaseModel):
    profiles: list[ProfileSummary]


class FollowOut(BaseModel):
    followed: bool
    author: str | None = None


class CopyPortfolioOut(BaseModel):
    added: int
    already: int
    author: str
    items: list[PortfolioItem]
    items_total: int = 0
    truncated: bool = False
    omitted: int = 0
    orders_placed: bool


def _run(fn, db: Session, *args) -> dict:
    try:
        return fn(db, *args)
    except CommentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/profile/me", response_model=ProfileSettingsOut)
def my_profile_settings(db: Session = Depends(get_db)) -> dict:
    return _run(service.my_settings, db)


@router.put("/profile/me", response_model=ProfileSettingsOut)
def update_my_profile_settings(
        payload: ProfileSettingsIn, db: Session = Depends(get_db)) -> dict:
    return _run(service.update_my_settings, db, payload.bio,
                payload.profile_public, payload.portfolio_public)


@router.get("/profiles", response_model=ProfilesOut)
def discover_profiles(db: Session = Depends(get_db)) -> dict:
    return _run(service.discover, db)


@router.get("/profiles/following", response_model=ProfilesOut)
def following_profiles(db: Session = Depends(get_db)) -> dict:
    return _run(service.following, db)


@router.get("/profiles/{username}", response_model=InvestorProfileOut)
def investor_profile(username: str, db: Session = Depends(get_db)) -> dict:
    return _run(service.get_profile, db, username)


@router.post("/profiles/{username}/follow", response_model=FollowOut,
             response_model_exclude_none=True)
def follow_investor(username: str, db: Session = Depends(get_db)) -> dict:
    return _run(service.follow, db, username)


@router.delete("/profiles/{username}/follow", response_model=FollowOut,
               response_model_exclude_none=True)
def unfollow_investor(username: str, db: Session = Depends(get_db)) -> dict:
    return _run(service.unfollow, db, username)


@router.post("/profiles/{username}/copy-portfolio",
             response_model=CopyPortfolioOut)
def copy_investor_portfolio(
        username: str, db: Session = Depends(get_db)) -> dict:
    return _run(service.copy_portfolio, db, username)

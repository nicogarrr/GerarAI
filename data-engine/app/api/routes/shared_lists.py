"""Listas compartibles/carteras modelo, objetivos e informe mensual (P6).

Todo exige sesión salvo la lectura por token, que abre su propia sesión
porque el token es la única identidad (mismo patrón que la tesis pública).
"""
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services import shared_lists as service
from app.services.thesis_comments import CommentError


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(dependencies=[Depends(_private)])
public_router = APIRouter(dependencies=[Depends(_private)])
RowId = Annotated[int, Field(gt=0, le=2_147_483_647)]


class SharedListIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["watchlist", "model"]
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=280)
    visibility: Literal["link", "community"] = "link"


class SharedListItem(BaseModel):
    symbol: str
    company: str | None = None
    weight_pct: float | None = None


class SharedListOut(BaseModel):
    id: int
    kind: str
    title: str
    description: str
    visibility: str
    author: str
    items: list[SharedListItem]
    created_at: datetime
    revoked: bool
    mine: bool
    items_total: int | None = None


class CreatedSharedListOut(SharedListOut):
    # El token en claro solo viaja en la respuesta de creación, una vez;
    # ninguna lectura (propias, biblioteca, público por token) lo expone.
    token: str


class SharedListsOut(BaseModel):
    lists: list[SharedListOut]


class CopyResult(BaseModel):
    added: int
    already: int
    title: str


class GoalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    target_amount: float = Field(gt=0, allow_inf_nan=False)
    current_amount: float = Field(default=0, ge=0, allow_inf_nan=False)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    target_date: date | None = None


class GoalUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_amount: float = Field(ge=0, allow_inf_nan=False)


class GoalOut(BaseModel):
    id: int
    title: str
    target_amount: float
    current_amount: float
    currency: str
    target_date: str | None
    progress_pct: float | None
    created_at: datetime


class GoalsOut(BaseModel):
    goals: list[GoalOut]


class MonthlyReportOut(BaseModel):
    month: str
    markdown: str
    snapshots: int
    alerts: int


def _run(fn, db: Session, *args) -> dict:
    try:
        return fn(db, *args)
    except CommentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/lists", status_code=201, response_model=CreatedSharedListOut)
def create_list(payload: SharedListIn, db: Session = Depends(get_db)) -> dict:
    return _run(service.create, db, payload.kind, payload.title,
                payload.description, payload.visibility)


@router.get("/lists/mine", response_model=SharedListsOut)
def my_lists(db: Session = Depends(get_db)) -> dict:
    return _run(service.mine, db)


@router.get("/lists/community", response_model=SharedListsOut)
def community_lists(db: Session = Depends(get_db)) -> dict:
    return _run(service.community_library, db)


@router.post("/lists/{list_id}/revoke")
def revoke_list(list_id: RowId, db: Session = Depends(get_db)) -> dict:
    return _run(service.revoke, db, list_id)


@router.post("/lists/{list_id}/copy", response_model=CopyResult)
def copy_community_list(list_id: RowId, db: Session = Depends(get_db)) -> dict:
    return _run(service.copy_community_list, db, list_id)


@router.post("/lists/by-token/{token}/copy", response_model=CopyResult)
def copy_list(token: str, db: Session = Depends(get_db)) -> dict:
    return _run(service.copy_to_watchlist, db, token)


@public_router.get("/lists/by-token/{token}", response_model=SharedListOut)
def public_list(token: str) -> dict:
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        payload = service.public_payload(db, token)
    finally:
        db.close()
    if payload is None:
        raise HTTPException(status_code=404, detail="Lista no disponible.")
    return payload


@router.get("/goals", response_model=GoalsOut)
def list_goals(db: Session = Depends(get_db)) -> dict:
    return _run(service.goals, db)


@router.post("/goals", status_code=201, response_model=GoalOut)
def create_goal(payload: GoalIn, db: Session = Depends(get_db)) -> dict:
    return _run(service.create_goal, db, payload.title, payload.target_amount,
                payload.current_amount, payload.currency, payload.target_date)


@router.patch("/goals/{goal_id}", response_model=GoalOut)
def update_goal(goal_id: RowId, payload: GoalUpdateIn,
                db: Session = Depends(get_db)) -> dict:
    return _run(service.update_goal, db, goal_id, payload.current_amount)


@router.delete("/goals/{goal_id}")
def delete_goal(goal_id: RowId, db: Session = Depends(get_db)) -> dict:
    return _run(service.delete_goal, db, goal_id)


@router.get("/monthly-report", response_model=MonthlyReportOut)
def monthly_report(month: str = Query(pattern=r"^\d{4}-\d{2}$"),
                   db: Session = Depends(get_db)) -> dict:
    return _run(service.monthly_report, db, month)

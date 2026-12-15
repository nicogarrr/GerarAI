"""Comunidad de tesis: subir la propia, visibilidad, adopción y correcciones.

El pago está preparado sin cobrar: ``POST /{id}/checkout`` responde
``prepared_no_charge`` y no concede acceso hasta que existan Stripe y
revisión legal.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.services import community_thesis_service as service
from app.services.document_ingestion_service import MAX_DOCUMENT_BYTES

router = APIRouter()


# --- Contrato de respuesta (OpenAPI -> tipos TS del frontend) -------------
# Antes cada ruta devolvia ``dict``: el OpenAPI llevaba
# additionalProperties y el cliente TS generado ni siquiera incluia
# /api/community-theses, asi que el frontend tipaba a mano. Estos modelos
# son la forma exacta de community_thesis_service._serialize y afines.

class CommunityThesisCorrectionOut(BaseModel):
    id: int
    kind: str
    claim_excerpt: str
    correction: str
    citation: dict[str, Any]
    status: str
    created_at: str | None


class CommunityThesisChunkOut(BaseModel):
    chunk_index: int
    content: str
    page_number: int | None
    section_title: str | None


class CommunityThesisOut(BaseModel):
    id: int
    title: str
    ticker: str | None
    summary: str
    author: str | None
    visibility: str
    price_cents: int | None
    currency: str
    paywall_status: str | None
    version: int
    mine: bool
    can_read_full: bool
    adopted: bool
    adopted_version: int | None
    update_available: bool
    corrections_count: int
    like_count: int
    my_like: bool
    comment_count: int
    fork_count: int
    forked_from_publication_id: int | None
    forked_from_author: str | None
    updated_at: str | None


class CommunityThesisDetailOut(CommunityThesisOut):
    corrections: list[CommunityThesisCorrectionOut]
    chunks: list[CommunityThesisChunkOut]


class CommunityThesisCorrectionsOut(CommunityThesisDetailOut):
    corrections_created: int


class CommunityThesisFeedOut(BaseModel):
    items: list[CommunityThesisOut]
    paywall_status: str


class CommunityThesisCheckoutOut(BaseModel):
    status: str
    charged: bool
    entitlement_granted: bool
    price_cents: int | None
    currency: str
    message: str


class CommunityThesisAdoptedOut(BaseModel):
    adopted: bool


class CommunityThesisCommentOut(BaseModel):
    id: int
    author: str | None
    body: str
    mine: bool
    can_delete: bool
    created_at: str | None


class CommunityThesisCommentsOut(BaseModel):
    items: list[CommunityThesisCommentOut]


class CommunityThesisDeletedOut(BaseModel):
    deleted: bool
    id: int


class CommunityThesisLikeOut(BaseModel):
    liked: bool
    like_count: int


class CommunityNotificationOut(BaseModel):
    kind: str
    actor: str | None
    publication_id: int
    publication_title: str
    excerpt: str | None
    created_at: str | None


class CommunityNotificationChannelsOut(BaseModel):
    email: bool
    push: bool


class CommunityNotificationsOut(BaseModel):
    items: list[CommunityNotificationOut]
    channels: CommunityNotificationChannelsOut


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.CommunityThesisError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _read_limited(file: UploadFile) -> bytes:
    content = bytearray()
    while chunk := await file.read(1024 * 1024):
        content.extend(chunk)
        if len(content) > MAX_DOCUMENT_BYTES:
            raise HTTPException(status_code=413, detail="El documento supera el límite de 15 MB.")
    return bytes(content)


@router.get("", response_model=CommunityThesisFeedOut)
def feed(limit: int = 50, q: str | None = None,
         db: Session = Depends(get_db)) -> dict:
    return _call(service.feed, db, limit=limit, query=q)


@router.post("/upload", response_model=CommunityThesisDetailOut)
async def upload(
    title: str = Form(..., min_length=2, max_length=400),
    summary: str = Form(default="", max_length=2000),
    ticker: str | None = Form(default=None, max_length=32),
    visibility: str = Form(default="private"),
    price_cents: int | None = Form(default=None),
    language: str = Form(default="es", max_length=20),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    content = await _read_limited(file)
    return await run_in_threadpool(
        _call, service.publish_upload, db,
        title=title, summary=summary, ticker=ticker, visibility=visibility,
        price_cents=price_cents, language=language, content=content,
        filename=file.filename or "tesis.bin", content_type=file.content_type,
    )


@router.get("/notifications", response_model=CommunityNotificationsOut)
def notifications(limit: int = 50, db: Session = Depends(get_db)) -> dict:
    return _call(service.notifications, db, limit=limit)


@router.get("/{publication_id}", response_model=CommunityThesisDetailOut)
def detail(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.detail, db, publication_id)


class VisibilityUpdate(BaseModel):
    visibility: str = Field(max_length=16)
    price_cents: int | None = None
    summary: str | None = Field(default=None, max_length=2000)


@router.patch("/{publication_id}/visibility", response_model=CommunityThesisDetailOut)
def visibility(publication_id: int, payload: VisibilityUpdate,
               db: Session = Depends(get_db)) -> dict:
    return _call(service.update_visibility, db, publication_id,
                 visibility=payload.visibility, price_cents=payload.price_cents,
                 summary=payload.summary)


@router.post("/{publication_id}/version", response_model=CommunityThesisDetailOut)
async def new_version(publication_id: int, file: UploadFile = File(...),
                      language: str = Form(default="es", max_length=20),
                      db: Session = Depends(get_db)) -> dict:
    content = await _read_limited(file)
    return await run_in_threadpool(
        _call, service.publish_new_version, db, publication_id,
        content=content, filename=file.filename or "tesis.bin",
        content_type=file.content_type, language=language,
    )


@router.post("/{publication_id}/adopt", response_model=CommunityThesisDetailOut)
def adopt(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.adopt, db, publication_id)


@router.post("/{publication_id}/sync", response_model=CommunityThesisDetailOut)
def sync(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.sync_adoption, db, publication_id)


@router.delete("/{publication_id}/adopt", response_model=CommunityThesisAdoptedOut)
def unadopt(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.unadopt, db, publication_id)


@router.post("/{publication_id}/checkout", response_model=CommunityThesisCheckoutOut)
def checkout(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.checkout_prepared, db, publication_id)


@router.post("/{publication_id}/corrections/check", response_model=CommunityThesisCorrectionsOut)
def corrections_check(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.check_corrections, db, publication_id)


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


@router.get("/{publication_id}/comments", response_model=CommunityThesisCommentsOut)
def comments(publication_id: int, limit: int = 100,
             db: Session = Depends(get_db)) -> dict:
    return _call(service.list_comments, db, publication_id, limit=limit)


@router.post("/{publication_id}/comments", response_model=CommunityThesisCommentOut)
def create_comment(publication_id: int, payload: CommentCreate,
                   db: Session = Depends(get_db)) -> dict:
    return _call(service.create_comment, db, publication_id, payload.body)


@router.delete("/{publication_id}/comments/{comment_id}", response_model=CommunityThesisDeletedOut)
def delete_comment(publication_id: int, comment_id: int,
                   db: Session = Depends(get_db)) -> dict:
    return _call(service.delete_comment, db, publication_id, comment_id)


@router.post("/{publication_id}/like", response_model=CommunityThesisLikeOut)
def like(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.toggle_like, db, publication_id)


@router.post("/{publication_id}/fork", response_model=CommunityThesisDetailOut)
def fork(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.fork, db, publication_id)

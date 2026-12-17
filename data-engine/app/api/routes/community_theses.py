"""Comunidad de tesis: subir la propia, visibilidad, adopción y correcciones.

El pago está preparado sin cobrar: ``POST /{id}/checkout`` responde
``prepared_no_charge`` y no concede acceso hasta que existan Stripe y
revisión legal.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.services import community_comment_moderation as moderation
from app.services import community_thesis_service as service
from app.services.document_ingestion_service import MAX_DOCUMENT_BYTES

router = APIRouter()
# Solo conteos agregados para la página pública /comunidad-de-tesis: se
# monta en main.py fuera de private_dependencies, con límite por IP y
# ANTES del router privado, para que /public-summary no caiga en
# /{publication_id}. Sin identidad ni contenido (ver public_summary).
public_router = APIRouter()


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
    # Default False: clientes y fixtures anteriores no se rompen; el
    # servicio siempre los rellena (seguir desde la tarjeta/comentario).
    author_following: bool = False
    author_profile_public: bool = False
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
    preview_only: bool


class CommunityThesisFeedOut(BaseModel):
    items: list[CommunityThesisOut]
    paywall_status: str
    # Paginación real del servicio: sin estos campos el response_model
    # los recortaba y el feed se truncaba en silencio a 50 tesis.
    total: int
    returned: int
    limit: int
    offset: int
    has_more: bool
    next_offset: int | None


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
    author_following: bool = False
    author_profile_public: bool = False
    body: str
    mine: bool
    can_delete: bool
    created_at: str | None


class CommunityThesisCommentsOut(BaseModel):
    items: list[CommunityThesisCommentOut]
    total: int
    returned: int
    limit: int
    offset: int
    has_more: bool
    next_offset: int | None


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
    has_more: bool = False


class CommunityPublicSummaryOut(BaseModel):
    public_theses: int
    authors: int
    comments: int
    public_profiles: int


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


@public_router.get("/public-summary", response_model=CommunityPublicSummaryOut)
def public_summary() -> dict:
    """Conteos de la comunidad para quien aún no tiene cuenta.

    Sin identidad firmada y con límite por IP (main.py). Abre su propia
    sesión porque no hay tenant que firmar; el servicio solo devuelve
    cifras agregadas, nunca títulos, autores ni texto.
    """
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        return service.public_summary(db)
    finally:
        db.close()


@router.get("", response_model=CommunityThesisFeedOut)
def feed(limit: int = Query(50, ge=1, le=100),
         offset: int = Query(0, ge=0, le=1_000_000_000),
         q: str | None = None,
         db: Session = Depends(get_db)) -> dict:
    return _call(service.feed, db, limit=limit, offset=offset, query=q)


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



class CommunityCommentReportIn(BaseModel):
    reason: Literal["spam", "abuso", "datos_falsos", "datos_personales", "promesa", "otro"]


class CommunityCommentReportedOut(BaseModel):
    reported: bool


class CommunityCommentModerationIn(BaseModel):
    action: Literal["restore", "remove"]


class CommunityCommentModeratedOut(BaseModel):
    id: int
    status: Literal["visible", "removed"]


class CommunityCommentReviewItem(CommunityCommentModeratedOut):
    publication_id: int
    body: str
    reports: dict[str, int]
    created_at: datetime


class CommunityCommentReviewOut(BaseModel):
    items: list[CommunityCommentReviewItem]
    next_after_id: int | None



@router.get("/moderation/comments", response_model=CommunityCommentReviewOut)
def comment_review_queue(response: Response, state: Literal["pending", "removed"] = "pending",
                         after_id: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100),
                         db: Session = Depends(get_db)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return _call(moderation.review_queue, db, state=state, after_id=after_id, limit=limit)


@router.get("/{publication_id}/comments", response_model=CommunityThesisCommentsOut)
def comments(publication_id: int, limit: int = Query(100, ge=1, le=200),
             offset: int = Query(0, ge=0, le=1_000_000_000),
             db: Session = Depends(get_db)) -> dict:
    return _call(service.list_comments, db, publication_id,
                 limit=limit, offset=offset)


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


@router.post("/{publication_id}/comments/{comment_id}/report", response_model=CommunityCommentReportedOut)
def report_comment(publication_id: int, comment_id: int, payload: CommunityCommentReportIn,
                   db: Session = Depends(get_db)) -> dict:
    return _call(moderation.report_comment, db, publication_id, comment_id, payload.reason)



@router.post("/moderation/comments/{comment_id}", response_model=CommunityCommentModeratedOut)
def moderate_comment(comment_id: int, payload: CommunityCommentModerationIn,
                     db: Session = Depends(get_db)) -> dict:
    return _call(moderation.moderate_comment, db, comment_id, payload.action)

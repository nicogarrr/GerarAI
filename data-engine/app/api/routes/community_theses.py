"""Comunidad de tesis: subir la propia, visibilidad, adopción y correcciones.

El pago está preparado sin cobrar: ``POST /{id}/checkout`` responde
``prepared_no_charge`` y no concede acceso hasta que existan Stripe y
revisión legal.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.services import community_thesis_service as service
from app.services.document_ingestion_service import MAX_DOCUMENT_BYTES

router = APIRouter()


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


@router.get("")
def feed(limit: int = 50, q: str | None = None,
         db: Session = Depends(get_db)) -> dict:
    return _call(service.feed, db, limit=limit, query=q)


@router.post("/upload")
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


@router.get("/notifications")
def notifications(limit: int = 50, db: Session = Depends(get_db)) -> dict:
    return _call(service.notifications, db, limit=limit)


@router.get("/{publication_id}")
def detail(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.detail, db, publication_id)


class VisibilityUpdate(BaseModel):
    visibility: str = Field(max_length=16)
    price_cents: int | None = None
    summary: str | None = Field(default=None, max_length=2000)


@router.patch("/{publication_id}/visibility")
def visibility(publication_id: int, payload: VisibilityUpdate,
               db: Session = Depends(get_db)) -> dict:
    return _call(service.update_visibility, db, publication_id,
                 visibility=payload.visibility, price_cents=payload.price_cents,
                 summary=payload.summary)


@router.post("/{publication_id}/version")
async def new_version(publication_id: int, file: UploadFile = File(...),
                      language: str = Form(default="es", max_length=20),
                      db: Session = Depends(get_db)) -> dict:
    content = await _read_limited(file)
    return await run_in_threadpool(
        _call, service.publish_new_version, db, publication_id,
        content=content, filename=file.filename or "tesis.bin",
        content_type=file.content_type, language=language,
    )


@router.post("/{publication_id}/adopt")
def adopt(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.adopt, db, publication_id)


@router.post("/{publication_id}/sync")
def sync(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.sync_adoption, db, publication_id)


@router.delete("/{publication_id}/adopt")
def unadopt(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.unadopt, db, publication_id)


@router.post("/{publication_id}/checkout")
def checkout(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.checkout_prepared, db, publication_id)


@router.post("/{publication_id}/corrections/check")
def corrections_check(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.check_corrections, db, publication_id)


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


@router.get("/{publication_id}/comments")
def comments(publication_id: int, limit: int = 100,
             db: Session = Depends(get_db)) -> dict:
    return _call(service.list_comments, db, publication_id, limit=limit)


@router.post("/{publication_id}/comments")
def create_comment(publication_id: int, payload: CommentCreate,
                   db: Session = Depends(get_db)) -> dict:
    return _call(service.create_comment, db, publication_id, payload.body)


@router.delete("/{publication_id}/comments/{comment_id}")
def delete_comment(publication_id: int, comment_id: int,
                   db: Session = Depends(get_db)) -> dict:
    return _call(service.delete_comment, db, publication_id, comment_id)


@router.post("/{publication_id}/like")
def like(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.toggle_like, db, publication_id)


@router.post("/{publication_id}/fork")
def fork(publication_id: int, db: Session = Depends(get_db)) -> dict:
    return _call(service.fork, db, publication_id)

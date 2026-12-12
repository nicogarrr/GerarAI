from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import Company
from app.services.portfolio_image_import import (
    ConfirmedCashRow,
    ConfirmedImageRow,
    confirm_review,
    review_rows,
)
from app.services.portfolio_image_ocr import extract_image
from app.services.portfolio_image_vision import VisionUnavailable, preview_screenshot

router = APIRouter()


class ImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Base64 bounded before decode; keeps existing authenticated JSON transport.
    # Sin keep_image: la imagen es transitoria y no se conserva (diseno §8).
    image_base64: str = Field(min_length=1, max_length=2_796_204)
    # Solo vision-preview: el usuario acepta intentarlo con un modelo cuya
    # vision no consta verificada (capability=unknown).
    allow_unknown_vision: bool = False


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # image_hash de la captura OCR o extraction_hash de la captura con LLM:
    # en ambos casos es la identidad idempotente de la importacion.
    image_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    rows: list[ConfirmedImageRow] = Field(min_length=1, max_length=60)
    cash: list[ConfirmedCashRow] = Field(default_factory=list, max_length=20)
    # Detalle de procedencia del lote (via, proveedor/modelo, hashes, cotejos);
    # Position.source sigue siendo screenshot_confirmed.
    provenance_detail: dict = Field(default_factory=dict)
    captured_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    broker_id: str = Field(default="unknown", max_length=40)
    # Extraccion confirmada: el servidor recalcula los cotejos bloqueantes.
    extraction: dict | None = None


class ConfirmInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    review_id: int = Field(gt=0)
    confirmed: bool


@router.post("/image/preview")
def preview(payload: ImageInput, db: Session = Depends(get_db)) -> dict:
    import base64
    import binascii

    if not db.info.get("tenant_id"):
        raise HTTPException(403, "Falta la sesión de cartera")
    try:
        data = base64.b64decode(payload.image_base64, validate=True)
        return extract_image(data)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/image/vision-preview")
async def vision_preview(payload: ImageInput, db: Session = Depends(get_db)) -> dict:
    """Extraccion con el LLM BYOK del tenant; sin clave, OCR local declarado.

    Limites (los mismos que la UI debe anunciar): PNG/JPEG/WebP sin animacion,
    maximo 2 MB y 12 megapixeles, minimo 100 px de lado. La imagen se sanea
    (EXIF fuera) en memoria y no se conserva tras extraer.
    """
    import base64
    import binascii
    from decimal import Decimal

    if not db.info.get("tenant_id"):
        raise HTTPException(403, "Falta la sesión de cartera")
    try:
        data = base64.b64decode(payload.image_base64, validate=True)
    except binascii.Error as exc:
        raise HTTPException(422, "La imagen no es base64 válido") from exc

    async def market_lookup(extraction):
        from app.services.extended_quote_service import extended_quote_service

        prices: dict[str, Decimal] = {}
        for pos in extraction.positions:
            if not pos.ticker:
                continue
            quote = await extended_quote_service.get(pos.ticker)
            if quote.price:
                prices[pos.ticker] = Decimal(str(quote.price))
        return prices

    try:
        return await preview_screenshot(data, allow_unknown_vision=payload.allow_unknown_vision, market_lookup=market_lookup)
    except VisionUnavailable as exc:
        raise HTTPException(422, {"code": exc.code, "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/image/instruments")
def instruments(q: str = Query(min_length=1, max_length=80), db: Session = Depends(get_db)) -> list[dict]:
    escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = db.scalars(select(Company).where(or_(Company.ticker.ilike(f"%{escaped}%", escape="\\"), Company.name.ilike(f"%{escaped}%", escape="\\")), Company.exchange != "UNKNOWN").order_by(Company.ticker).limit(12)).all()
    return [{"ticker": c.ticker, "name": c.name, "exchange": c.exchange, "currency": c.currency} for c in rows]


@router.post("/image/review")
async def review(payload: ReviewInput, db: Session = Depends(get_db)) -> dict:
    try:
        return await review_rows(
            db, payload.image_hash, payload.rows,
            cash=payload.cash, provenance_detail=payload.provenance_detail,
            captured_date=payload.captured_date, broker_id=payload.broker_id,
            extraction=payload.extraction,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/image/confirm")
def confirm(payload: ConfirmInput, db: Session = Depends(get_db)) -> dict:
    try:
        return confirm_review(db, payload.review_id, payload.confirmed)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc

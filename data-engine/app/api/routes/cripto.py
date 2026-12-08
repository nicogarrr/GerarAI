"""Sección cripto: sentimiento (Fear & Greed) y, cuando haya fuente con
licencia, mercado. Cada cifra lleva fuente y fecha; sin fuente, no hay cifra."""

from fastapi import APIRouter

from app.services import cripto_sentiment_service

router = APIRouter()


@router.get("/sentimiento")
async def cripto_sentimiento() -> dict:
    """Fear & Greed Index (alternative.me) con fuente y día; N/D con aviso."""
    return await cripto_sentiment_service.get_fng_indicator()

"""Sección cripto: sentimiento (Fear & Greed) y, cuando haya fuente con
licencia, mercado. Cada cifra lleva fuente y fecha; sin fuente, no hay cifra."""

from fastapi import APIRouter

from app.services import cripto_market_service, cripto_sentiment_service

router = APIRouter()


@router.get("/sentimiento")
async def cripto_sentimiento() -> dict:
    """Fear & Greed Index (alternative.me) con fuente y día; N/D con aviso."""
    return await cripto_sentiment_service.get_fng_indicator()


@router.get("/mercado")
async def cripto_mercado() -> dict:
    """Ranking por volumen 24 h (Kraken) con precio de contraste (Coinbase); N/D con aviso."""
    return await cripto_market_service.get_market()

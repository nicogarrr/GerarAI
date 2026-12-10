"""Sección cripto: sentimiento (Fear & Greed) y, cuando haya fuente con
licencia, mercado. Cada cifra lleva fuente y fecha; sin fuente, no hay cifra."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services import cripto_market_service, cripto_sentiment_service

router = APIRouter()


@router.get("/sentimiento")
async def cripto_sentimiento() -> dict:
    """Fear & Greed Index (alternative.me) con fuente y día; N/D con aviso."""
    return await cripto_sentiment_service.get_fng_indicator()


@router.get("/mercado")
async def cripto_mercado(db: Session = Depends(get_db)) -> dict:
    """Ranking por volumen 24 h (Kraken) con precio de contraste (Coinbase); N/D con aviso.

    Solo para el tenant personal de Nico mientras los términos de las fuentes
    limiten la visualización al uso propio: al resto le llega status
    "restricted" sin cifras.
    """
    tenant = db.info.get("tenant_id")
    if not cripto_market_service.market_allowed(tenant if type(tenant) is int else 0):
        return cripto_market_service.restricted()
    return await cripto_market_service.get_market()

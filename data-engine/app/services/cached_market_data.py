"""Cached market data service with 5-minute TTL.

Wraps common market data queries with Redis caching for improved performance.
Expected cache hit rate >70% for repeated requests.
"""

from __future__ import annotations

import logging
import math
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.cache import (
    MARKET_DATA_PREFIX,
    MARKET_DATA_TTL,
    cached,
    invalidate_market_data_cache,
)
from app.models import Company, MarketPrice

logger = logging.getLogger(__name__)


def _quote_data(row: MarketPrice) -> dict[str, Any] | None:
    # Validate *after* selecting the session: an unusable last close does
    # not make an older quote current. GBp and GBP are different units.
    close = float(row.close)
    if not math.isfinite(close) or close <= 0:
        return None
    return {
        "price": close,
        "as_of": row.date.isoformat(),
        "currency": (row.quote_currency or "").strip() or None,
        "source": row.source,
    }


class CachedMarketDataService:
    """Service for cached market data queries."""
    
    @cached(prefix=f"{MARKET_DATA_PREFIX}:verified-close-v2:price", ttl=MARKET_DATA_TTL, category="market_data")
    def get_latest_price(self, db: Session, company_id: int) -> dict[str, Any] | None:
        """Obtiene el precio mas reciente de una compania con cache de 5 minutos."""
        price = db.scalar(
            select(MarketPrice)
            .where(MarketPrice.company_id == company_id, MarketPrice.date <= date.today())
            .order_by(MarketPrice.date.desc())
            .limit(1)
        )
        if price is None:
            return None
        quote = _quote_data(price)
        return {"company_id": price.company_id, **quote} if quote is not None else None

    @cached(prefix=f"{MARKET_DATA_PREFIX}:verified-close-v2:prices_batch", ttl=MARKET_DATA_TTL, category="market_data")
    def get_prices_batch(
        self, db: Session, company_ids: tuple[int, ...], *, as_of: date | None = None
    ) -> dict[int, dict[str, Any]]:
        """Último cierre hasta el corte inclusive. El corte forma parte de la clave."""
        if not company_ids:
            return {}
        
        # Subconsulta para obtener el precio mas reciente por compania
        from sqlalchemy import func
        
        today = date.today()
        cutoff = min(as_of, today) if as_of is not None else today
        subq = (
            select(
                MarketPrice.company_id,
                func.max(MarketPrice.date).label("max_date")
            )
            .where(MarketPrice.company_id.in_(company_ids), MarketPrice.date <= cutoff)
            .group_by(MarketPrice.company_id)
            .subquery()
        )
        
        prices = db.scalars(
            select(MarketPrice)
            .join(
                subq,
                (MarketPrice.company_id == subq.c.company_id)
                & (MarketPrice.date == subq.c.max_date)
            )
        ).all()
        
        result = {}
        for price in prices:
            quote = _quote_data(price)
            if quote is not None:
                result[price.company_id] = {"company_id": price.company_id, **quote}
        return result

    @cached(prefix=f"{MARKET_DATA_PREFIX}:verified-close-v2:quote", ttl=MARKET_DATA_TTL, category="market_data")
    def get_quote(self, db: Session, symbol: str) -> dict[str, Any] | None:
        """Obtiene quote de un simbolo con cache."""
        company = db.scalar(select(Company).where(Company.ticker == symbol))
        if company is None:
            return None
        
        price_data = self.get_latest_price(db, company.id)
        if price_data is None:
            return None
        
        return {
            "symbol": symbol,
            "company_id": company.id,
            "name": company.name,
            **price_data,
        }
    
    @cached(prefix=f"{MARKET_DATA_PREFIX}:verified-close-v2:history", ttl=MARKET_DATA_TTL, category="market_data")
    def get_price_history(
        self, db: Session, company_id: int, days: int = 30
    ) -> list[dict[str, Any]]:
        """Obtiene historia de precios con cache."""
        today = date.today()
        cutoff = today - timedelta(days=days)
        
        prices = db.scalars(
            select(MarketPrice)
            .where(
                MarketPrice.company_id == company_id,
                MarketPrice.date.between(cutoff, today)
            )
            .order_by(MarketPrice.date.desc())
        ).all()
        
        return [quote for price in prices if (quote := _quote_data(price)) is not None]

    def invalidate_cache(self) -> None:
        """Invalida toda la cache de market data."""
        invalidate_market_data_cache()

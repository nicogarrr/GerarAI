"""Recent completed U.S. Treasury auctions; results, not the announcement calendar."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.services.connectors.treasurydirect_auctions import (
    WINDOW_DAYS,
    Auction,
    TreasuryAuctionError,
    TreasuryAuctionsClient,
)

SOURCE = "U.S. Department of the Treasury, TreasuryDirect"
SOURCE_URL = "https://treasurydirect.gov/auctions/results"
CACHE_TTL_SECONDS = 900  # Declarada, no es el retraso de publicación.
ET = ZoneInfo("America/New_York")
_cache: tuple[date, float, list[Auction]] | None = None


def clear_cache() -> None:
    global _cache
    _cache = None


async def get_treasury_auctions(
    client: TreasuryAuctionsClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict:
    global _cache
    today = today or datetime.now(ET).date()
    base = {"fuente": SOURCE, "fuente_url": SOURCE_URL, "ventana_dias": WINDOW_DAYS, "zona_fecha": ET.key}
    if _cache and _cache[0] == today and 0 <= monotonic() - _cache[1] < CACHE_TTL_SECONDS:
        rows = _cache[2]
    else:
        try:
            rows = await (client or TreasuryAuctionsClient()).latest(today)
        except TreasuryAuctionError:
            return {**base, "status": "unavailable", "aviso": "TreasuryDirect no devuelve resultados verificables.", "auctions": []}
        _cache = (today, monotonic(), rows)
    return {
        **base,
        "status": "ok" if rows else "sin_datos",
        "aviso": None if rows else "TreasuryDirect no devuelve subastas finalizadas en la ventana solicitada.",
        "auctions": [
            {
                "cusip": row.cusip,
                "tipo": row.security_type,
                "plazo": row.term,
                "fecha_subasta": row.auction_date.isoformat(),
                "tipo_tasa": row.rate_kind,
                "tasa_porcentaje": str(row.rate) if row.rate is not None else None,
                "bid_to_cover": str(row.bid_to_cover) if row.bid_to_cover is not None else None,
                "importe_ofertado_usd": str(row.offering_amount) if row.offering_amount is not None else None,
            }
            for row in rows
        ],
    }

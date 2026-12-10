"""SOFR minus IORB for the same observation date, not two independently latest values."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.fed_iorb import SOURCE_URL as IORB_URL
from app.services.connectors.fed_iorb import IorbClient, IorbError
from app.services.connectors.nyfed_sofr import NyfedClient, NyfedError
from app.services.sofr_macro_service import AVISO_DTCC_EN, AVISO_NYFED_EN
from app.services.sofr_macro_service import FUENTE_URL as SOFR_URL

ET = ZoneInfo("America/New_York")
CACHE_TTL_SECONDS = 1200  # Política local, no retraso de publicación.
MAX_AGE_DAYS = 7
NOTE = "Diferencial calculado por GerarAI; no es un tipo oficial del NY Fed ni del Board."
_cache: tuple[date, float, date, Decimal, Decimal] | None = None


def clear_cache() -> None:
    global _cache
    _cache = None


async def get_sofr_iorb(
    nyfed: NyfedClient | None = None,
    board: IorbClient | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict:
    global _cache
    today = today or datetime.now(ET).date()
    base = {
        "fuente_sofr": "Federal Reserve Bank of New York",
        "fuente_sofr_url": SOFR_URL,
        "fuente_iorb": "Board of Governors of the Federal Reserve System, PRATES",
        "fuente_iorb_url": IORB_URL,
        "nota": NOTE,
        "atribucion": AVISO_NYFED_EN,
        "aviso_dtcc": AVISO_DTCC_EN,
    }
    unavailable = {**base, "status": "unavailable", "periodo": None, "sofr_pct": None, "iorb_pct": None,
                   "diferencial_pb": None, "aviso": "No hay una pareja SOFR e IORB verificable para la misma fecha."}
    if _cache and _cache[0] == today and 0 <= monotonic() - _cache[1] < CACHE_TTL_SECONDS:
        _, _, observed, sofr, iorb = _cache
    else:
        try:
            observed, raw_sofr = await (nyfed or NyfedClient()).latest_sofr(today)
            if observed is None or observed > today or raw_sofr is None:
                return unavailable
            sofr = Decimal(str(raw_sofr))
            if not sofr.is_finite():
                return unavailable
            iorb = await (board or IorbClient()).for_date(observed)
            if iorb is None:
                return unavailable
        except (IorbError, NyfedError, UpstreamRateLimited):
            return unavailable
        _cache = (today, monotonic(), observed, sofr, iorb)
    stale = (today - observed).days > MAX_AGE_DAYS
    return {
        **base,
        "status": "desfasado" if stale else "ok",
        "periodo": observed.isoformat(),
        "sofr_pct": str(sofr),
        "iorb_pct": str(iorb),
        "diferencial_pb": str((sofr - iorb) * 100),
        "aviso": f"La última pareja verificable corresponde al {observed.isoformat()}." if stale else None,
    }

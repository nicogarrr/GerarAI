"""Completed auction results from TreasuryDirect, no API key required."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry
from app.services.public_fetch import fetch_public_url_async

REGISTRY_KEY = "treasury_auctions"

URL = "https://www.treasurydirect.gov/TA_WS/securities/auctioned"
WINDOW_DAYS = 7


class TreasuryAuctionError(Exception):
    """Treasury auction results unavailable or unrecognized."""


@dataclass(frozen=True)
class Auction:
    cusip: str
    security_type: str
    term: str
    auction_date: date
    rate: Decimal | None
    rate_kind: str
    bid_to_cover: Decimal | None
    offering_amount: Decimal | None


def _number(raw: Any) -> Decimal | None:
    if raw in (None, "", "null") or not isinstance(raw, (str, int)) or isinstance(raw, bool):
        return None
    try:
        result = Decimal(raw)
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def parse_auctions(payload: Any, today: date) -> list[Auction]:
    if not isinstance(payload, list):
        raise TreasuryAuctionError("formato inválido")
    results: dict[tuple[date, str], Auction] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        try:
            auction_date = datetime.fromisoformat(row["competitiveAuctionCloseDate"]).date()
        except (ValueError, TypeError, KeyError):
            continue
        if not today - timedelta(days=WINDOW_DAYS) <= auction_date <= today:
            continue
        cusip = row.get("cusip")
        note = row.get("treasuryAuctionResultsPressReleaseFileName")
        kind = row.get("securityType")
        term = row.get("securityTerm")
        if (
            not isinstance(cusip, str) or not re.fullmatch(r"[0-9A-Z]{9}", cusip)
            or not isinstance(note, str) or not re.fullmatch(r"R_[0-9]{8}(?:_[0-9]+)?\.pdf", note)
            or kind not in ("Bill", "Note", "Bond", "TIPS", "FRN")
            or not isinstance(term, str) or not term.strip()
        ):
            continue
        if note[2:10] != auction_date.strftime("%Y%m%d"):
            raise TreasuryAuctionError("el documento de resultados no coincide con la fecha de subasta")
        if kind == "Bill":
            field, unit = "investmentRate", "investment_rate"
        elif kind == "FRN" or row.get("floatingRate") == "Yes":
            field, unit = "highDiscountMargin", "high_discount_margin"
        elif kind == "TIPS" or row.get("inflationProtected") == "Yes":
            field, unit = "highYield", "high_real_yield"
        else:
            field, unit = "highYield", "high_yield"
        bid_to_cover = _number(row.get("bidToCoverRatio"))
        offering = _number(row.get("offeringAmount"))
        item = Auction(
            cusip, kind, term, auction_date, _number(row.get(field)), unit,
            bid_to_cover if bid_to_cover is not None and bid_to_cover > 0 else None,
            offering if offering is not None and offering > 0 else None,
        )
        key = (auction_date, cusip)
        if key in results and results[key] != item:
            raise TreasuryAuctionError("resultados incompatibles para fecha y CUSIP")
        results[key] = item
    if not results and payload:
        raise TreasuryAuctionError("sin resultados completos en la ventana declarada")
    return sorted(results.values(), key=lambda item: (item.auction_date, item.cusip), reverse=True)


class TreasuryAuctionsClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def latest(self, today: date) -> list[Auction]:
        params = {"format": "json", "days": WINDOW_DAYS}
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(URL, params=params))
                response.raise_for_status()
                payload = response.json()
            else:
                endpoint = f"{URL}?{urlencode(params)}"
                data, content_type, final_url = await fetch_public_url_async(
                    endpoint, timeout=15, max_bytes=1_000_000, headers={"Accept": "application/json"},
                )
                if final_url != endpoint or not (content_type or "").startswith("application/json"):
                    raise ValueError("fuente final o tipo de contenido de TreasuryDirect inesperado")
                payload = json.loads(data)
        except (httpx.HTTPError, ValueError, UpstreamRateLimited) as exc:
            get_data_source_registry().record_failure(
                REGISTRY_KEY, f"TreasuryDirect: {type(exc).__name__}"
            )
            raise TreasuryAuctionError("respuesta de TreasuryDirect no disponible") from exc
        get_data_source_registry().record_success(REGISTRY_KEY)
        return parse_auctions(payload, today)

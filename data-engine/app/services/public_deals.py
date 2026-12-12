"""Public Deals: deals de fusión en efectivo (US) desde EDGAR, tras flag.

Idea (Nicolás, 2026-12-12): los deals merger-arbitrage cash de EE. UU. en un
solo sitio, gratis, explicados para principiantes: cuánto se gana si cierra,
qué debe pasar para que cierre y qué puede salir mal.

Flag ``PUBLIC_DEALS_ENABLED`` apagado por defecto: sin él la API responde 404
y la ingesta no toca la red. Encenderlo es decisión del dueño.

Ingesta: descubrimiento por EDGAR full-text search (EFTS, el mismo endpoint
que ya usa ``connectors/sec.py``) de filings 8-K / SC TO-T que mencionan
«per share in cash», descarga del documento con el transporte compartido
``connectors/edgar_common.get_text`` (User-Agent de contacto, throttle SEC
compartido ``sec_throttle`` — techo 10 req/s de la SEC — y backoff ante
403/429/5xx) y parseo determinista del texto. Sin LLM: si el precio cash no
aparece literal en el filing, el deal queda ``incompleto`` y no se publica
en la lista (fail-closed).

Cálculo puro en ``deal_math``: spread bruto y anualizado (la fecha de cierre
es una estimación declarada, nunca un hecho), ganancia si cierra, pérdida si
se rompe contra el cierre pre-anuncio declarado con fuente, y probabilidad
implícita solo cuando el precio actual cae entre el pre-anuncio y el precio
cash (fuera de ese rango la fórmula no significa nada y no se muestra).
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Company, MarketPrice
from app.models.public_deal import PublicDeal

FLAG_ENV = "PUBLIC_DEALS_ENABLED"
_TRUE = {"1", "true", "yes", "on"}

EFTS_URL = "https://efts.sec.gov/LATEST/search-index"
ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data"
DEAL_FORMS = ("8-K", "SC TO-T")

DISCLAIMER = (
    "Investigación, no asesoramiento financiero. Un deal anunciado puede no "
    "cerrar: el precio puede caer por debajo de lo que pagues."
)


def public_deals_enabled(env: dict[str, str] | None = None) -> bool:
    """Flag apagado por defecto; solo valores explícitos lo encienden."""
    source = os.environ if env is None else env
    return str(source.get(FLAG_ENV, "")).strip().lower() in _TRUE


class PublicDealsDisabled(RuntimeError):
    """Flag apagado: ni API ni ingesta tocan nada."""


# ---------------------------------------------------------------------------
# Cálculo puro
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DealMath:
    """Cifras del deal para un principiante; None = no se puede saber."""

    spread_gross_pct: float | None
    spread_annualized_pct: float | None
    days_to_estimated_close: int | None
    gain_per_share: float | None
    gain_per_1000: float | None
    loss_if_broken_pct: float | None
    loss_per_1000: float | None
    implied_probability_pct: float | None


def deal_math(
    *,
    cash_price: float | None,
    current_price: float | None,
    pre_announcement_price: float | None,
    estimated_close_on: date | None,
    today: date,
) -> DealMath:
    """Spread y escenarios. Sin precio actual no hay spread: no se inventa.

    La anualización usa la fecha estimada de cierre declarada; si no hay
    estimación con fecha, no se anualiza (la outside date es un límite
    contractual, no una estimación, y no se usa como si lo fuera).
    """
    empty = DealMath(None, None, None, None, None, None, None, None)
    if not cash_price or cash_price <= 0 or not current_price or current_price <= 0:
        return empty
    spread = (cash_price / current_price - 1.0) * 100.0
    days: int | None = None
    annualized: float | None = None
    if estimated_close_on is not None:
        days = (estimated_close_on - today).days
        if days > 0 and cash_price > current_price:
            annualized = ((cash_price / current_price) ** (365.0 / days) - 1.0) * 100.0
        elif days <= 0:
            days = None
    gain_share = cash_price - current_price
    gain_1000 = 1000.0 * spread / 100.0
    loss_pct: float | None = None
    loss_1000: float | None = None
    implied: float | None = None
    if pre_announcement_price and pre_announcement_price > 0:
        # Escenario declarado: si se rompe, el precio tendería a volver hacia
        # el cierre previo al anuncio. Es una referencia, no una predicción.
        loss_pct = (pre_announcement_price / current_price - 1.0) * 100.0
        loss_1000 = 1000.0 * loss_pct / 100.0
        if pre_announcement_price < cash_price:
            p = (current_price - pre_announcement_price) / (
                cash_price - pre_announcement_price
            )
            if 0.0 <= p <= 1.0:
                implied = p * 100.0
    return DealMath(
        spread_gross_pct=round(spread, 4),
        spread_annualized_pct=round(annualized, 4) if annualized is not None else None,
        days_to_estimated_close=days,
        gain_per_share=round(gain_share, 4),
        gain_per_1000=round(gain_1000, 2),
        loss_if_broken_pct=round(loss_pct, 4) if loss_pct is not None else None,
        loss_per_1000=round(loss_1000, 2) if loss_1000 is not None else None,
        implied_probability_pct=round(implied, 2) if implied is not None else None,
    )


# ---------------------------------------------------------------------------
# Parseo determinista del filing
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

# Precio cash literal. Se exige «cash» junto al precio para no capturar el
# valor nominal («par value $0.0001 per share») ni precios en acciones.
_CASH_PRICE_RES = (
    re.compile(
        r"\$\s?([\d,]+\.\d{2,4})\s+per\s+(?:share|Share)\s+in\s+cash", re.IGNORECASE
    ),
    re.compile(
        r"for\s+\$\s?([\d,]+\.\d{2,4})\s+per\s+(?:share|Share),?\s+"
        r"(?:net\s+to\s+the\s+seller\s+)?in\s+cash",
        re.IGNORECASE,
    ),
    re.compile(
        r"receive\s+\$\s?([\d,]+\.\d{2,4})\s+per\s+(?:share|Share)\s+in\s+cash",
        re.IGNORECASE,
    ),
)
# Contraprestación en acciones: no es un deal cash puro.
_STOCK_CONSIDERATION_RE = re.compile(
    r"per\s+share\s+in\s+(?:stock|shares)|exchange\s+ratio\s+of\s+[\d.]+\s+shares",
    re.IGNORECASE,
)
_OUTSIDE_DATE_RE = re.compile(
    r"(?:outside\s+date|not\s+(?:been\s+)?consummated\s+(?:on\s+or\s+)?by|"
    r"terminat\w+\s+[^.]{0,80}?if\s+[^.]{0,80}?by)\s+"
    r"(?:the\s+)?([A-Z][a-z]+\s+\d{1,2},\s+\d{4})",
    re.IGNORECASE,
)
_EXPECTED_CLOSE_RE = re.compile(
    r"expected\s+to\s+close\s+([^.;]{3,80})", re.IGNORECASE
)
_CLOSED_RE = re.compile(
    r"completed\s+(?:its\s+)?acquisition|consummation\s+of\s+the\s+merger\s+occurred",
    re.IGNORECASE,
)
_BROKEN_RE = re.compile(
    r"terminated\s+the\s+merger\s+agreement|merger\s+agreement\s+has\s+been\s+terminated",
    re.IGNORECASE,
)

_CONDITION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "accionistas",
        re.compile(
            r"(?:approval\s+by\s+[^.]{0,60}?shareholders|shareholder\s+approval|"
            r"adoption\s+of\s+the\s+merger\s+agreement\s+by)",
            re.IGNORECASE,
        ),
    ),
    (
        "regulatorio",
        re.compile(
            r"(?:regulatory\s+approvals?|antitrust|HSR\s+Act|Hart-Scott-Rodino|"
            r"expiration\s+or\s+termination\s+of\s+the\s+waiting\s+period)",
            re.IGNORECASE,
        ),
    ),
    (
        "minimo_oferta",
        re.compile(
            r"(?:minimum\s+(?:tender\s+)?condition|majority\s+of\s+the\s+"
            r"outstanding\s+shares\s+(?:are\s+)?validly\s+tendered)",
            re.IGNORECASE,
        ),
    ),
)
_NO_FINANCING_RE = re.compile(
    r"not\s+subject\s+to\s+a\s+financing\s+condition", re.IGNORECASE
)
_FINANCING_RE = re.compile(r"financing\s+condition", re.IGNORECASE)


def filing_text(raw: str) -> str:
    """HTML del filing a texto plano con espacios normalizados."""
    return html.unescape(_WS_RE.sub(" ", _TAG_RE.sub(" ", raw))).strip()


def _sentence_around(text: str, start: int, end: int, limit: int = 320) -> str:
    left = text.rfind(". ", 0, start)
    right = text.find(". ", end)
    quote_text = text[left + 2 if left >= 0 else 0 : right + 1 if right >= 0 else len(text)]
    return quote_text.strip()[:limit]


@dataclass
class ParsedDeal:
    cash_price: Decimal | None = None
    cash_quote: str | None = None
    stock_consideration: bool = False
    outside_date: date | None = None
    expected_close_text: str | None = None
    status: str = "anunciado"
    conditions: list[dict[str, Any]] = field(default_factory=list)


def parse_deal_text(text: str) -> ParsedDeal:
    """Extrae lo verificable del texto; lo que no consta queda a None."""
    parsed = ParsedDeal()
    for pattern in _CASH_PRICE_RES:
        match = pattern.search(text)
        if match:
            value = Decimal(match.group(1).replace(",", ""))
            if value > 0:
                parsed.cash_price = value
                parsed.cash_quote = _sentence_around(text, match.start(), match.end())
            break
    parsed.stock_consideration = bool(_STOCK_CONSIDERATION_RE.search(text))
    if parsed.stock_consideration:
        # Mezcla cash+acciones: el spread cash no describe el deal.
        parsed.cash_price = None
        parsed.cash_quote = None
    match = _OUTSIDE_DATE_RE.search(text)
    if match:
        try:
            parsed.outside_date = datetime.strptime(match.group(1), "%B %d, %Y").date()
        except ValueError:
            parsed.outside_date = None
    match = _EXPECTED_CLOSE_RE.search(text)
    if match:
        parsed.expected_close_text = match.group(0).strip()[:300]
    if _BROKEN_RE.search(text):
        parsed.status = "roto"
    elif _CLOSED_RE.search(text):
        parsed.status = "cerrado"
    for kind, pattern in _CONDITION_PATTERNS:
        found = pattern.search(text)
        if found:
            parsed.conditions.append(
                {
                    "kind": kind,
                    "status": "pendiente",
                    "quote": _sentence_around(text, found.start(), found.end()),
                }
            )
    if _NO_FINANCING_RE.search(text):
        parsed.conditions.append(
            {"kind": "financiacion", "status": "no_aplica", "quote": None}
        )
    elif _FINANCING_RE.search(text):
        parsed.conditions.append(
            {"kind": "financiacion", "status": "pendiente", "quote": None}
        )
    return parsed


_DISPLAY_NAME_RE = re.compile(
    r"^(?P<name>.+?)(?:\s+\((?P<tickers>[A-Z0-9.\-, ]+)\))?\s+\(CIK\s+(?P<cik>\d+)\)$"
)


def parse_display_name(display: str) -> dict[str, str | None]:
    """«AYTU BIOPHARMA, INC  (AYTU)  (CIK 0001385818)» -> nombre/ticker/CIK."""
    match = _DISPLAY_NAME_RE.match(display.strip())
    if not match:
        return {"name": display.strip() or None, "ticker": None, "cik": None}
    tickers = (match.group("tickers") or "").split(",")[0].strip()
    return {
        "name": match.group("name").strip(),
        "ticker": tickers or None,
        "cik": match.group("cik"),
    }


def completeness_of(
    *, cash_price: Decimal | None, target_ticker: str | None, quote_text: str | None
) -> tuple[str, list[str]]:
    missing = []
    if cash_price is None:
        missing.append("cash_price")
    if not target_ticker:
        missing.append("target_ticker")
    if not quote_text:
        missing.append("source_quote")
    return ("completo" if not missing else "incompleto", missing)


# ---------------------------------------------------------------------------
# Ingesta EDGAR (EFTS + documento), transporte compartido
# ---------------------------------------------------------------------------


def efts_search_url(*, start: date, end: date, size: int = 50) -> str:
    query = quote('"per share in cash"')
    forms = quote(",".join(DEAL_FORMS))
    return (
        f"{EFTS_URL}?q={query}&forms={forms}&dateRange=custom"
        f"&startdt={start.isoformat()}&enddt={end.isoformat()}&size={size}"
    )


def document_url(cik: str, accession: str, document: str) -> str:
    return f"{ARCHIVES_URL}/{int(cik)}/{accession.replace('-', '')}/{document}"


def _default_fetch(url: str) -> str:
    from app.services.connectors import edgar_common
    from app.services.connectors.base import sec_throttle

    return edgar_common.get_text(
        url,
        None,
        headers=edgar_common.default_headers(),
        throttle=sec_throttle,
        sleep=time.sleep,
    )


def ingest_public_deals(
    db: Session,
    *,
    start: date,
    end: date,
    limit: int = 50,
    fetch: Callable[[str], str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Descubre y guarda deals cash. Flag apagado = no toca la red.

    ``fetch`` inyectable para tests sin red; en producción es el transporte
    EDGAR compartido con su throttle SEC.
    """
    if not public_deals_enabled():
        raise PublicDealsDisabled(f"{FLAG_ENV} apagado: ingesta no ejecutada")
    fetch = fetch or _default_fetch
    now = now or datetime.now(UTC)
    import json

    payload = json.loads(fetch(efts_search_url(start=start, end=end, size=limit)))
    hits = ((payload.get("hits") or {}).get("hits")) or []
    seen_accessions: set[str] = set()
    stats = {"hits": len(hits), "saved": 0, "complete": 0, "skipped": 0}
    for hit in hits[:limit]:
        source = hit.get("_source") or {}
        accession = str(source.get("adsh") or "")
        doc_id = str(hit.get("_id") or "")
        document = doc_id.split(":", 1)[1] if ":" in doc_id else ""
        names = [parse_display_name(n) for n in source.get("display_names") or []]
        ciks = [str(c) for c in source.get("ciks") or []]
        if not accession or not document or not ciks or accession in seen_accessions:
            stats["skipped"] += 1
            continue
        seen_accessions.add(accession)
        target = next((n for n in names if n["ticker"]), names[0] if names else {})
        buyer = next((n for n in names if n is not target), {})
        url = document_url(str(target.get("cik") or ciks[0]), accession, document)
        parsed = parse_deal_text(filing_text(fetch(url)))
        completeness, missing = completeness_of(
            cash_price=parsed.cash_price,
            target_ticker=target.get("ticker"),
            quote_text=parsed.cash_quote,
        )
        filed_on = str(source.get("file_date") or "") or None
        dedupe = hashlib.sha256(
            f"{accession}|{target.get('ticker') or ''}".encode()
        ).hexdigest()
        row = db.scalar(select(PublicDeal).where(PublicDeal.dedupe_key == dedupe))
        if row is None:
            row = PublicDeal(dedupe_key=dedupe)
            db.add(row)
        row.target_name = target.get("name")
        row.target_ticker = target.get("ticker")
        row.target_cik = target.get("cik") or ciks[0]
        row.buyer_name = buyer.get("name")
        row.buyer_ticker = buyer.get("ticker")
        row.cash_price = parsed.cash_price
        row.announced_on = date.fromisoformat(filed_on) if filed_on else None
        row.outside_date = parsed.outside_date
        row.expected_close_text = parsed.expected_close_text
        row.status = parsed.status
        row.completeness = completeness
        row.missing = missing
        row.conditions = parsed.conditions
        row.sources = [
            {
                "form": source.get("form") or source.get("file_type"),
                "accession": accession,
                "url": url,
                "filed_on": filed_on,
                "quote": parsed.cash_quote,
            }
        ]
        row.last_seen_at = now
        row.raw = {"efts_source": source, "stock_consideration": parsed.stock_consideration}
        stats["saved"] += 1
        stats["complete"] += int(completeness == "completo")
    db.commit()
    return stats


# ---------------------------------------------------------------------------
# Lectura para la API
# ---------------------------------------------------------------------------


def _latest_price(db: Session, ticker: str | None) -> dict[str, Any] | None:
    if not ticker:
        return None
    company = db.scalar(select(Company).where(Company.ticker == ticker))
    if company is None:
        return None
    price = db.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company.id)
        .order_by(MarketPrice.date.desc())
        .limit(1)
    )
    if price is None or not price.close:
        return None
    return {
        "price": float(price.close),
        "as_of": price.date.isoformat(),
        "currency": price.quote_currency or "USD",
        "source": price.source,
    }


def deal_payload(db: Session, row: PublicDeal, *, today: date) -> dict[str, Any]:
    current = _latest_price(db, row.target_ticker)
    # Sin misma divisa no hay spread: precio cash USD contra cotizacion en
    # otra moneda daria una ganancia inventada (regla FX de la ficha).
    same_currency = bool(
        current and str(current["currency"]).upper() == str(row.currency).upper()
    )
    math = deal_math(
        cash_price=float(row.cash_price) if row.cash_price is not None else None,
        current_price=current["price"] if current and same_currency else None,
        pre_announcement_price=(
            float(row.pre_announcement_price)
            if row.pre_announcement_price is not None
            else None
        ),
        estimated_close_on=row.estimated_close_on,
        today=today,
    )
    return {
        "id": row.id,
        "target_name": row.target_name,
        "target_ticker": row.target_ticker,
        "buyer_name": row.buyer_name,
        "buyer_ticker": row.buyer_ticker,
        "cash_price": float(row.cash_price) if row.cash_price is not None else None,
        "currency": row.currency,
        "announced_on": row.announced_on.isoformat() if row.announced_on else None,
        "outside_date": row.outside_date.isoformat() if row.outside_date else None,
        "expected_close_text": row.expected_close_text,
        "estimated_close_on": (
            row.estimated_close_on.isoformat() if row.estimated_close_on else None
        ),
        "estimated_close_is_estimate": row.estimated_close_on is not None,
        "pre_announcement_price": (
            float(row.pre_announcement_price)
            if row.pre_announcement_price is not None
            else None
        ),
        "pre_announcement_source": row.pre_announcement_source,
        "status": row.status,
        "completeness": row.completeness,
        "missing": row.missing or [],
        "conditions": row.conditions or [],
        "sources": row.sources or [],
        "current_price": current,
        "math": {
            "spread_gross_pct": math.spread_gross_pct,
            "spread_annualized_pct": math.spread_annualized_pct,
            "days_to_estimated_close": math.days_to_estimated_close,
            "gain_per_share": math.gain_per_share,
            "gain_per_1000": math.gain_per_1000,
            "loss_if_broken_pct": math.loss_if_broken_pct,
            "loss_per_1000": math.loss_per_1000,
            "implied_probability_pct": math.implied_probability_pct,
        },
    }


_SORT_KEYS = {
    "spread": lambda d: (
        d["math"]["spread_gross_pct"] is None,
        -(d["math"]["spread_gross_pct"] or 0),
    ),
    "annualized": lambda d: (
        d["math"]["spread_annualized_pct"] is None,
        -(d["math"]["spread_annualized_pct"] or 0),
    ),
    "announced": lambda d: (d["announced_on"] is None, _neg_date(d["announced_on"])),
}


def _neg_date(iso: str | None) -> int:
    return -date.fromisoformat(iso).toordinal() if iso else 0


def list_deals(
    db: Session, *, sort: str = "spread", today: date | None = None
) -> dict[str, Any]:
    """Solo deals completos y anunciados; los incompletos se cuentan, no se sirven."""
    today = today or datetime.now(UTC).date()
    rows = db.scalars(
        select(PublicDeal).where(
            PublicDeal.completeness == "completo", PublicDeal.status == "anunciado"
        )
    ).all()
    incomplete = db.scalar(
        select(PublicDeal.id).where(PublicDeal.completeness != "completo").limit(1)
    )
    deals = [deal_payload(db, row, today=today) for row in rows]
    deals.sort(key=_SORT_KEYS.get(sort, _SORT_KEYS["spread"]))
    return {
        "status": "ok",
        "sort": sort if sort in _SORT_KEYS else "spread",
        "deals": deals,
        "incomplete_hidden": incomplete is not None,
        "disclaimer": DISCLAIMER,
    }

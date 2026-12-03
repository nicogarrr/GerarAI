"""Rellena Company.exchange desde instrument_references para fichas UNKNOWN.

Las altas por watchlist/enriquecimiento dejan `exchange='UNKNOWN'` y la ficha
no resuelve bien el símbolo de cotización, el país de la bolsa ni el ISIN. La
referencia de instrumentos ya tiene el código de bolsa (NYQ, NMS, LSE...); este
backfill lo traduce solo cuando el ticker es exacto y la razón social es
compatible. Nunca cambia una bolsa ya conocida ni inventa un mercado.

Uso (dry-run por defecto):

    python scripts/backfill_company_exchange.py
    python scripts/backfill_company_exchange.py --confirm
    python scripts/backfill_company_exchange.py --tickers ALL,ALLE --confirm
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import or_, select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company  # noqa: E402
from app.models.entities import InstrumentReference  # noqa: E402
from app.services.company_identity_verification import names_compatible  # noqa: E402

# Código de bolsa de la referencia -> etiqueta que ya usa el maestro.
REFERENCE_EXCHANGE: dict[str, str] = {
    "NYQ": "NEW YORK STOCK EXCHANGE, INC.",
    "NMS": "NASDAQ NMS - GLOBAL MARKET",
    "NCM": "NASDAQ NMS - GLOBAL MARKET",
    "NGM": "NASDAQ NMS - GLOBAL MARKET",
    "ASE": "NYSE MKT LLC",
    "PCX": "NYSE ARCA",
    "BTS": "BATS EXCHANGE",
    "LSE": "LSE",
    "PAR": "EURONEXT PARIS",
    "AMS": "EURONEXT AMSTERDAM",
    "MCE": "BME",
    "BME": "BME",
    "TOR": "TORONTO STOCK EXCHANGE",
    "TSX": "TORONTO STOCK EXCHANGE",
    "ASX": "ASX - ALL MARKETS",
    "HKG": "HONG KONG EXCHANGES AND CLEARING LTD",
    "SWX": "SWISS EXCHANGE",
    "CPH": "OMX NORDIC EXCHANGE COPENHAGEN A/S",
    "PNK": "OTC PINK",
    "OTC": "OTC MARKETS",
}


def mapped_exchange(code: str | None) -> str | None:
    return REFERENCE_EXCHANGE.get((code or "").strip().upper())


def select_candidates(
    db,
    *,
    tickers: set[str] | None = None,
    limit: int | None = None,
) -> tuple[list[dict], list[dict]]:
    stmt = (
        select(Company, InstrumentReference)
        .join(InstrumentReference, InstrumentReference.ticker_normalized == Company.ticker)
        .where(
            or_(
                Company.exchange.is_(None),
                Company.exchange == "",
                Company.exchange == "UNKNOWN",
            )
        )
        .order_by(Company.ticker)
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    if limit is not None:
        stmt = stmt.limit(max(limit, 0))

    candidates: list[dict] = []
    skipped: list[dict] = []
    for company, reference in db.execute(stmt).all():
        ticker = str(company.ticker or "").upper()
        target = mapped_exchange(reference.exchange)
        if target is None:
            skipped.append({"ticker": ticker, "reason": "código de bolsa sin mapeo", "exchange": reference.exchange})
            continue
        if not reference.name or not names_compatible(reference.name, company.name):
            skipped.append({"ticker": ticker, "reason": "razón social no compatible", "reference_name": reference.name})
            continue
        candidates.append(
            {
                "company_id": int(company.id),
                "ticker": ticker,
                "from": company.exchange,
                "to": target,
                "reference_name": reference.name,
                "reference_exchange": reference.exchange,
            }
        )
    return candidates, skipped


def apply_candidates(db, candidates: list[dict]) -> int:
    changed = 0
    for item in candidates:
        company = db.get(Company, item["company_id"])
        if company is None:
            continue
        current = (company.exchange or "").strip().upper()
        if current not in {"", "UNKNOWN"}:
            continue
        company.exchange = item["to"]
        changed += 1
    if changed:
        db.commit()
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="Escribe la bolsa; sin esto solo lista")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    tickers = {item.strip().upper() for item in args.tickers.split(",") if item.strip()} or None
    db = SessionLocal()
    try:
        candidates, skipped = select_candidates(db, tickers=tickers, limit=args.limit)
        changed = apply_candidates(db, candidates) if args.confirm else 0
        print(
            json.dumps(
                {
                    "dry_run": not args.confirm,
                    "candidates": len(candidates),
                    "filled": changed,
                    "skipped": skipped,
                    "items": candidates,
                },
                ensure_ascii=False,
                indent=1,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()

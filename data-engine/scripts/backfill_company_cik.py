"""Rellena Company.cik desde el índice oficial de la SEC.

``company_tickers.json`` es la lista pública de emisores de la SEC. Muchas
fichas US/ADR no tienen CIK, así que su ingesta SEC no arranca y la tesis se
queda sin fundamentales. Este backfill usa el índice oficial y la misma
política fail-closed que la ingesta:

* ticker exacto (o normalizado único, BRK.B vs BRK-B);
* razón social SEC compatible con el nombre de la ficha (nunca un homónimo);
* CIK a 10 dígitos, como el resto de la tabla.

Dry-run por defecto. Sin red en los tests: el índice se inyecta.

    python scripts/backfill_company_cik.py --dry-run
    python scripts/backfill_company_cik.py --confirm
    python scripts/backfill_company_cik.py --tickers ALL,ALLE --confirm
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from sqlalchemy import or_, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models import Company  # noqa: E402
from app.services.sec_ticker import CikIndex  # noqa: E402

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


def load_index(*, client: httpx.Client | None = None) -> CikIndex:
    settings = get_settings()
    owns_client = client is None
    http = client or httpx.Client(
        timeout=30, headers={"User-Agent": settings.sec_user_agent}
    )
    try:
        response = http.get(SEC_TICKERS_URL)
        response.raise_for_status()
        payload = response.json()
    finally:
        if owns_client:
            http.close()
    rows = payload.values() if isinstance(payload, dict) else payload
    entries = []
    for row in rows:
        ticker = str(row.get("ticker") or "").strip()
        cik = str(row.get("cik_str") or row.get("cik") or "").strip()
        title = str(row.get("title") or "").strip()
        if ticker and cik:
            entries.append((ticker, cik, title))
    return CikIndex(entries)


def select_candidates(
    db,
    index: CikIndex,
    *,
    tickers: set[str] | None = None,
    limit: int | None = None,
) -> tuple[list[dict], list[dict]]:
    stmt = (
        select(Company)
        .where(or_(Company.cik.is_(None), Company.cik == ""))
        .order_by(Company.ticker)
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    if limit is not None:
        stmt = stmt.limit(max(limit, 0))

    candidates: list[dict] = []
    skipped: list[dict] = []
    for company in db.scalars(stmt).all():
        ticker = str(company.ticker or "").upper()
        found = index.lookup_named(ticker, company.name)
        if found is None:
            skipped.append({"ticker": ticker, "reason": "sin match SEC con identidad compatible"})
            continue
        candidates.append(
            {
                "company_id": int(company.id),
                "ticker": ticker,
                "cik": str(int(found)).zfill(10),
                "name": company.name,
            }
        )
    return candidates, skipped


def apply_candidates(db, candidates: list[dict]) -> int:
    changed = 0
    for item in candidates:
        company = db.get(Company, item["company_id"])
        if company is None or (company.cik or "").strip():
            continue
        company.cik = item["cik"]
        changed += 1
    if changed:
        db.commit()
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="Escribe los CIK; sin esto solo lista")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument("--limit", type=int, default=None, help="Máximo de Companies a revisar")
    args = parser.parse_args()

    tickers = {t.strip().upper() for t in args.tickers.split(",") if t.strip()} or None
    index = load_index()
    db = SessionLocal()
    try:
        candidates, skipped = select_candidates(db, index, tickers=tickers, limit=args.limit)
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

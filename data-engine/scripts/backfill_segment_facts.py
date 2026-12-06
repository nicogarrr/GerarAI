"""Hechos por segmento del ultimo 10-K de un emisor revisado (RKLB). Accion MANUAL.

Nunca se engancha a workers ni a cron: lo lanza una persona. Dry-run por
defecto (calcula y hace rollback); ``--confirm`` escribe. Un tenant por
ejecucion. Lee la instancia XBRL del 10-K en sec.gov (solo lectura).

    python scripts/backfill_segment_facts.py --tenant-id 2 --ticker RKLB
    python scripts/backfill_segment_facts.py --tenant-id 2 --ticker RKLB --confirm
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, Tenant  # noqa: E402
from app.services.segment_facts_service import SEGMENT_MEMBERS, backfill_segment_facts  # noqa: E402


def run(db, *, tenant_id: int, ticker: str, confirm: bool, **fetchers) -> dict:
    """Ejecuta el backfill de un ticker revisado; sin ``confirm`` deshace todo."""
    ticker = ticker.strip().upper()
    if ticker not in SEGMENT_MEMBERS:
        return {"ok": False, "error": f"{ticker} sin segmentos revisados"}
    if db.get(Tenant, tenant_id) is None:
        return {"ok": False, "error": "tenant no encontrado"}
    db.info["tenant_id"] = tenant_id
    company = db.scalar(select(Company).where(Company.ticker == ticker))
    if company is None:
        return {"ok": False, "error": f"{ticker} no existe"}
    cik = (company.cik or "").strip()
    if not cik:
        return {"ok": False, "error": f"{ticker} sin CIK"}
    result = backfill_segment_facts(db, company, cik=cik, **fetchers)
    if confirm:
        db.commit()
    else:
        db.rollback()
    return {
        "ok": True,
        "dry_run": not confirm,
        "ticker": ticker,
        "facts": result.facts_written,
        "periods": list(result.periods),
        "skipped_periods": list(result.skipped_periods),
        "skipped_reason": result.skipped_reason,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--confirm", action="store_true", help="Escribe; sin esto solo calcula y deshace")
    args = parser.parse_args()
    with SessionLocal() as db:
        out = run(db, tenant_id=args.tenant_id, ticker=args.ticker, confirm=args.confirm)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

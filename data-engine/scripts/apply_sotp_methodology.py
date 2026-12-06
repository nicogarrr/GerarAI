"""Metodologia SOTP citada (RKLB) en un tenant. Accion MANUAL.

Nunca se engancha a workers ni a cron: lo lanza una persona tras el deploy.
Dry-run por defecto (calcula y hace rollback); ``--confirm`` escribe. Un tenant
por ejecucion. Solo rellena huecos: no pisa datos de otra fuente. Despues hay
que regenerar la tesis del ticker en ese tenant.

    python scripts/apply_sotp_methodology.py --tenant-id 2 --ticker RKLB
    python scripts/apply_sotp_methodology.py --tenant-id 2 --ticker RKLB --confirm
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
from app.services.sotp_methodology_service import RULES, apply_sotp_methodology  # noqa: E402


def run(db, *, tenant_id: int, ticker: str, confirm: bool) -> dict:
    ticker = ticker.strip().upper()
    if ticker not in RULES:
        return {"ok": False, "error": f"{ticker} sin metodologia aprobada"}
    if db.get(Tenant, tenant_id) is None:
        return {"ok": False, "error": "tenant no encontrado"}
    db.info["tenant_id"] = tenant_id
    company = db.scalar(select(Company).where(Company.ticker == ticker))
    if company is None:
        return {"ok": False, "error": f"{ticker} no existe"}
    result = apply_sotp_methodology(db, company)
    if confirm:
        db.commit()
    else:
        db.rollback()
    return {
        "ok": True,
        "dry_run": not confirm,
        "ticker": ticker,
        "written": list(result.written),
        "skipped": list(result.skipped),
        "period": result.period,
        "reason": result.reason,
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

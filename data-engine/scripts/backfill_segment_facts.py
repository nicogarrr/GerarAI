"""Hechos por segmento, geografia y producto del ultimo 10-K. Accion MANUAL.

Nunca se engancha a workers ni a cron: lo lanza una persona. Dry-run por
defecto (calcula y hace rollback); ``--confirm`` escribe, solo con ``--ticker``.
``--universe`` es SIEMPRE dry-run: recorre las empresas con CIK e ISIN US y
devuelve el informe de cobertura (hechos por eje, ejes saltados con motivo,
emisores sin instancia bajo su CIK, p. ej. sucesores tras una reorganizacion).
Un tenant por ejecucion. Lee la instancia XBRL del 10-K en sec.gov con el pacer
compartido de la SEC (solo lectura).

    python scripts/backfill_segment_facts.py --tenant-id 2 --ticker RKLB
    python scripts/backfill_segment_facts.py --tenant-id 2 --ticker AAPL --confirm
    python scripts/backfill_segment_facts.py --tenant-id 2 --universe --limit 50 --offset 0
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
from app.services.segment_facts_service import NO_INSTANCE_REASON, backfill_segment_facts  # noqa: E402


def run(db, *, tenant_id: int, ticker: str, confirm: bool, **fetchers) -> dict:
    """Ejecuta el backfill de un ticker revisado; sin ``confirm`` deshace todo."""
    ticker = ticker.strip().upper()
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
        "skipped_axes": list(result.skipped_axes),
        "written_by_axis": dict(result.written_by_axis),
        "skipped_reason": result.skipped_reason,
    }


def run_universe(db, *, tenant_id: int, limit: int, offset: int = 0, **fetchers) -> dict:
    """Dry-run sobre empresas con CIK e ISIN US, en orden de ticker. Nunca escribe."""
    if db.get(Tenant, tenant_id) is None:
        return {"ok": False, "error": "tenant no encontrado"}
    db.info["tenant_id"] = tenant_id
    companies = db.scalars(
        select(Company)
        .where(Company.cik.is_not(None), Company.cik != "", Company.isin.like("US%"))
        .order_by(Company.ticker)
        .limit(limit)
        .offset(offset)
    ).all()
    by_ticker: dict[str, dict] = {}
    totals: dict[str, int] = {"segment": 0, "geo": 0, "product": 0}
    no_instance: list[str] = []
    with_facts = errors = 0
    for company in companies:
        ticker = company.ticker
        cik = company.cik.strip()
        try:
            result = backfill_segment_facts(db, company, cik=cik, **fetchers)
        except Exception as exc:  # noqa: BLE001 - un emisor roto no corta el informe
            errors += 1
            by_ticker[ticker] = {"error": type(exc).__name__}
            continue
        finally:
            db.rollback()
        written = dict(result.written_by_axis)
        for axis, n in written.items():
            totals[axis] = totals.get(axis, 0) + n
        if result.facts_written:
            with_facts += 1
        if result.skipped_reason == NO_INSTANCE_REASON:
            no_instance.append(ticker)
        by_ticker[ticker] = {
            "facts": result.facts_written,
            "by_axis": written,
            "skipped_axes": list(result.skipped_axes),
            "skipped_reason": result.skipped_reason,
        }
    return {
        "ok": True,
        "dry_run": True,
        "tenant_id": tenant_id,
        "examined": len(companies),
        "with_facts": with_facts,
        "errors": errors,
        "facts_by_axis": totals,
        "sin_instancia_bajo_su_cik": no_instance,
        "by_ticker": by_ticker,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--ticker")
    parser.add_argument(
        "--universe", action="store_true", help="Informe dry-run sobre el universo US con CIK"
    )
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--confirm", action="store_true", help="Escribe; sin esto solo calcula y deshace")
    args = parser.parse_args()
    if bool(args.ticker) == args.universe:
        parser.error("indica --ticker o --universe")
    if args.universe and args.confirm:
        parser.error("--universe es solo dry-run: no admite --confirm")
    with SessionLocal() as db:
        if args.universe:
            out = run_universe(db, tenant_id=args.tenant_id, limit=args.limit, offset=args.offset)
        else:
            out = run(db, tenant_id=args.tenant_id, ticker=args.ticker, confirm=args.confirm)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

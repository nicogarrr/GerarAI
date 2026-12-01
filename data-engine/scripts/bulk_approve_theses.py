"""Aprueba en bloque la última tesis `final` de cada empresa de un tenant.

Las tesis `final` ya pasaron la auditoría de generación; este script aplica la
MISMA transición que el botón de la UI (`apply_approval_decision`), con sus
comprobaciones (estado aprobable, inputs no inferidos, versión vigente). No
inventa estados ni salta la puerta de publicación.

Uso (dry-run por defecto):

    python scripts/bulk_approve_theses.py --tenant 2
    python scripts/bulk_approve_theses.py --tenant 2 --confirm
    python scripts/bulk_approve_theses.py --tenant 2 --limit 10 --confirm
    python scripts/bulk_approve_theses.py --tenant 2 --tickers AAPL,MSFT --confirm

Salida: JSON con aprobadas, fallidas y el motivo de cada fallo. El dry-run
lista exactamente lo que se aprobaría.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import desc, exists, select  # noqa: E402
from sqlalchemy.orm import aliased  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, ThesisVersion  # noqa: E402
from app.services.thesis_approval_service import (  # noqa: E402
    DECISION_APPROVE,
    apply_approval_decision,
)


def _latest_final_by_company(db, tenant_id: int, tickers: set[str] | None) -> list[tuple[ThesisVersion, str]]:
    # Una empresa que ya tiene una versión publicada no necesita otra: aprobar
    # una `final` anterior solo produce el error "vN is stale".
    published = aliased(ThesisVersion)
    already_published = exists(
        select(published.id).where(
            published.company_id == ThesisVersion.company_id,
            published.tenant_id == tenant_id,
            published.status == "published",
        )
    )
    stmt = (
        select(ThesisVersion, Company.ticker)
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.status == "final",
            ~already_published,
        )
        .order_by(ThesisVersion.company_id, desc(ThesisVersion.version))
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    rows = db.execute(stmt).all()
    latest: dict[int, tuple[ThesisVersion, str]] = {}
    for thesis, ticker in rows:
        latest.setdefault(int(thesis.company_id), (thesis, str(ticker)))
    return sorted(latest.values(), key=lambda item: item[1])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant", type=int, required=True, help="Tenant cuyas tesis se aprueban")
    parser.add_argument("--confirm", action="store_true", help="Aplica la aprobación; sin esto solo lista")
    parser.add_argument("--limit", type=int, default=None, help="Máximo de empresas a procesar")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument(
        "--max-abs-margin",
        type=float,
        default=None,
        help="Excluye tesis con |margen de seguridad| mayor que este valor (p. ej. 1.0)",
    )
    args = parser.parse_args()

    tickers = {t.strip().upper() for t in args.tickers.split(",") if t.strip()} or None
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        candidates = _latest_final_by_company(db, args.tenant, tickers)
        excluded = []
        if args.max_abs_margin is not None:
            kept = []
            for thesis, ticker in candidates:
                margin = float(thesis.margin_of_safety) if thesis.margin_of_safety is not None else None
                if margin is not None and abs(margin) > args.max_abs_margin:
                    excluded.append({
                        "ticker": ticker,
                        "margin_of_safety": margin,
                        "reason": f"|margen| > {args.max_abs_margin:g}",
                    })
                else:
                    kept.append((thesis, ticker))
            candidates = kept
        if args.limit is not None:
            candidates = candidates[: max(0, args.limit)]
        listed = [
            {
                "ticker": ticker,
                "thesis_id": thesis.id,
                "version": thesis.version,
                "rating": thesis.rating,
                "expected_value": str(thesis.expected_value) if thesis.expected_value is not None else None,
                "margin_of_safety": str(thesis.margin_of_safety) if thesis.margin_of_safety is not None else None,
                "created_at": thesis.created_at.isoformat() if thesis.created_at else None,
            }
            for thesis, ticker in candidates
        ]
        result: dict = {
            "tenant": args.tenant,
            "dry_run": not args.confirm,
            "candidates": len(listed),
            "items": listed,
            "excluded": excluded,
            "approved": [],
            "failed": [],
        }
        if args.confirm:
            for thesis, ticker in candidates:
                try:
                    apply_approval_decision(
                        db, thesis.id, DECISION_APPROVE, via="bulk-cli"
                    )
                    result["approved"].append(ticker)
                except ValueError as exc:
                    db.rollback()
                    result["failed"].append({"ticker": ticker, "reason": str(exc)})
        print(json.dumps(result, ensure_ascii=False, indent=1))
    finally:
        db.close()


if __name__ == "__main__":
    main()

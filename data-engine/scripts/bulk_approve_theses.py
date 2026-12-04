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
from app.models import Company, Position, ThesisVersion, WatchItem  # noqa: E402
from app.services.thesis_approval_service import (  # noqa: E402
    DECISION_APPROVE,
    _assert_approvable,
    apply_approval_decision,
)
from app.services.thesis_service import ThesisService  # noqa: E402


def _latest_final_by_company(
    db,
    tenant_id: int,
    tickers: set[str] | None,
    *,
    skipped_newer: list[dict] | None = None,
) -> list[tuple[ThesisVersion, str]]:
    """Última versión por empresa cuando esa última versión es `final`.

    Antes filtraba `status == 'final'` antes de agrupar, de modo que una `final`
    antigua superada por un `draft` o `insufficient_data` posterior entraba y
    fallaba en `apply_approval_decision` con `"vN is stale"`. Ahora toma la
    versión máxima por empresa sin filtrar por estado primero y descarta las que
    ya tienen una versión posterior no `final`.
    """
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
            ~already_published,
        )
        .order_by(ThesisVersion.company_id, desc(ThesisVersion.version))
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    rows = db.execute(stmt).all()
    latest_any: dict[int, tuple[ThesisVersion, str]] = {}
    has_older_final: set[int] = set()
    for thesis, ticker in rows:
        cid = int(thesis.company_id)
        if cid not in latest_any:
            latest_any[cid] = (thesis, str(ticker))
        elif thesis.status == "final":
            has_older_final.add(cid)

    eligible: list[tuple[ThesisVersion, str]] = []
    for cid, (thesis, ticker) in latest_any.items():
        if thesis.status == "final":
            eligible.append((thesis, ticker))
        elif cid in has_older_final and skipped_newer is not None:
            skipped_newer.append(
                {
                    "ticker": ticker,
                    "latest_version": thesis.version,
                    "latest_status": thesis.status,
                    "reason": f"última versión v{thesis.version} en {thesis.status} (final previa obsoleta)",
                }
            )
    return sorted(eligible, key=lambda item: item[1])


def _tenant_relevant_tickers(db, tenant_id: int) -> set[str]:
    """Tickers en cartera activa o watchlist del tenant."""
    held = {
        str(t or "").upper()
        for t in db.scalars(
            select(Company.ticker)
            .join(Position, Position.company_id == Company.id)
            .where(Position.tenant_id == tenant_id, Position.quantity > 0)
        ).all()
    }
    watched = {
        str(t or "").upper()
        for t in db.scalars(select(WatchItem.company).where(WatchItem.tenant_id == tenant_id)).all()
    }
    return {t for t in (held | watched) if t}


def _backfill_catalysts(
    db,
    tenant_id: int,
    tickers: set[str] | None,
    *,
    confirm: bool,
) -> dict:
    """Rellena catálisis en la última `published` y la última `final` por empresa.

    Una empresa puede tener una `final` más nueva que su `published`; mirar
    solo la última global dejaba la tesis que se muestra sin catálisis.
    """
    stmt = (
        select(ThesisVersion, Company)
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.status.in_(("published", "final")),
        )
        .order_by(ThesisVersion.company_id, desc(ThesisVersion.version))
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    latest_by_company_status: dict[tuple[int, str], tuple[ThesisVersion, Company]] = {}
    for thesis, company in db.execute(stmt).all():
        latest_by_company_status.setdefault(
            (int(thesis.company_id), str(thesis.status)), (thesis, company)
        )

    svc = ThesisService()
    updated: list[dict] = []
    no_catalysts_available: list[str] = []
    for thesis, company in sorted(
        latest_by_company_status.values(), key=lambda x: (str(x[1].ticker), str(x[0].status))
    ):
        if thesis.catalysts:
            continue
        derived = svc._catalysts({}, db=db, company=company)
        if not derived:
            no_catalysts_available.append(str(company.ticker))
            continue
        updated.append(
            {
                "ticker": company.ticker,
                "thesis_id": thesis.id,
                "status": thesis.status,
                "version": thesis.version,
                "catalysts_count": len(derived),
            }
        )
        if confirm:
            thesis.catalysts = derived
    if confirm and updated:
        db.commit()
    return {
        "candidates": len(updated),
        "updated": updated if not confirm else [item["ticker"] for item in updated],
        "without_real_catalysts": no_catalysts_available,
    }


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
    parser.add_argument(
        "--prioritize-holdings",
        action="store_true",
        help="Procesa primero empresas de cartera y watchlist del tenant",
    )
    parser.add_argument(
        "--backfill-catalysts",
        action="store_true",
        help="Rellena catalizadores reales (earnings, oficiales, ex-dividendo) en tesis sin catalizadores",
    )
    args = parser.parse_args()

    tickers = {t.strip().upper() for t in args.tickers.split(",") if t.strip()} or None
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        skipped_newer: list[dict] = []
        candidates = _latest_final_by_company(
            db, args.tenant, tickers, skipped_newer=skipped_newer
        )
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
        if args.prioritize_holdings:
            relevant = _tenant_relevant_tickers(db, args.tenant)
            candidates.sort(key=lambda item: (item[1].upper() not in relevant, item[1]))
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
            "skipped_newer_version": skipped_newer,
            "approved": [],
            "failed": [],
        }
        if not args.confirm:
            # Dry-run con las MISMAS guardas que apply_approval_decision (solo lectura:
            # _assert_approvable no escribe): lista que se aprobaria y que fallaria y por que.
            would_approve: list[str] = []
            would_fail: list[dict] = []
            for thesis, ticker in candidates:
                try:
                    _assert_approvable(db, thesis)
                    would_approve.append(ticker)
                except ValueError as exc:
                    would_fail.append({"ticker": ticker, "reason": str(exc)})
            result["guard_check"] = {
                "would_approve": would_approve,
                "would_approve_count": len(would_approve),
                "would_fail": would_fail,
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
        if args.backfill_catalysts:
            result["catalysts_backfill"] = _backfill_catalysts(
                db, args.tenant, tickers, confirm=args.confirm
            )
        print(json.dumps(result, ensure_ascii=False, indent=1))
    finally:
        db.close()


if __name__ == "__main__":
    main()

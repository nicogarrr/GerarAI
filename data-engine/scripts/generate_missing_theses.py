"""Genera tesis para las mayores empresas sin decision publicada.

La cobertura se medía sobre 2.138 empresas y solo 157 tenían tesis visible. El
cuello no era el número de fuentes: las mayores del universo (LLY, JPM, MA,
XOM...) no tenían ninguna tesis generada. Este script selecciona por la última
capitalización reportada, excluye las que ya tienen `published`/`final` y
genera con la MISMA ruta que la UI (`ThesisService.generate`).

Opcionalmente aprueba las `final` recién generadas con la misma transición que
el botón de la UI (`apply_approval_decision`) y el mismo tope de margen que el
backfill, para no publicar valoraciones absurdas.

Uso (contenedor backend, dry-run por defecto):

    python scripts/generate_missing_theses.py --tenant 2 --top 100
    python scripts/generate_missing_theses.py --tenant 2 --top 100 --confirm
    python scripts/generate_missing_theses.py --tenant 2 --top 100 --confirm --approve
    python scripts/generate_missing_theses.py --tenant 2 --tickers LLY,JPM --confirm --approve

Salida: JSON con objetivos, generadas, aprobadas y errores. El dry-run lista
exactamente lo que se generaría.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import and_, func, select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, FinancialFact, ThesisVersion  # noqa: E402
from app.services.thesis_approval_service import (  # noqa: E402
    DECISION_APPROVE,
    apply_approval_decision,
)
from app.services.thesis_service import ThesisService  # noqa: E402

DEFAULT_MAX_ABS_MARGIN = 1.0


def latest_market_cap_subquery():
    """Una fila por empresa: el market_cap más reciente (filed y luego id)."""
    return (
        select(
            FinancialFact.company_id.label("company_id"),
            FinancialFact.value.label("market_cap"),
            func.row_number()
            .over(
                partition_by=FinancialFact.company_id,
                order_by=(FinancialFact.filed.desc().nullslast(), FinancialFact.id.desc()),
            )
            .label("row_number"),
        )
        .where(FinancialFact.metric == "market_cap")
        .subquery()
    )


def select_targets(
    db,
    tenant_id: int,
    *,
    top: int,
    min_market_cap_b: float | None = None,
    tickers: set[str] | None = None,
) -> list[dict]:
    """Mayores empresas sin tesis `published`/`final` en el tenant."""
    cap = latest_market_cap_subquery()
    already_decided = select(ThesisVersion.company_id).where(
        ThesisVersion.tenant_id == tenant_id,
        ThesisVersion.status.in_(("published", "final")),
    )
    stmt = (
        select(Company.ticker, Company.name, cap.c.market_cap)
        .outerjoin(cap, and_(cap.c.company_id == Company.id, cap.c.row_number == 1))
        .where(
            Company.delisted_at.is_(None),
            ~Company.id.in_(already_decided),
        )
        .order_by(cap.c.market_cap.desc().nullslast(), Company.ticker)
    )
    if min_market_cap_b is not None:
        stmt = stmt.where(cap.c.market_cap >= min_market_cap_b * 1e9)
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    else:
        # Sin lista explícita, el orden por capitalización exige el dato: una
        # empresa sin market_cap no puede competir por el top.
        stmt = stmt.where(cap.c.market_cap.is_not(None))
    if top > 0:
        stmt = stmt.limit(top)
    return [
        {
            "ticker": str(ticker),
            "name": str(name),
            "market_cap_b": round(float(value) / 1e9, 2) if value is not None else None,
        }
        for ticker, name, value in db.execute(stmt).all()
    ]


def _margin_within_limit(thesis: ThesisVersion, max_abs_margin: float) -> bool:
    margin = thesis.margin_of_safety
    if margin is None:
        return False
    return abs(float(margin)) <= max_abs_margin


def generate_targets(
    db,
    targets: list[dict],
    *,
    approve: bool,
    max_abs_margin: float = DEFAULT_MAX_ABS_MARGIN,
    force_new_version: bool = False,
) -> dict:
    service = ThesisService()
    generated: list[dict] = []
    approved: list[str] = []
    failed: list[dict] = []
    for target in targets:
        ticker = target["ticker"]
        try:
            thesis = service.generate(
                db, ticker, force_new_version=force_new_version
            )
            row = {
                "ticker": ticker,
                "thesis_id": thesis.id,
                "version": thesis.version,
                "status": thesis.status,
                "rating": thesis.rating,
                "margin_of_safety": (
                    str(thesis.margin_of_safety) if thesis.margin_of_safety is not None else None
                ),
            }
            if approve and thesis.status == "final" and _margin_within_limit(thesis, max_abs_margin):
                apply_approval_decision(db, thesis.id, DECISION_APPROVE, via="coverage-cli")
                row["approved"] = True
                approved.append(ticker)
            else:
                row["approved"] = False
            generated.append(row)
            print(
                f"{ticker}: {thesis.status} v{thesis.version}"
                f"{' aprobada' if row['approved'] else ''}",
                file=sys.stderr,
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 - una empresa rota no frena el lote
            db.rollback()
            failed.append({"ticker": ticker, "error": f"{type(exc).__name__}: {exc}"[:500]})
            print(f"{ticker}: ERROR {type(exc).__name__}", file=sys.stderr, flush=True)
    return {"generated": generated, "approved": approved, "failed": failed}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=int, required=True)
    parser.add_argument("--top", type=int, default=100, help="Profundidad por capitalización (0 = sin tope)")
    parser.add_argument("--limit", type=int, default=None, help="Máximo de empresas a procesar")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = top por capitalización")
    parser.add_argument("--min-market-cap-b", type=float, default=None, help="Capitalización mínima en miles de millones")
    parser.add_argument("--confirm", action="store_true", help="Genera de verdad; sin esto solo lista")
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Aprueba las `final` generadas (misma transición que la UI)",
    )
    parser.add_argument(
        "--max-abs-margin",
        type=float,
        default=DEFAULT_MAX_ABS_MARGIN,
        help=f"Tope de |margen| para aprobar (por defecto {DEFAULT_MAX_ABS_MARGIN:g})",
    )
    parser.add_argument(
        "--force-new-version",
        action="store_true",
        help=(
            "Regenera aunque la firma de insufficient_data no cambie. Útil tras "
            "ingerir hechos nuevos que el fingerprint antiguo no veía."
        ),
    )
    args = parser.parse_args()

    tickers = {t.strip().upper() for t in args.tickers.split(",") if t.strip()} or None
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        targets = select_targets(
            db,
            args.tenant,
            top=args.top,
            min_market_cap_b=args.min_market_cap_b,
            tickers=tickers,
        )
        if args.limit is not None:
            targets = targets[: max(0, args.limit)]
        result: dict = {
            "tenant": args.tenant,
            "dry_run": not args.confirm,
            "targets": targets,
            "generated": [],
            "approved": [],
            "failed": [],
        }
        if args.confirm:
            result.update(
                generate_targets(
                    db,
                    targets,
                    approve=args.approve,
                    max_abs_margin=args.max_abs_margin,
                    force_new_version=args.force_new_version,
                )
            )
        print(json.dumps(result, ensure_ascii=False, indent=1))
    finally:
        db.close()


if __name__ == "__main__":
    main()

"""Recalculo one-off del WACC de las empresas en capital_amounts_scale_mismatch.

Caso: 988 pares (tenant, empresa) medidos en prod el 3-dic-2026 con el ultimo
run de la metrica wacc unavailable por ``capital_amounts_scale_mismatch`` y el
combo derived/SEC/USD/USD (market_cap derivado precio x acciones + deuda SEC,
ambos absolutos). Era un falso rechazo por etiqueta, corregido en #6505 (cap
derivado con base de acciones verificable cuenta como absoluto). La cola
natural de reintentos tardaria semanas; este script acelera SOLO esos pares
via WaccInputService.refresh, el mismo camino del ensure previo a la tesis.

Uso:
    python data-engine/scripts/recalc_wacc_scale_mismatch.py --dry-run
    python data-engine/scripts/recalc_wacc_scale_mismatch.py [--limit N] [--sleep 2.0]

Garantias:
- Seleccion conservadora: ultimo run de wacc del par unavailable con
  capital_amounts_scale_mismatch en su trace, cap vigente 'derived'/USD y
  deuda vigente 'SEC'/USD. Los casos ESEF y de divisa cruzada NO se tocan:
  no son falso rechazo.
- Idempotente: un par cuyo ultimo run ya es ok (p. ej. recalculado por la
  cola natural despues del deploy) se salta.
- Topes de red: una empresa cada --sleep segundos (defecto 2 s) y cache
  compartida FRED/ERP entre llamadas (la serie y el ERP son globales; solo
  beta/cap van empresa a empresa).
- Nunca lanza por una empresa: un fallo de proveedor se anota y se sigue.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MISMATCH_REASON = "capital_amounts_scale_mismatch"


def _latest_wacc_run(db, tenant_id: int, company_id: int):
    """El run mas reciente de la metrica wacc para (tenant, empresa)."""
    from sqlalchemy import select

    from app.models import CalculatedMetric

    return db.scalars(
        select(CalculatedMetric)
        .where(
            CalculatedMetric.tenant_id == tenant_id,
            CalculatedMetric.company_id == company_id,
            CalculatedMetric.metric == "wacc",
        )
        .order_by(CalculatedMetric.created_at.desc(), CalculatedMetric.id.desc())
        .limit(1)
    ).first()


def _latest_fact_for(db, tenant_id: int, company_id: int, metric: str):
    """El hecho vigente de una metrica para (tenant, empresa), cualquier fuente."""
    from sqlalchemy import select

    from app.models import FinancialFact

    return db.scalars(
        select(FinancialFact)
        .where(
            FinancialFact.tenant_id == tenant_id,
            FinancialFact.company_id == company_id,
            FinancialFact.metric == metric,
        )
        .order_by(FinancialFact.period.desc(), FinancialFact.id.desc())
        .limit(1)
    ).first()


def _is_mismatch_run(run) -> bool:
    """True si el run esta unavailable por capital_amounts_scale_mismatch."""
    if run is None or run.status != "unavailable":
        return False
    trace = run.calculation_trace or {}
    return MISMATCH_REASON in (trace.get("missing_inputs") or [])


def _combo_is_derived_sec_usd(cap, debt) -> bool:
    """El combo del falso rechazo: cap derivado USD + deuda SEC USD.

    ESEF (escala no conservada) y las divisas cruzadas quedan fuera a
    proposito: esos rechazos son correctos y no los arregla el recalculo.
    """
    return (
        cap is not None
        and debt is not None
        and cap.source_type == "derived"
        and debt.source_type == "SEC"
        and cap.unit == "USD"
        and debt.unit == "USD"
    )


def pair_is_pending(db, tenant_id: int, company_id: int) -> bool:
    """True si el par sigue pendiente: ultimo run mismatch con el combo."""
    run = _latest_wacc_run(db, tenant_id, company_id)
    if not _is_mismatch_run(run):
        return False
    cap = _latest_fact_for(db, tenant_id, company_id, "market_cap")
    debt = _latest_fact_for(db, tenant_id, company_id, "total_debt")
    return _combo_is_derived_sec_usd(cap, debt)


def find_pending_pairs(db) -> list[tuple[int, int]]:
    """Todos los pares (tenant_id, company_id) pendientes del recalculo.

    Primero acota por el ultimo run de wacc (una consulta: ultimo run del
    par unavailable con la razon en su trace), luego verifica el combo
    cap/deuda hecho a hecho solo en los candidatos.
    """
    from sqlalchemy import String, cast, func, select

    from app.models import CalculatedMetric

    latest = (
        select(
            CalculatedMetric.tenant_id.label("tenant_id"),
            CalculatedMetric.company_id.label("company_id"),
            # El ultimo run manda: created_at maximo por par.
            func.max(CalculatedMetric.created_at).label("max_created"),
        )
        .where(CalculatedMetric.metric == "wacc")
        .group_by(CalculatedMetric.tenant_id, CalculatedMetric.company_id)
        .subquery()
    )
    rows = db.execute(
        select(CalculatedMetric.tenant_id, CalculatedMetric.company_id)
        .select_from(latest)
        .join(
            CalculatedMetric,
            (CalculatedMetric.tenant_id == latest.c.tenant_id)
            & (CalculatedMetric.company_id == latest.c.company_id)
            & (CalculatedMetric.created_at == latest.c.max_created)
            & (CalculatedMetric.metric == "wacc"),
        )
        .where(
            CalculatedMetric.status == "unavailable",
            cast(CalculatedMetric.calculation_trace, String).like(f"%{MISMATCH_REASON}%"),
        )
    ).all()
    pending = []
    for tenant_id, company_id in rows:
        cap = _latest_fact_for(db, int(tenant_id), int(company_id), "market_cap")
        debt = _latest_fact_for(db, int(tenant_id), int(company_id), "total_debt")
        if _combo_is_derived_sec_usd(cap, debt):
            pending.append((int(tenant_id), int(company_id)))
    return pending


def recalc_pairs(
    pairs: list[tuple[int, int]],
    *,
    dry_run: bool,
    limit: int | None,
    sleep_s: float,
    session_factory,
) -> dict:
    """Recalcula los pares; devuelve el resumen contable.

    ``shared`` viaja entre llamadas: FRED y el ERP de Damodaran son globales
    y sin cache un barrido repetiria miles de llamadas identicas (docstring
    de WaccInputService.refresh).
    """
    from app.models import Company
    from app.services.async_bridge import run_from_any_context
    from app.services.wacc_input_service import WaccInputService

    summary = {"candidates": len(pairs), "refreshed": 0, "skipped": 0, "failed": 0}
    shared: dict = {}
    selected = pairs if limit is None else pairs[:limit]
    for tenant_id, company_id in selected:
        db = session_factory()
        try:
            db.info["tenant_id"] = tenant_id
            company = db.get(Company, company_id)
            if company is None or not pair_is_pending(db, tenant_id, company_id):
                summary["skipped"] += 1
                continue
            if dry_run:
                summary["refreshed"] += 1
                continue
            try:
                run_from_any_context(
                    WaccInputService().refresh(db, company, shared=shared),
                    timeout=120,
                )
                db.commit()
                summary["refreshed"] += 1
            except Exception as exc:  # noqa: BLE001 - una empresa nunca para el barrido
                db.rollback()
                summary["failed"] += 1
                print(
                    f"fallo tenant={tenant_id} company={company_id}: "
                    f"{type(exc).__name__}",
                    flush=True,
                )
            time.sleep(sleep_s)
        finally:
            db.close()
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="cuenta sin recalcular")
    parser.add_argument("--limit", type=int, default=None, help="maximo de pares")
    parser.add_argument("--sleep", type=float, default=2.0, help="segundos entre empresas")
    args = parser.parse_args(argv)

    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        pairs = find_pending_pairs(db)
    finally:
        db.close()
    print(f"pares pendientes: {len(pairs)}", flush=True)
    summary = recalc_pairs(
        pairs,
        dry_run=args.dry_run,
        limit=args.limit,
        sleep_s=args.sleep,
        session_factory=SessionLocal,
    )
    print(
        f"resumen: {summary['refreshed']} recalculados, "
        f"{summary['skipped']} saltados, {summary['failed']} fallidos",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

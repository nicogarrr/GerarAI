"""Poda de runs viejos de ProPicks (propick_runs + propick_candidates).

Cada run persiste el universo entero; sin retencion la tabla llego a
~1,05 M filas / 1,4 GB (12-dic-2026) y volvio a >1 M en ~21 h tras
borrar 606.619 filas el 11-dic. execute_run ya poda a los ultimos 30
runs por tenant tras cada corrida; este script hace la limpieza
inmediata sin esperar al run diario, por lotes con commit por lote.

Uso:
    # dry-run (por defecto): cuenta runs/candidatos a borrar por tenant
    python scripts/prune_propick_runs.py
    # aplica
    python scripts/prune_propick_runs.py --apply
    # otro techo de retencion
    python scripts/prune_propick_runs.py --apply --keep 14

Conserva siempre el ultimo run completado de cada tenant. Tras aplicar,
VACUUM (ANALYZE) propick_candidates devuelve espacio al SO si se
quiere; autovacuum reutiliza el hueco dentro de la tabla.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.entities import ProPickRun
from app.services.propicks_funnel_service import RETENTION_KEEP_RUNS, prune_old_runs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="escribe los cambios (por defecto dry-run)")
    parser.add_argument("--keep", type=int, default=RETENTION_KEEP_RUNS)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        tenant_ids = list(db.scalars(
            select(ProPickRun.tenant_id).distinct()
            .execution_options(include_all_tenants=True)
        ))
        total_runs = total_candidates = 0
        for tenant_id in tenant_ids:
            stats = prune_old_runs(
                db, tenant_id=tenant_id, keep=args.keep, apply=args.apply,
            )
            total_runs += stats["runs"]
            total_candidates += stats["candidates"]
            print(f"tenant={tenant_id}: runs={stats['runs']} "
                  f"candidatos={stats['candidates']}")
    finally:
        db.close()
    mode = "APLICADO" if args.apply else "DRY-RUN (sin escribir)"
    print(f"[{mode}] keep={args.keep} total runs={total_runs} "
          f"candidatos={total_candidates}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

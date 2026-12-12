"""Backfill de dedup_key y borrado de duplicados historicos de news_events.

Tras la migracion 0172 la ingesta nueva ya no duplica (indice unico
parcial por tenant), pero el historico (~1,08 M filas el 12-dic-2026)
sigue sin clave y con duplicados. Este script barre por lotes en
orden de id: la primera fila de cada (tenant, clave natural) queda
como canonica con backfill; las demas se borran salvo protegidas
(referenciadas por alert_analyses/primary_source_records, con
sec_filing_identity o privadas del usuario). Ver
app/services/news_dedup_cleanup.py.

Uso:
    # dry-run (por defecto): cuenta canonicas/duplicados/protegidas
    python scripts/dedup_news_events.py
    # aplica, con commit por lote de 5000
    python scripts/dedup_news_events.py --apply
    # acota el barrido (p.ej. primera pasada de verificacion)
    python scripts/dedup_news_events.py --apply --max-batches 20

Seguro de re-ejecutar: idempotente (las canonicas ya con clave no se
reescriben y los duplicados borrados no reaparecen). No bloquea la
app: lotes cortos con commit; el indice unico ya frena duplicados
nuevos mientras corre.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal
from app.services.news_dedup_cleanup import run_news_dedup_cleanup


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="escribe los cambios (por defecto dry-run)")
    parser.add_argument("--batch-size", type=int, default=5000)
    parser.add_argument("--max-batches", type=int, default=None)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        stats = run_news_dedup_cleanup(
            db, apply=args.apply,
            batch_size=args.batch_size, max_batches=args.max_batches,
        )
    finally:
        db.close()
    mode = "APLICADO" if args.apply else "DRY-RUN (sin escribir)"
    print(f"[{mode}] escaneadas={stats.scanned} canonicas={stats.canonical} "
          f"backfill={stats.backfilled} duplicados={stats.duplicates} "
          f"borrados={stats.deleted} protegidas={stats.protected} "
          f"sin_clave={stats.skipped_no_key} privadas={stats.skipped_private}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

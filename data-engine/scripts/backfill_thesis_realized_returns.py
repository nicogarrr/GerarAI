"""Diagnostico y backfill de ``thesis_realized_returns`` («Nuestro acierto»).

Dry-run por defecto: cuenta las versiones publicadas sin fila y explica por que
(exclusion legitima o pendiente). ``--apply`` ejecuta ``refresh_track_record``,
el mismo servicio idempotente del job diario (huella de precios; las filas
cerradas no se tocan; nunca se inventa un valor razonable).

``--apply`` y ``--simular`` SOLO en una copia de la base: se niega si ``settings.is_production``
y exige ``--copia-confirmada`` ademas. Sin UX, sin migracion.

    python scripts/backfill_thesis_realized_returns.py --tenant-id 2
    python scripts/backfill_thesis_realized_returns.py --tenant-id 2 --simular --copia-confirmada
    python scripts/backfill_thesis_realized_returns.py --tenant-id 2 --apply --copia-confirmada
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.services.thesis_track_record_service import (  # noqa: E402
    missing_rows_report,
    refresh_track_record,
    simulate_missing_scoring,
)


def run(db, *, apply: bool, copia_confirmada: bool, is_production: bool, simular: bool = False) -> dict:
    """Devuelve el informe antes y, con ``apply``, el resultado y el informe despues."""
    out: dict = {"antes": missing_rows_report(db), "applied": False}
    if not apply and not simular:
        return out
    if is_production:
        raise SystemExit("--apply/--simular rechazado: settings.is_production. Solo en una copia de la base.")
    if not copia_confirmada:
        raise SystemExit("--apply/--simular exige --copia-confirmada (confirma que la base es una copia, no produccion).")
    if simular and not apply:
        # Escribe y revierte en un SAVEPOINT: por eso exige copia igual que --apply.
        out["simulacion"] = simulate_missing_scoring(db)
        return out
    out["refresh"] = refresh_track_record(db)
    out["applied"] = True
    out["despues"] = missing_rows_report(db)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--simular", action="store_true", help="puntua en un SAVEPOINT revertido y lista los errores por empresa (solo en copia)")
    parser.add_argument("--copia-confirmada", action="store_true")
    args = parser.parse_args(argv)
    settings = get_settings()
    if (args.apply or args.simular) and settings.is_production:
        raise SystemExit("--apply/--simular rechazado: settings.is_production. Solo en una copia de la base.")
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant_id
    try:
        result = run(db, apply=args.apply, copia_confirmada=args.copia_confirmada, is_production=settings.is_production, simular=args.simular)
    finally:
        db.close()
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

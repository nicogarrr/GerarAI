"""Backfill del sello Lean 4 para tesis publicadas antes de encender el sello.

El sello solo se emitía al publicar, así que las tesis ya publicadas no
llevan insignia aunque su aritmética compile. Este script las sella a
posteriori en tandas acotadas e idempotentes, sin republicar ni tocar
cifras: solo añade ``valuation_basis["lean_seal"]`` si la prueba compila
(ver ``app/services/thesis_lean_backfill.py``). Si no compila, la tesis
queda sin sello y el motivo registrado en ``audit_logs``.

Uso (desde data-engine, en el contenedor backend de producción, que es
donde vive Lean 4.36.0):

    # inventario de la primera tanda, sin compilar ni escribir
    python scripts/backfill_thesis_lean_seals.py
    # sella una tanda de 50 (defecto) y dice el cursor para la siguiente
    python scripts/backfill_thesis_lean_seals.py --apply
    python scripts/backfill_thesis_lean_seals.py --apply --after-id 1234 --limit 50

Repetir hasta que ``scanned`` sea 0. Re-ejecutar una tanda ya hecha es
inocuo: lo sellado se salta sin compilar y lo que no compila con esas
cifras no se recompila (los fallos registrados antes de la recuperación
de pesos de la traza del motor sí se reintentan una vez). Respeta
``THESIS_LEAN_SEAL_ENABLED``: con el sello apagado, ``--apply`` no escribe.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal
from app.services.thesis_lean_backfill import DEFAULT_LIMIT, MAX_LIMIT, backfill_published_lean_seals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="compila y escribe sellos (por defecto: inventario)")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help=f"tesis por tanda (1-{MAX_LIMIT})")
    parser.add_argument("--after-id", type=int, default=0, help="cursor: solo tesis con id mayor")
    parser.add_argument("--timeout", type=float, default=None, help="presupuesto por tesis en s (techo 30)")
    parser.add_argument("--json", action="store_true", help="parte completo en JSON")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = backfill_published_lean_seals(
            db,
            limit=args.limit,
            after_id=args.after_id,
            timeout_seconds=args.timeout,
            dry_run=not args.apply,
        )
    finally:
        db.close()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        mode = "APLICADO" if args.apply else "INVENTARIO (sin compilar ni escribir)"
        print(f"Backfill sello Lean [{mode}] after_id={report['after_id']} limit={report['limit']}")
        print(
            "  escaneadas={scanned} selladas={sealed} "
            "(con pesos recuperados de la traza: {sealed_with_recovered_probabilities}) "
            "por_intentar={would_seal_attempt} "
            "ya_selladas={already_sealed} no_formalizables={not_formalizable} "
            "no_compilan={not_sealed_deterministic} transitorios={not_sealed_transient} "
            "fallos_conocidos={skipped_known_failure} obsoletas={stale_skipped}".format(**report)
        )
        for row in report["results"]:
            if row["status"] not in ("sealed", "already_sealed", "would_seal_attempt"):
                print(f"  - {row['ticker']} v{row['version']} id={row['thesis_id']}: "
                      f"{row['status']} {row.get('reason', '')}".rstrip())
        if report["seal_disabled"]:
            print("Sello apagado (THESIS_LEAN_SEAL_ENABLED=false): no se ha escrito nada.")
        elif report["environment_unavailable"]:
            print("Compilador Lean no disponible en este entorno: tanda detenida, "
                  "reintentar donde viva Lean (contenedor backend).")
        elif report["scanned"] == 0:
            print("Sin tesis publicadas tras el cursor: backfill completo.")
        elif not args.apply:
            print("Repite con --apply para sellar esta tanda.")
        else:
            print(f"Siguiente tanda: --apply --after-id {report['next_after_id']} --limit {report['limit']}")
    if report["seal_disabled"] or report["environment_unavailable"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

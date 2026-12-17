"""Seed demo etiquetado de Comunidad (ver community_demo_seed).

Uso desde data-engine, en el contenedor backend:

    # inventario: no escribe
    python scripts/seed_community_demo.py
    # crea/actualiza perfiles demo_*, tesis [DEMO], comentarios,
    # debate de foro [DEMO], me gusta y seguimientos; idempotente.
    # Re-ejecutarlo tras desplegar siembra el debate demo que faltaba.
    python scripts/seed_community_demo.py --apply
    # deja la comunidad como estaba
    python scripts/seed_community_demo.py --cleanup --apply

El contenido demo no cuenta en los conteos públicos y la UI lo marca
como Demo. No crea cuentas de acceso ni cartera pública.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal
from app.services.community_demo_seed import (
    cleanup_community_demo,
    seed_community_demo,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="escribe (sin esto solo describe la operación)")
    parser.add_argument("--cleanup", action="store_true",
                        help="borra el seed demo en vez de crearlo")
    args = parser.parse_args()

    if not args.apply:
        action = "limpiar" if args.cleanup else "sembrar/actualizar"
        print(json.dumps({
            "dry_run": True,
            "action": action,
            "hint": "repite con --apply para escribir",
        }, ensure_ascii=False))
        return 0

    db = SessionLocal()
    try:
        report = (cleanup_community_demo(db) if args.cleanup
                  else seed_community_demo(db))
    finally:
        db.close()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())

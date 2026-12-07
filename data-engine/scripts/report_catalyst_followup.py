"""Informe SOLO LECTURA: estado de los catalizadores con fecha de las tesis publicadas.

Solo SELECT (``catalyst_followup_report``). Puede correr contra produccion; no escribe.

    python scripts/report_catalyst_followup.py --tenant-id 2
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal  # noqa: E402
from app.services.catalyst_followup_report import catalyst_followup_report  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--status", default="published")
    args = parser.parse_args()
    with SessionLocal() as db:
        db.info["tenant_id"] = args.tenant_id
        print(json.dumps(catalyst_followup_report(db, status=args.status), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

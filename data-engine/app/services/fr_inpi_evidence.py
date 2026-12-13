"""Testigo contable francés por identidad exacta, sin persistir ni alimentar valoraciones.

Desde data-engine: GERARAI_FR_INPI_ENABLED=1 python -m app.services.fr_inpi_evidence 775670417
El SIREN debe validarse de forma independiente; no se infiere a partir de un ticker.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from app.services.connectors.fr_inpi import InpiClient


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("siren", nargs="+", help="SIREN francés de nueve dígitos")
    args = parser.parse_args()
    client = InpiClient()
    complete = True
    for siren in args.siren:
        result = client.latest(siren)
        print(json.dumps({"siren": siren, **asdict(result)}, ensure_ascii=False, default=str))
        if result.status != "reported":
            complete = False
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())

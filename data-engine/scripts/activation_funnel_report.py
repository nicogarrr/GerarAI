"""Informe de ops: embudo de activación derivado de las tablas existentes.

Imprime, agregado y sin identificadores, cuántos tenants alcanzan cada
hito del primer uso (watchlist ≥2, primera transacción, primera tesis,
primera alerta), qué porcentaje del total es y la mediana de horas desde
el alta del tenant hasta cada hito. Solo lee ``tenant_id`` + ``created_at``
de Tenant/WatchItem/Transaction/ThesisVersion/AlertRule; no escribe nada
y no hay endpoint: con una N pequeña este agregado no debe ser visible
para cualquier usuario.

Límite honesto: mide desde el alta del tenant (primer uso real tras la
aprobación), no desde la solicitud de acceso; la espera de la aprobación
manual queda fuera.

Uso (desde data-engine/, con el entorno de la app configurado):

    python scripts/activation_funnel_report.py
    python scripts/activation_funnel_report.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.database import SessionLocal  # noqa: E402
from app.services.activation_funnel import (  # noqa: E402
    build_activation_funnel,
    format_activation_funnel,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="salida JSON agregada (mismos datos, sin identificadores)",
    )
    args = parser.parse_args(argv)

    with SessionLocal() as session:
        funnel = build_activation_funnel(session)

    if args.json:
        print(json.dumps(asdict(funnel), ensure_ascii=False, indent=2))
    else:
        print(format_activation_funnel(funnel))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

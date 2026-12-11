"""Genera ``data-engine/openapi.json`` desde la app FastAPI.

Determinismo: el esquema emitido depende de la version del generador
(FastAPI + Pydantic). Incidente documentado en ``data-engine/pyproject.toml``:
FastAPI 0.165.0 emitia ``contentMediaType`` sin ``"format": "binary"`` y
0.165.2 vuelve a emitirlo; regenerar con otra version borraba esas 3 lineas
y hubo que restaurarlas a mano en 4 PRs. Por eso:

- la version instalada de FastAPI y de Pydantic debe coincidir con el pin
  de ``data-engine/requirements.txt``; el entorno del proyecto se fija
  también en ``uv.lock``.
- ``--check`` regenera en memoria y falla si el fichero commiteado difiere,
  sin escribir nada; este cambio no añade un job de CI;
- la salida es ``json.dumps(..., indent=2, sort_keys=True)``: claves
  ordenadas, mismo conjunto de rutas y dependencias = mismo resultado.

Uso local (desde la raiz del repo)::

    uv run --project data-engine --frozen python data-engine/scripts/export_openapi.py
    uv run --project data-engine --frozen python data-engine/scripts/export_openapi.py --check
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DATA_ENGINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DATA_ENGINE_ROOT))

# Generadores cuyo cambio de version altera el esquema emitido. El pin vive
# en requirements.txt (fuente unica); aqui solo se verifica.
GENERATOR_PINS = ("fastapi", "pydantic")


def pinned_versions() -> dict[str, str]:
    """Lee los pins ``paquete==version`` de requirements.txt."""
    pins: dict[str, str] = {}
    for line in (DATA_ENGINE_ROOT / "requirements.txt").read_text(
        encoding="utf-8"
    ).splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;#]+)", line.strip())
        if match and match.group(1).lower() in GENERATOR_PINS:
            pins[match.group(1).lower()] = match.group(2)
    missing = sorted(set(GENERATOR_PINS) - set(pins))
    if missing:
        raise SystemExit(
            "export_openapi: requirements.txt no pina el generador: "
            + ", ".join(missing)
        )
    return pins


def assert_generator_versions() -> dict[str, str]:
    """Falla si el generador instalado no es el pineado.

    Sin esto, regenerar con un FastAPI/Pydantic local distinto reescribe
    el esquema en silencio (el incidente de las 3 lineas
    ``"format": "binary"``). Las versiones se imprimen para que queden
    en el log de CI como evidencia del entorno que genero el esquema.
    """
    from importlib.metadata import PackageNotFoundError, version

    try:
        installed = {name: version(name) for name in GENERATOR_PINS}
    except PackageNotFoundError as exc:
        raise SystemExit(f"export_openapi: falta la dependencia {exc.name}; usa `uv sync --frozen`.") from exc
    for name, version in installed.items():
        print(f"export_openapi: generador {name}=={version}")
    pins = pinned_versions()
    mismatches = [
        f"{name}: instalado {installed[name]}, pineado {pins[name]}"
        for name in GENERATOR_PINS
        if installed[name] != pins[name]
    ]
    if mismatches:
        raise SystemExit(
            "export_openapi: version del generador distinta del pin "
            "(regenera con `uv sync --frozen`): " + "; ".join(mismatches)
        )
    return installed


def render_openapi() -> str:
    import main

    return json.dumps(main.app.openapi(), indent=2, sort_keys=True)


def main_export(*, check: bool) -> None:
    assert_generator_versions()
    target = DATA_ENGINE_ROOT / "openapi.json"
    rendered = render_openapi()
    if check:
        committed = target.read_text(encoding="utf-8")
        if committed != rendered:
            raise SystemExit(
                "export_openapi --check: data-engine/openapi.json no "
                "coincide con el esquema generado por el generador "
                "pineado. Regenera y commitea: "
                "npm run generate:openapi"
            )
        print(f"OK {target} (coincide con el generador pineado)")
        return
    target.write_text(rendered, encoding="utf-8")
    print(f"Wrote {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Regenera data-engine/openapi.json (o verifica con --check)."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="no escribe: falla si openapi.json difiere del esquema generado",
    )
    args = parser.parse_args()
    main_export(check=args.check)

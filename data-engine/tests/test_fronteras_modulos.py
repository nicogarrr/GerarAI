"""Fronteras entre módulos del motor de datos (idea portada de PanWatch).

El grafo de dependencias entre paquetes de ``app/`` se vigila con AST, sin
importar la aplicación: cada paquete solo puede importar de los paquetes
que su capa permite. Así una importación nueva que rompa la arquitectura
—un proveedor que llama a un servicio, un modelo que llama a la API, un
worker que importa rutas— falla en el test y no en producción.

Capas de hoy (medidas sobre el código, no aspiracionales):

- ``providers`` y ``data`` son hojas: no importan nada de ``app``.
- ``schemas`` solo conoce ``valuation``; ``workflows`` solo ``core`` y
  ``models``; ``workers`` entra por ``services`` sin tocar ``api``.
- ``api`` es la superficie: importa de casi todo menos de las hojas
  (``providers``/``data`` se alcanzan a través de ``services``).
- Deuda conocida con trinquete (ratchet): ``services`` importa de ``api``
  en cuatro ficheros históricos. La lista es exacta: un quinto fichero
  rompe el test, y cuando uno se limpie hay que quitarlo de la lista.
"""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1] / "app"

# Paquetes de app/ que cada paquete puede importar (además del suyo).
PERMITIDOS: dict[str, frozenset[str]] = {
    "api": frozenset(
        {"core", "llm", "models", "schemas", "services", "valuation", "workers", "workflows"}
    ),
    "core": frozenset({"llm", "models", "services"}),
    "data": frozenset(),
    "llm": frozenset({"core", "models", "services"}),
    "models": frozenset({"core", "services"}),
    "providers": frozenset(),
    "schemas": frozenset({"valuation"}),
    "services": frozenset(
        {"core", "data", "llm", "models", "schemas", "seed", "valuation", "workers", "workflows"}
    ),
    "valuation": frozenset({"core", "data", "models", "services"}),
    "workers": frozenset({"core", "llm", "models", "services"}),
    "workflows": frozenset({"core", "models"}),
}

# Ficheros sueltos en la raíz de app/ (seed.py) y su capa.
PERMITIDOS_RAIZ = frozenset({"core", "data", "models", "services"})

# Trinquete: únicos ficheros de services que hoy importan de api.
SERVICES_QUE_IMPORTAN_API = frozenset(
    {
        "services/brain_context_tools.py",
        "services/brain_view_context.py",
        "services/llm_proposal_runner.py",
        "services/paper_trading_service.py",
    }
)


@cache
def _destinos_app(ruta: Path) -> frozenset[str]:
    """Paquetes de app/ importados por un fichero (absolutos y relativos)."""
    relativo = ruta.relative_to(APP_ROOT)
    paquete = list(relativo.parts[:-1])
    arbol = ast.parse(ruta.read_bytes(), filename=str(ruta))
    destinos: set[str] = set()
    for nodo in ast.walk(arbol):
        modulos: list[str] = []
        if isinstance(nodo, ast.Import):
            modulos = [alias.name for alias in nodo.names]
        elif isinstance(nodo, ast.ImportFrom):
            if nodo.level:
                base = paquete[: len(paquete) - (nodo.level - 1)]
                partes = ["app", *base, *(nodo.module.split(".") if nodo.module else [])]
                modulos = [".".join(partes)]
            elif nodo.module:
                modulos = [nodo.module]
        for modulo in modulos:
            partes = modulo.split(".")
            if partes[0] == "app" and len(partes) > 1:
                destinos.add(partes[1])
    return frozenset(destinos)


def _violaciones() -> list[str]:
    violaciones: list[str] = []
    for ruta in sorted(APP_ROOT.rglob("*.py")):
        relativo = ruta.relative_to(APP_ROOT)
        if len(relativo.parts) == 1:
            origen, permitidos = "(raíz)", PERMITIDOS_RAIZ
        else:
            origen = relativo.parts[0]
            permitidos = PERMITIDOS.get(origen, frozenset())
        for destino in sorted(_destinos_app(ruta)):
            if destino == origen or destino in permitidos:
                continue
            if destino == "api" and relativo.as_posix() in SERVICES_QUE_IMPORTAN_API:
                continue
            violaciones.append(f"{relativo.as_posix()}: {origen} -> {destino} no permitido")
    return violaciones


def test_fronteras_entre_modulos() -> None:
    violaciones = _violaciones()
    assert not violaciones, "Fronteras rotas:\n" + "\n".join(violaciones)


def test_trinquete_services_api_no_crece_ni_sobra() -> None:
    """La deuda services->api es exactamente la lista: ni más ni menos."""
    actuales = {
        ruta.relative_to(APP_ROOT).as_posix()
        for ruta in sorted((APP_ROOT / "services").rglob("*.py"))
        if "api" in _destinos_app(ruta)
    }
    assert actuales == SERVICES_QUE_IMPORTAN_API, (
        "Actualiza SERVICES_QUE_IMPORTAN_API solo al limpiar deuda, nunca para "
        f"añadir importaciones nuevas. Actuales: {sorted(actuales)}"
    )


def test_todo_paquete_tiene_capa_declarada() -> None:
    # core y data son paquetes namespace (sin __init__.py): paquete es todo
    # directorio con módulos Python, no solo los que llevan __init__.
    paquetes = {
        ruta.name
        for ruta in APP_ROOT.iterdir()
        if ruta.is_dir() and any(ruta.glob("*.py"))
    }
    assert paquetes == set(PERMITIDOS), (
        "Paquete nuevo sin capa en PERMITIDOS o capa sin paquete: "
        f"{sorted(paquetes ^ set(PERMITIDOS))}"
    )

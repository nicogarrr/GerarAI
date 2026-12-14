"""Guarda de licencias OSS: lo rechazado en la evaluacion no entra por la puerta de atras.

La evaluacion vive en docs/ia-finanzas-open-source.md (2026-12-14): agentes
financieros, RAG y evals open source contra el criterio del repo (AGPL-3.0,
multitenant, EUR0; la licencia del codigo no cubre datos ni pesos). Este test
no juzga licencias nuevas: fija que los paquetes rechazados por licencia o
por contradiccion no aparezcan como dependencia, y que ningun modelo por
defecto sea un reranker jina (CC-BY-NC-4.0, no comercial).

Quitar un nombre de BANNED exige actualizar el documento con la licencia
releida de la version exacta que se pretenda instalar.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
DOC = REPO / "docs" / "ia-finanzas-open-source.md"
CONFIG = ROOT / "app" / "core" / "config.py"

# nombre normalizado -> motivo (detalle en el documento)
BANNED = {
    "vectorbt": "Apache-2.0 + Commons Clause: prohibe vender el servicio derivado",
    "finrobot": "LICENSE Apache-2.0 pero setup.py declara MIT; marca y datos FMP",
    "autogen": "archivado; codigo MIT y docs CC-BY-4.0, sucesor ya integrado",
    "pyautogen": "archivado; codigo MIT y docs CC-BY-4.0, sucesor ya integrado",
    "tradingagents-cn": "capa de aplicacion propietaria sobre nucleo Apache-2.0",
}

# Lo que el documento afirma que ya esta integrado: si deja de estar, el
# documento miente y hay que reevaluar, no solo borrar la fila.
ALREADY_INTEGRATED = ("llama-index-core", "langgraph", "qdrant-client", "edgartools")


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_name(spec: str) -> str:
    match = re.match(r"\s*([A-Za-z0-9_.-]+)", spec)
    return _normalize(match.group(1)) if match else ""


def _declared_packages() -> set[str]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject.get("project", {})
    specs = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        specs.extend(extra)
    packages = {_requirement_name(spec) for spec in specs}
    for raw in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            packages.add(_requirement_name(line))
    return {name for name in packages if name}


def test_paquetes_rechazados_por_licencia_no_son_dependencia():
    declared = _declared_packages()
    present = {name: BANNED[name] for name in BANNED if name in declared}
    assert not present, (
        f"dependencias rechazadas en docs/ia-finanzas-open-source.md: {present}. "
        "Si la licencia cambio, actualiza el documento y esta lista en la misma PR."
    )


def test_lo_ya_integrado_sigue_declarado():
    declared = _declared_packages()
    missing = [name for name in ALREADY_INTEGRATED if name not in declared]
    assert not missing, f"el documento los da por integrados y ya no estan: {missing}"


def test_ningun_modelo_por_defecto_es_jina_no_comercial():
    source = CONFIG.read_text(encoding="utf-8")
    defaults = re.findall(
        r"^\s*\w*(?:reranker|dense)_model\w*\s*:\s*str\s*=\s*\"([^\"]*)\"",
        source,
        flags=re.MULTILINE,
    )
    assert defaults, "sin defaults de modelo que comprobar: la guarda quedo vacia"
    offenders = [value for value in defaults if "jina" in value.lower()]
    assert not offenders, f"reranker jina CC-BY-NC-4.0 como default: {offenders}"


def test_el_documento_explica_cada_rechazo():
    text = DOC.read_text(encoding="utf-8").lower()
    for name in BANNED:
        assert name.split("-")[0] in text, f"{name} rechazado sin fila en el documento"
    for term in ("commons clause", "cc-by-nc", "multitenant"):
        assert term in text, f"falta el criterio {term!r} en el documento"

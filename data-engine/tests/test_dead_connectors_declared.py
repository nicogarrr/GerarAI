"""Conectores muertos declarados: la lista es exacta y decreciente.

Un conector sin importadores en ``app/`` es un silo silencioso si no está
declarado en ``DEAD_CONNECTORS`` con motivo; y si se cablea, hay que
retirarlo de la declaración (y de KNOWN_GAPS) o este test rompe.
"""

import re
from pathlib import Path

from app.providers.wiring_registry import DEAD_CONNECTORS, KNOWN_GAPS

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "data-engine" / "app"
CONNECTORS = APP / "services" / "connectors"

# Alpha Vantage tiene un importador (cuota en salud) pero ningún
# consumidor de datos; Marketstack ni siquiera tiene fichero.
_SPECIAL = {"alpha_vantage", "marketstack"}


def _importers(module: str) -> list[str]:
    pattern = re.compile(
        rf"(?:from|import)\s+app\.services\.connectors\.{module}\b"
        rf"|from\s+app\.services\.connectors\s+import\s+[^\n]*\b{module}\b"
        rf"|from\s+\.{module}\s+import\b"
    )
    hits = []
    for path in APP.rglob("*.py"):
        if path == CONNECTORS / f"{module}.py":
            continue
        if pattern.search(path.read_text(encoding="utf-8", errors="ignore")):
            hits.append(str(path.relative_to(REPO)))
    return hits


def test_muertos_declarados_sin_importadores_en_app():
    for module, reason in DEAD_CONNECTORS.items():
        assert reason.strip(), module
        if module in _SPECIAL:
            continue
        assert (CONNECTORS / f"{module}.py").is_file(), module
        assert _importers(module) == [], (
            f"{module} ya tiene importadores: cableado, retirarlo de "
            "DEAD_CONNECTORS y de KNOWN_GAPS"
        )


def test_todo_muerto_esta_en_known_gaps():
    for module in DEAD_CONNECTORS:
        assert module in KNOWN_GAPS, module


def test_cnmv_generico_no_esta_muerto():
    # Lo usan OIR y resultados CNMV: declararlo muerto seria falso.
    assert "cnmv" not in DEAD_CONNECTORS
    assert _importers("cnmv"), "cnmv deberia tener importadores en app/"

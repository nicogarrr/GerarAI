"""Suelo de filelock en el lock.

filelock entra transitiva (torch, huggingface-hub, httpxthrottlecache).
4.2.4 arrastra 30 avisos; OSV no reporta ninguno a partir de 4.3.0.
Sin la constraint, `uv lock` incremental conserva el pin vulnerable.
"""

import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import sync_requirements as sr  # noqa: E402

FILELOCK_FLOOR = "filelock>=4.3.0"


def _lock() -> dict:
    return tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".")[:3])


def test_pyproject_declara_suelo_de_filelock():
    constraints = _pyproject()["tool"]["uv"]["constraint-dependencies"]
    assert FILELOCK_FLOOR in constraints


def test_lock_filelock_cumple_el_suelo():
    lock = _lock()
    pkg = next(p for p in lock["package"] if sr.norm(p["name"]) == "filelock")
    assert _version_tuple(pkg["version"]) >= (4, 3, 0), pkg["version"]
    constraints = {
        sr.norm(c["name"]): c["specifier"]
        for c in lock["manifest"]["constraints"]
    }
    assert constraints["filelock"] == ">=4.3.0"

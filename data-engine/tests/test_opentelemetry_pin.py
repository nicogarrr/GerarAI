"""El pin de opentelemetry tiene que llegar a la imagen prod (A1).

La imagen prod instala con ``pip -r requirements.txt``, SIN el lock. Hasta
A1, ``opentelemetry-api`` iba como ``>=1.45.2,!=1.46.0`` (sin techo) y
``opentelemetry-sdk``/``opentelemetry-exporter-otlp-proto-http`` no eran
dependencias directas: entraban transitivas via langfuse y pip hubiera
instalado la ultima version publicada, no la 1.46.1 del lock. La 1.46.0 ya
rompio fastapi una vez (TypeError en cada peticion).

Este test exige:
1. techo ``<1.47`` en el spec de opentelemetry-api (pyproject y
   requirements.txt, via la paridad que ya garantiza sync_requirements.py);
2. sdk y exporter OTLP HTTP pineados exactos en requirements.txt;
3. esos pins iguales a la version que resuelve uv.lock (al re-locar hay que
   subirlos a la par: el test es el recordatorio).
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
PINNED = ("opentelemetry-sdk", "opentelemetry-exporter-otlp-proto-http")


def _deps() -> dict[str, Requirement]:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    return {Requirement(d).name: Requirement(d) for d in pyproject["project"]["dependencies"]}


def _requirements() -> dict[str, Requirement]:
    out: dict[str, Requirement] = {}
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        req = Requirement(line)
        out[req.name] = req
    return out


def _lock_versions() -> dict[str, str]:
    text = (ROOT / "uv.lock").read_text()
    return dict(re.findall(r'\[\[package\]\]\nname = "([^"]+)"\nversion = "([^"]+)"', text))


def test_api_tiene_techo_en_pyproject_y_requirements():
    for source in (_deps(), _requirements()):
        spec: SpecifierSet = source["opentelemetry-api"].specifier
        techos = [Version(s.version) for s in spec if s.operator == "<"]
        assert techos, f"opentelemetry-api sin techo en {spec}"
        assert min(techos) <= Version("1.47"), f"techo demasiado laxo: {spec}"
        assert "!=1.46.0" in str(spec), "la exclusion de la 1.46.0 rota se perdio"


def test_sdk_y_exporter_pineados_en_requirements():
    reqs = _requirements()
    for name in PINNED:
        spec = reqs[name].specifier
        pins = [s for s in spec if s.operator == "=="]
        assert len(pins) == 1, f"{name} tiene que ir con pin exacto, no {spec}"


def test_los_pins_son_los_del_lock():
    reqs = _requirements()
    lock = _lock_versions()
    for name in PINNED:
        pin = next(s.version for s in reqs[name].specifier if s.operator == "==")
        assert pin == lock[name], (
            f"{name}: requirements pinnea {pin} pero el lock resuelve {lock[name]}; sube el pin al re-locar"
        )
    api_lock = Version(lock["opentelemetry-api"])
    assert api_lock in _deps()["opentelemetry-api"].specifier, (
        f"el lock resuelve opentelemetry-api {api_lock}, fuera del rango declarado"
    )

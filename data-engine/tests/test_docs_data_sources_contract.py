"""Guardia docs/contrato de /api/health/data-sources.

Tras el endurecimiento (anonimo = solo overall_status; el detalle exige
token de ops o identidad firmada), docs/api.md seguia describiendo la
respuesta publica completa (fuentes, latencias, cuota). Si la doc vuelve
a anunciar el detalle como publico, este test lo grita.
"""

from __future__ import annotations

import re
from pathlib import Path

API_MD = Path(__file__).resolve().parents[2] / "docs" / "api.md"


def _section() -> str:
    text = API_MD.read_text(encoding="utf-8")
    match = re.search(r"#### `GET /api/health/data-sources`(?P<body>.*?)(?=\n#### |\n### |\Z)", text, re.S)
    assert match, "docs/api.md perdio la seccion de /api/health/data-sources"
    return match.group("body")


def test_la_seccion_anuncia_el_contrato_endurecido():
    body = _section()
    assert "overall_status" in body
    assert "X-Data-Sources-Token" in body


def test_el_ejemplo_anonimo_no_expone_el_detalle():
    body = _section()
    # El ejemplo anonimo es solo el estado agregado: nada de vendors,
    # latencias ni cuota (eso es recon para un atacante).
    assert '"sources"' not in body
    assert "response_time_ms" not in body
    assert '"quota"' not in body

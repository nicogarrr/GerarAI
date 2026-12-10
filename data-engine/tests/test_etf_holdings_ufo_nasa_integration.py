"""Integracion viva: los CSV oficiales de UFO (Procure) y NASA (Tema) parsean.

Mismo criterio que el test de SMH: las fixtures unitarias son sinteticas;
aqui se descarga el fichero que el propio emisor publica hoy (enlace
descubierto en la pagina oficial del fondo, igual que hace el refresco) y se
fijan las invariantes: fecha de corte valida, numero minimo de posiciones y
suma de pesos creible.

Marcado `network` y skip salvo GERARAI_NETWORK_TESTS=1.
"""

import os
import re
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest

from app.services.etf_holdings import MIN_ROWS, SOURCES, parse_procure, parse_tema

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not os.environ.get("GERARAI_NETWORK_TESTS"),
        reason="integracion viva: GERARAI_NETWORK_TESTS=1 para descargar los CSV oficiales",
    ),
]

_HEADERS = {"User-Agent": "Mozilla/5.0"}


def _fetch_official_csv(etf: str) -> str:
    src = SOURCES[etf]
    with httpx.Client(timeout=30, follow_redirects=True, headers=_HEADERS) as http:
        page = http.get(src.page).text
        links = sorted(set(re.findall(src.link_re, page)))
        assert links, f"{etf}: la pagina oficial ya no enlaza ningun CSV de holdings"
        resp = http.get(links[-1])
        resp.raise_for_status()
        return resp.content.decode("utf-8-sig")


# Umbrales POR ETF (auditor #7376). Reales medidos el 10-dic-2026: UFO 41 filas
# y suma 84,83; NASA suma 50,92 (solo EEUU con CUSIP). Un CSV de UFO cortado a
# un cuarto (~10 filas) cae bajo ambos; el suelo de NASA deja margen al mover.
_BANDS = {"UFO": (30, Decimal("75")), "NASA": (15, Decimal("40"))}


def _check(etf: str, parse, text: str) -> None:
    as_of, rows = parse(text)
    assert as_of is not None
    assert as_of <= date.today()
    assert as_of >= date.today() - timedelta(days=14), f"{etf}: fichero de {as_of}, demasiado viejo"
    min_rows, min_total = _BANDS[etf]
    assert len({t for t, _ in rows}) >= max(MIN_ROWS, min_rows)
    total = sum((w for _, w in rows), Decimal("0"))
    assert min_total <= total <= Decimal("101")


def test_ufo_csv_oficial_parsea():
    _check("UFO", parse_procure, _fetch_official_csv("UFO"))


def test_nasa_csv_oficial_parsea():
    _check("NASA", parse_tema, _fetch_official_csv("NASA"))

"""Integracion viva: el xlsx oficial de SMH (VanEck US) parsea y suma bien.

Nota del auditor en #7347: la suma 99,91 % del fichero real solo constaba en
un docstring (la fixture unitaria es 3 reales + relleno). Este test descarga
el fichero oficial y fija la invariante real: fecha de corte, numero minimo
de posiciones, suma de pesos creible y NVDA (mayor posicion historica).

Marcado `network` y skip salvo GERARAI_NETWORK_TESTS=1: la suite rapida y CI
no dependen de la disponibilidad de vaneck.com.
"""

import os
from decimal import Decimal

import httpx
import pytest

from app.services.etf_holdings import SOURCES, parse_vaneck_us

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        not os.environ.get("GERARAI_NETWORK_TESTS"),
        reason="integracion viva: GERARAI_NETWORK_TESTS=1 para descargar el xlsx oficial",
    ),
]


def test_smh_xlsx_oficial_suma_y_parsea():
    src = SOURCES["SMH"]
    assert src.direct_url is not None
    resp = httpx.get(src.direct_url, timeout=30, follow_redirects=True)
    resp.raise_for_status()
    as_of, rows = parse_vaneck_us(resp.content)
    assert as_of is not None
    assert len(rows) >= 20
    total = sum((w for _, w in rows), Decimal("0"))
    # El fichero real del 12/08/2026 sumaba 99,91 %; la banda admite cash y
    # redondeos, pero detecta un parseo roto (mitad de filas, columnas mal).
    assert Decimal("95") <= total <= Decimal("101")
    tickers = {t for t, _ in rows}
    assert "NVDA" in tickers

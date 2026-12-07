"""Mapa declarado ticker -> CIK historico (XOM). Sin red."""

from __future__ import annotations

import re

from app.services.cik_predecessors import PREDECESSOR_CIKS, predecessor_cik


def test_xom_resuelve_al_cik_antiguo_con_fuente_y_fecha():
    declared = predecessor_cik("xom")
    assert declared is not None
    assert declared.cik == "0000034088" and declared.name == "EXXON MOBIL CORP"
    assert declared.source_url == "https://data.sec.gov/submissions/CIK0000034088.json"
    assert declared.verified_on == "2026-12-07"


def test_ticker_no_declarado_no_se_adivina():
    assert predecessor_cik("AAPL") is None
    assert predecessor_cik("") is None
    assert predecessor_cik(None) is None


def test_cada_entrada_lleva_cik_de_10_digitos_fuente_sec_y_fecha_iso():
    assert PREDECESSOR_CIKS
    for ticker, entry in PREDECESSOR_CIKS.items():
        assert ticker == ticker.upper()
        assert re.fullmatch(r"\d{10}", entry.cik)
        assert entry.source_url == f"https://data.sec.gov/submissions/CIK{entry.cik}.json"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry.verified_on) and entry.note

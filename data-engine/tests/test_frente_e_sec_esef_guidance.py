"""Frente E: universo amplio SEC/ESEF + guidance desde filings con cita/fecha.

Tres huecos generales que dejaban fuera a emisores reales:
- La guía en español/europeo de los filings ESEF/CNMV («entre 1.000 y 1.100
  millones de euros para el ejercicio 2027») no extraía nada: el extractor
  solo entendía moneda delante y escala inglesa.
- El historial de guía solo miraba 8-K punto 2.02 anexo EX-99.1: los emisores
  privados extranjeros (20-F/40-F) publican resultados en 6-K EX-99.x y la
  guía puede ir en el EX-99.2.
- El snapshot ESEF local solo resolvía sufijos .MC/.AS; cualquier otro país
  ESEF (.DE, .PA…) quedaba fuera aunque el manifest lo tuviera reviewed.

Textos sintéticos con el formato literal de esos filings; sin red ni BD.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from app.services.company_guidance import extract_guidance
from app.services.connectors import esef as esef_connector
from app.services.guidance_backfill import earnings_8ks, ex99_urls, ex991_url

PUB = date(2026, 11, 1)


def _by_key(text, published=PUB):
    return {g.input_key: g for g in extract_guidance(text, published=published)}


# --- guidance ESEF en español ----------------------------------------------


def test_guia_esef_ingresos_entre_millones_de_euros():
    got = _by_key(
        "La compañía espera unos ingresos de entre 1.000 y 1.100 millones de euros "
        "para el ejercicio 2027."
    )
    g = got["guidance.revenue.fy2027"]
    assert (g.low, g.base, g.high, g.currency) == (
        Decimal("1000000000"), Decimal("1050000000"), Decimal("1100000000"), "EUR")
    assert "1.000 y 1.100 millones de euros" in g.quote
    assert g.period_read == "explicito"


def test_guia_esef_ebitda_ajustado_y_beneficio_neto_semestre():
    got = _by_key(
        "La sociedad prevé un EBITDA ajustado de 450 a 480 millones de euros en el "
        "ejercicio 2027. Además anticipa un beneficio neto de aproximadamente 2,5 "
        "mil millones de euros en el segundo semestre de 2027."
    )
    ebitda = got["guidance.adjusted_ebitda.fy2027"]
    assert (ebitda.low, ebitda.high) == (Decimal("450000000"), Decimal("480000000"))
    neto = got["guidance.net_income.h2_2027"]
    assert neto.base == Decimal("2500000000.0") and neto.low is None


def test_guia_esef_bpa_sin_escala_y_capex_en_la_misma_frase():
    got = _by_key(
        "La compañía espera un beneficio por acción de entre 1,20 y 1,30 euros "
        "para el ejercicio 2027."
    )
    eps = got["guidance.eps.fy2027"]
    assert (eps.low, eps.high, eps.currency) == (Decimal("1.20"), Decimal("1.30"), "EUR")
    got = _by_key(
        "La compañía espera unos ingresos de entre 1.000 y 1.100 millones de euros "
        "y unas inversiones de capital de aproximadamente 200 millones de euros "
        "para el ejercicio 2027."
    )
    assert got["guidance.capex.fy2027"].base == Decimal("200000000")
    assert got["guidance.revenue.fy2027"].high == Decimal("1100000000")


def test_guia_europea_en_ingles_moneda_detras():
    got = _by_key("We expect full year 2027 revenue of 1.0 to 1.1 billion euros.")
    g = got["guidance.revenue.fy2027"]
    assert (g.low, g.high, g.currency) == (
        Decimal("1000000000.0"), Decimal("1100000000.0"), "EUR")


def test_resultado_pasado_o_cifra_sin_escala_no_es_guia_esef():
    # Resultado ya publicado, no previsión.
    assert extract_guidance(
        "Los ingresos alcanzaron 1.000 millones de euros en el ejercicio 2025.",
        published=date(2026, 3, 1)) == []
    # Sin escala declarada no se adivina la magnitud (salvo BPA).
    assert extract_guidance(
        "La compañía espera unos ingresos de 5 euros para el ejercicio 2027.",
        published=PUB) == []
    # Periodo pasado con palabra de previsión: tampoco.
    assert extract_guidance(
        "La compañía esperaba unos ingresos de entre 900 y 950 millones de euros "
        "para el ejercicio 2025.", published=PUB) == []


def test_rango_sec_sigue_ganando_a_la_cifra_unica_interior():
    got = _by_key(
        "On track to achieve full year 2026 revenue guidance of $150.0 million "
        "to $200.0 million.", published=date(2026, 8, 10))
    g = got["guidance.revenue.fy2026"]
    assert (g.low, g.high) == (Decimal("150000000.0"), Decimal("200000000.0"))


# --- historial SEC: 6-K y EX-99.x -------------------------------------------


def test_historial_incluye_6k_extranjero_y_excluye_8k_sin_resultados():
    sub = {"filings": {"recent": {
        "accessionNumber": ["a1", "a2", "a3", "a4", "a5"],
        "filingDate": ["2026-02-01", "2026-03-01", "2026-04-01", "2026-05-01", "2026-06-01"],
        "form": ["8-K", "6-K", "8-K", "10-Q", "6-K/A"],
        "items": ["2.02", "", "7.01", "", ""],
    }}}
    rows = earnings_8ks(sub, since=date(2026, 1, 1))
    assert [(r["accession"], r["form"]) for r in rows] == [
        ("a1", "8-K"), ("a2", "6-K"), ("a5", "6-K/A")]


def test_anexos_ex99_ordenados_y_con_tope():
    index = (
        '<a href="/Archives/edgar/data/1/ex992.htm">x</a></td><td scope="row">EX-99.2</td>'
        '<a href="/Archives/edgar/data/1/ex991.htm">x</a></td><td scope="row">EX-99.1</td>'
        '<a href="/Archives/edgar/data/1/ex994.htm">x</a></td><td scope="row">EX-99.4</td>'
        '<a href="/Archives/edgar/data/1/ex993.htm">x</a></td><td scope="row">EX-99.3</td>'
    )
    assert ex99_urls(index) == [
        "https://www.sec.gov/Archives/edgar/data/1/ex991.htm",
        "https://www.sec.gov/Archives/edgar/data/1/ex992.htm",
        "https://www.sec.gov/Archives/edgar/data/1/ex993.htm",
    ]
    assert ex991_url(index).endswith("ex991.htm")
    assert ex99_urls("<p>sin anexos</p>") == []


# --- snapshot ESEF: sufijo de bolsa general, único o nada -------------------


def _snapshot_dir(tmp_path, issuers):
    (tmp_path / "snapshots").mkdir()
    for lei, info in issuers.items():
        (tmp_path / "snapshots" / f"{lei}.json").write_text(
            json.dumps({"ticker": info["ticker"], "lei": lei}))
    (tmp_path / "manifest.json").write_text(json.dumps({"issuers": issuers}))
    return tmp_path


def test_snapshot_esef_cualquier_sufijo_si_es_unico(tmp_path, monkeypatch):
    base = _snapshot_dir(tmp_path, {
        "LEI1": {"ticker": "SAP"},
        "LEI2": {"ticker": "ASML"},
    })
    monkeypatch.setattr(esef_connector, "_esef_snapshot_base", lambda: base)
    assert esef_connector.read_esef_snapshot("SAP.DE")["lei"] == "LEI1"
    assert esef_connector.read_esef_snapshot("ASML.AS")["lei"] == "LEI2"
    assert esef_connector.read_esef_snapshot("SAP")["lei"] == "LEI1"
    assert esef_connector.read_esef_snapshot("XXXX.DE") is None


def test_snapshot_esef_ambiguo_no_adivina(tmp_path, monkeypatch):
    base = _snapshot_dir(tmp_path, {
        "LEI1": {"ticker": "ABC"},
        "LEI2": {"ticker": "ABC.DE"},
    })
    monkeypatch.setattr(esef_connector, "_esef_snapshot_base", lambda: base)
    # Exacto gana; la base ambigua (ABC.PA) no se atribuye a ningún emisor.
    assert esef_connector.read_esef_snapshot("ABC.DE")["lei"] == "LEI2"
    assert esef_connector.read_esef_snapshot("ABC.PA") is None

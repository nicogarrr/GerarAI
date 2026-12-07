"""Item 1 y ejecutivos del 10-K en texto literal, con huecos declarados. Sin red."""

from __future__ import annotations

import json

import pytest

from app.services import annual_report_text as art
from app.services.annual_report_text import (
    MIN_EXECUTIVES,
    extract_annual_report_text,
    extract_executives,
)

BODY = "We design and sell widgets for industrial customers. " * 150  # > 5.000 caracteres
EXEC_TABLE = (
    "<p>Information about our Executive Officers</p><table>"
    "<tr><td>Jane Q. Doe</td><td>54</td><td>Chief Executive Officer</td></tr>"
    "<tr><td>John Smith</td><td>49</td><td>Chief Financial Officer</td></tr>"
    "<tr><td>Mary O'Neil</td><td>61</td><td>Senior Vice President, General Counsel</td></tr>"
    "</table>"
)


def _doc(*, business=True, execs=EXEC_TABLE, index=True) -> str:
    toc = "<p>Item 1. Business</p><p>Item 1A. Risk Factors</p>" if index else ""
    biz = f"<p>Item 1. Business</p><p>{BODY}</p><p>Item 1A. Risk Factors</p>" if business else ""
    return f"<html><body>{toc}{biz}{execs}<p>Item 2. Properties</p></body></html>"


def _get(doc: str, *, form="10-K", cik="0000012345"):
    sub = {
        "filings": {
            "recent": {
                "form": ["8-K", form],
                "accessionNumber": ["0000012345-26-000001", "0000012345-26-000007"],
                "primaryDocument": ["x.htm", "main.htm"],
                "filingDate": ["2026-03-01", "2026-02-20"],
            }
        }
    }

    def get_text(url: str) -> str:
        if url.endswith(f"CIK{cik}.json"):
            return json.dumps(sub)
        assert url == "https://www.sec.gov/Archives/edgar/data/12345/000001234526000007/main.htm", url
        return doc

    return get_text


def test_devuelve_item1_y_ejecutivos_literales_con_procedencia():
    out = extract_annual_report_text(12345, _get(_doc()))
    assert out.gaps == () and out.form == "10-K" and out.filed == "2026-02-20"
    assert out.source_url.endswith("/000001234526000007/main.htm")
    assert out.accession == "0000012345-26-000007"
    assert out.business.strip().startswith("We design and sell widgets")
    assert out.business_truncated is False
    assert [(e.name, e.age, e.title) for e in out.executives] == [
        ("Jane Q. Doe", 54, "Chief Executive Officer"),
        ("John Smith", 49, "Chief Financial Officer"),
        ("Mary O'Neil", 61, "Senior Vice President, General Counsel"),
    ]


def test_sin_item1_declara_hueco_y_no_inventa():
    out = extract_annual_report_text(12345, _get(_doc(business=False)))
    assert out.business is None and "item1_no_localizado" in out.gaps


def test_sin_tabla_de_ejecutivos_declara_hueco():
    out = extract_annual_report_text(12345, _get(_doc(execs="")))
    assert out.executives == () and "ejecutivos_no_localizados_en_el_10k" in out.gaps
    assert out.business is not None


def test_sin_10k_bajo_el_cik_declara_hueco():
    def get_text(url: str) -> str:
        return json.dumps({"filings": {"recent": {"form": ["8-K"]}}})

    out = extract_annual_report_text(12345, get_text)
    assert out.gaps == ("sin_10k_bajo_este_cik",) and out.source_url is None


def test_item1_largo_se_recorta_y_lo_dice():
    long_body = "<p>" + "Widgets are great. " * 8000 + "</p>"
    doc = f"<html><p>Item 1. Business</p>{long_body}<p>Item 1A. Risk Factors</p></html>"
    out = extract_annual_report_text(12345, _get(doc))
    assert out.business_truncated is True and len(out.business) == art.MAX_SECTION_CHARS


def test_edad_fuera_de_rango_no_es_fila():
    # 12 (pagina del indice) y 95 no son edades de directivos.
    table = EXEC_TABLE.replace(">54<", ">12<").replace(">61<", ">95<")
    assert extract_executives(_text(table)) == ()


def test_cargo_sin_palabra_de_cargo_no_es_fila():
    table = EXEC_TABLE.replace("Chief Executive Officer", "Risk Factors and Other Matters")
    rows = extract_executives(_text(table))
    assert rows == ()  # quedan 2 validas < MIN_EXECUTIVES


def test_menos_de_tres_filas_es_hueco_no_lista_parcial():
    two = EXEC_TABLE.replace(
        "<tr><td>Mary O'Neil</td><td>61</td><td>Senior Vice President, General Counsel</td></tr>", ""
    )
    assert MIN_EXECUTIVES == 3 and extract_executives(_text(two)) == ()


def test_no_lee_filas_de_despues_del_siguiente_item():
    after = "<p>Item 3. Legal Proceedings</p><table><tr><td>Zed Zee</td><td>50</td><td>Chief Legal Officer</td></tr></table>"
    rows = extract_executives(_text(EXEC_TABLE + after))
    assert "Zed Zee" not in [e.name for e in rows] and len(rows) == 3


def test_elige_la_tabla_con_mas_filas_validas():
    toc = "<p>Information about our Executive Officers</p><p>Jane Q. Doe 54 Chief Executive Officer</p>"
    rows = extract_executives(_text(toc + EXEC_TABLE))
    assert len(rows) == 3


def test_las_peticiones_por_defecto_pasan_por_el_pacer_sec(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(art.sec_pacing.pacer, "wait_sync", lambda: calls.append("wait"))
    monkeypatch.setattr(art, "_fetch_bytes", lambda url: calls.append("get") or b"hola")
    assert art._paced_get_text("https://www.sec.gov/x") == "hola"
    assert calls == ["wait", "get"]


@pytest.mark.parametrize("form", ["10-K", "20-F"])
def test_acepta_10k_y_20f(form):
    out = extract_annual_report_text(12345, _get(_doc(), form=form))
    assert out.form == form


def _text(html: str) -> str:
    from app.services.business_affinity import plain_text

    return plain_text(html)


def test_una_mencion_posterior_con_menos_filas_no_pisa_la_tabla_buena():
    mention = "<p>Item 9. x</p><p>Information about our Executive Officers</p><p>Jane Q. Doe 54 Chief Executive Officer</p>"
    rows = extract_executives(_text(EXEC_TABLE + mention))
    assert len(rows) == 3

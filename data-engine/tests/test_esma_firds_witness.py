"""ESMA FIRDS: testigo de identidad ISIN/MIC/venue, sin red.

Fixtures con la estructura real de los ficheros (índice Solr con MD5,
ZIP con XML ISO 20022 auth.017 full / auth.036 delta, namespaces
versionados) y valores de listados reales del mapa revisado. El flag
apagado no toca la red; lo malformado falla cerrado; una discrepancia
se marca «en revisión» y el mapa no se corrige en silencio.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from app.services import firds_identity_witness as witness
from app.services.connectors import esma_firds as firds
from app.services.connectors.esma_firds import (
    FirdsClient,
    FirdsDisabled,
    FirdsError,
    FirdsRecord,
    FirdsSnapshot,
    parse_file_index,
    parse_firds_zip,
    select_files,
    valid_isin,
)

SAN = "ES0113900J37"
ITX = "ES0148396007"
ASML = "NL0010273215"
KERRY = "IE0004906560"
ASML_LEI = "724500Y6DUVHQD6OXN27"


def _record_xml(isin: str, mic: str, *, lei: str = "5493006KMX84FGWLAW63",
                cfi: str = "ESVUFR", termination: str | None = None) -> str:
    term = f"<TermntnDt>{termination}</TermntnDt>" if termination else ""
    return (
        "<RefData>"
        f"<FinInstrmGnlAttrbts><Id>{isin}</Id><FullNm>EMISOR SA</FullNm>"
        f"<ShrtNm>EMISOR</ShrtNm><ClssfctnTp>{cfi}</ClssfctnTp><NtnlCcy>EUR</NtnlCcy>"
        "</FinInstrmGnlAttrbts>"
        f"<Issr>{lei}</Issr>"
        f"<TradgVnRltdAttrbts><Id>{mic}</Id><FrstTradDt>2000-01-03</FrstTradDt>{term}"
        "</TradgVnRltdAttrbts>"
        f"<TechAttrbts><RlvntTradgVn>{mic}</RlvntTradgVn></TechAttrbts>"
        "</RefData>"
    )


def _zip_bytes(xml: str, name: str = "FULINS_E_20261205_01of01.xml") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, xml)
    return buffer.getvalue()


def _full_xml(records: str, *, as_of: str = "2026-12-05") -> str:
    return (
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:auth.017.001.02">'
        "<FinInstrmRptgRefDataRpt>"
        f"<RptHdr><RptgPrd><Dt>{as_of}</Dt></RptgPrd></RptHdr>"
        f"{records}</FinInstrmRptgRefDataRpt></Document>"
    )


def _index_doc(name: str, data: bytes) -> dict:
    return {
        "file_name": name,
        "file_type": name.split("_", 1)[0],
        "publication_date": "2026-12-05T00:00:00Z",
        "download_link": f"https://firds.esma.europa.eu/firds/{name}",
        "checksum": hashlib.md5(data).hexdigest(),
    }


def test_isin_digito_de_control() -> None:
    assert valid_isin(SAN) and valid_isin(ASML) and valid_isin(KERRY)
    assert not valid_isin("ES0113900J38")  # dígito cambiado
    assert not valid_isin("SAN.MC") and not valid_isin("")


def test_flag_apagado_por_defecto_y_sin_red(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("GERARAI_ESMA_FIRDS_ENABLED", raising=False)
    assert firds.firds_enabled({}) is False
    assert firds.firds_enabled({"GERARAI_ESMA_FIRDS_ENABLED": "1"}) is True

    def opener(url: str) -> bytes:  # pragma: no cover - no debe llamarse
        raise AssertionError("no debe tocar la red con el flag apagado")

    with pytest.raises(FirdsDisabled):
        FirdsClient(opener=opener).sync([SAN], cache_dir=tmp_path)


def test_parse_full_solo_isin_pedidos_con_procedencia() -> None:
    xml = _full_xml(_record_xml(SAN, "XMAD") + _record_xml(ITX, "XMAD"))
    records, as_of = parse_firds_zip(_zip_bytes(xml), wanted_isins=frozenset({SAN}))
    assert as_of == "2026-12-05"
    assert [(r.isin, r.mic, r.kind, r.cfi) for r in records] == [(SAN, "XMAD", "full", "ESVUFR")]


def test_parse_delta_cancelacion_y_terminacion() -> None:
    delta = (
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:auth.036.001.03">'
        "<FinInstrmRptgRefDataDltaRpt>"
        "<RptHdr><RptgPrd><Dt>2026-12-07</Dt></RptgPrd></RptHdr>"
        f"<FinInstrm><CancRcrd>{_record_xml(SAN, 'XETR')[len('<RefData>'):-len('</RefData>')]}</CancRcrd></FinInstrm>"
        "</FinInstrmRptgRefDataDltaRpt></Document>"
    )
    records, as_of = parse_firds_zip(
        _zip_bytes(delta, "DLTINS_20261207_01of01.xml"), wanted_isins=frozenset({SAN})
    )
    assert as_of == "2026-12-07"
    assert [(r.mic, r.kind) for r in records] == [("XETR", "cancelled")]


def test_xml_malformado_doctype_y_zip_sin_xml_fallan() -> None:
    with pytest.raises(FirdsError):
        parse_firds_zip(_zip_bytes("<Document><roto>"), wanted_isins=frozenset({SAN}))
    with pytest.raises(FirdsError):
        parse_firds_zip(
            _zip_bytes('<!DOCTYPE x [<!ENTITY e "boom">]><Document/>'),
            wanted_isins=frozenset({SAN}),
        )
    with pytest.raises(FirdsError):
        parse_firds_zip(b"no es un zip", wanted_isins=frozenset({SAN}))


def test_indice_rechaza_enlace_fuera_de_host_y_nombre_no_conforme() -> None:
    data = _zip_bytes(_full_xml(""))
    doc = _index_doc("FULINS_E_20261205_01of01.zip", data)
    doc["download_link"] = "https://ejemplo.invalid/FULINS_E_20261205_01of01.zip"
    with pytest.raises(FirdsError):
        parse_file_index({"response": {"docs": [doc]}})
    doc = _index_doc("FULINS_E_20261205_01of01.zip", data)
    doc["file_name"] = "../../etc/passwd"
    with pytest.raises(FirdsError):
        parse_file_index({"response": {"docs": [doc]}})


def test_seleccion_full_completo_y_delta_posterior() -> None:
    def doc(name: str) -> dict:
        return _index_doc(name, b"x")

    docs = [
        doc("FULINS_E_20261205_01of02.zip"),
        doc("FULINS_E_20261205_02of02.zip"),
        doc("FULINS_D_20261205_01of04.zip"),  # otra letra: no se baja
        doc("DLTINS_20261205_01of01.zip"),  # mismo día que el full: ya dentro
        doc("DLTINS_20261207_01of01.zip"),
        {"file_name": "", "download_link": "", "checksum": ""},  # fila vacía del índice
    ]
    selected = select_files(parse_file_index({"response": {"docs": docs}}))
    assert [f.file_name for f in selected] == [
        "FULINS_E_20261205_01of02.zip",
        "FULINS_E_20261205_02of02.zip",
        "DLTINS_20261207_01of01.zip",
    ]


def test_seleccion_sin_full_completo_o_delta_a_medias_falla() -> None:
    def doc(name: str) -> dict:
        return _index_doc(name, b"x")

    with pytest.raises(FirdsError):
        select_files(parse_file_index({"response": {"docs": [doc("FULINS_E_20261205_01of02.zip")]}}))
    docs = [doc("FULINS_E_20261205_01of01.zip"), doc("DLTINS_20261207_01of02.zip")]
    with pytest.raises(FirdsError):
        select_files(parse_file_index({"response": {"docs": docs}}))


def test_sync_con_cache_local_no_redescarga_y_md5_manda(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GERARAI_ESMA_FIRDS_ENABLED", "1")
    full = _zip_bytes(_full_xml(_record_xml(SAN, "XMAD")))
    index = {"response": {"docs": [_index_doc("FULINS_E_20261205_01of01.zip", full)]}}
    calls: list[str] = []

    def opener(url: str) -> bytes:
        calls.append(url)
        return json.dumps(index).encode() if "solr" in url else full

    client = FirdsClient(opener=opener)
    snap = client.sync([SAN], cache_dir=tmp_path)
    assert snap.as_of == "2026-12-05" and [r.mic for r in snap.records] == ["XMAD"]
    assert "ESMA" in snap.attribution
    calls.clear()
    client.sync([SAN], cache_dir=tmp_path)
    assert len(calls) == 1 and "solr" in calls[0]  # el ZIP sale de la caché

    # MD5 del índice distinto del fichero: error, nunca testigo a medias.
    bad_index = {"response": {"docs": [_index_doc("FULINS_E_20261205_01of01.zip", b"otro")]}}

    def bad_opener(url: str) -> bytes:
        return json.dumps(bad_index).encode() if "solr" in url else full

    with pytest.raises(FirdsError):
        FirdsClient(opener=bad_opener).sync([SAN], cache_dir=tmp_path / "otra")


def _expected(ticker: str = "SAN", isin: str = SAN, lei: str | None = None,
              mics: frozenset[str] = witness.SPANISH_VENUE_MICS) -> witness.ExpectedListing:
    return witness.ExpectedListing(ticker, isin, lei, mics, "test")


def _rec(isin: str, mic: str, **kw) -> FirdsRecord:
    base = dict(kind="full", lei="5493006KMX84FGWLAW63", cfi="ESVUFR", full_name=None,
                short_name=None, currency="EUR", relevant_venue_mic=mic,
                first_trade_date=None, termination_date=None)
    base.update(kw)
    return FirdsRecord(isin=isin, mic=mic, **base)


def test_testigo_ok_con_venue_espanol_activo() -> None:
    entry = witness.compare_listing(
        _expected(), [_rec(SAN, "XMAD"), _rec(SAN, "XETR")], as_of="2026-12-05"
    )
    assert entry["estado"] == "ok" and entry["venues_activos"] == ["XETR", "XMAD"]


def test_testigo_marca_en_revision_sin_corregir() -> None:
    ausente = witness.compare_listing(_expected(), [], as_of="2026-12-05")
    assert ausente["estado"] == "en_revision"
    assert ausente["discrepancias"][0]["codigo"] == "isin_ausente_en_firds"

    solo_extranjero = witness.compare_listing(_expected(), [_rec(SAN, "XETR")], as_of="2026-12-05")
    assert solo_extranjero["discrepancias"][0]["codigo"] == "venue_esperado_ausente"

    terminado = witness.compare_listing(
        _expected(), [_rec(SAN, "XMAD", termination_date="2026-01-01")], as_of="2026-12-05"
    )
    assert terminado["discrepancias"][0]["codigo"] == "sin_venue_activo"

    adr = witness.compare_listing(_expected(), [_rec(SAN, "XMAD", cfi="EDVUFR")], as_of="2026-12-05")
    assert adr["discrepancias"][0]["codigo"] == "cfi_depositary_receipt"

    deuda = witness.compare_listing(_expected(), [_rec(SAN, "XMAD", cfi="DBFUFR")], as_of="2026-12-05")
    assert deuda["discrepancias"][0]["codigo"] == "cfi_no_es_accion"


def test_testigo_lei_declarado_contra_firds() -> None:
    expected = _expected("ASML", ASML, ASML_LEI, frozenset({"XAMS"}))
    ok = witness.compare_listing(expected, [_rec(ASML, "XAMS", lei=ASML_LEI)], as_of="2026-12-05")
    assert ok["estado"] == "ok"
    mal = witness.compare_listing(
        expected, [_rec(ASML, "XAMS", lei="5493006KMX84FGWLAW63")], as_of="2026-12-05"
    )
    assert mal["estado"] == "en_revision"
    assert mal["discrepancias"][0]["codigo"] == "lei_distinto"


def test_delta_cancelado_retira_el_venue_del_testigo() -> None:
    snapshot = FirdsSnapshot(
        records=(_rec(SAN, "XMAD"), _rec(SAN, "XMAD", kind="cancelled")),
        as_of="2026-12-07",
        files=("FULINS_E_20261205_01of01.zip", "DLTINS_20261207_01of01.zip"),
    )
    report = witness.witness_report(snapshot, [_expected()])
    assert report["en_revision"] == 1 and report["ok"] == 0
    assert report["listados"][0]["discrepancias"][0]["codigo"] == "isin_ausente_en_firds"
    assert report["fuente"] == "ESMA FIRDS" and "ESMA" in report["atribucion"]


def test_mapa_real_entra_en_el_testigo() -> None:
    listings = witness.expected_listings()
    tickers = {item.ticker for item in listings}
    assert {"SAN", "ITX", "ASML", "KRYAY"} <= tickers
    assert all(valid_isin(item.isin) for item in listings)

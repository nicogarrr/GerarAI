"""Catalogo declarativo de fuentes sin clave (pieza 5 del plan BYOK).

Las fichas son solo declarativas (licencia/atribucion/etiqueta): no enrutan
preguntas del cerebro ni cablean conectores. Ninguna fuente sin clave
oficial admite BYOK, jamas.
"""

from app.services.macro_source_registry import (
    KEYLESS_DATA_SOURCES,
    MACRO_SOURCES,
    sources_for_question,
    visible_keyless_sources,
)

EXPECTED_IDS = {
    "gdelt",
    "sec_edgar",
    "cnmv",
    "esef",
    "amf_vad",
    "fca_nsm",
    "stooq",
    "yahoo",
    "damodaran",
    "house_ptr",
    "subtel",
    "ir_rss",
    "official_fx",
    "macro_calendar",
    "bde",
    "bis",
    "boe",
    "bundesbank",
    "gleif",
    "esma_firds",
    "etf_ishares",
    "etf_vanguard",
    "etf_spdr",
    "etf_amundi_xtrackers",
    "etf_tematicos_emisor",
    "dbnomics",
}


def test_ids_unicos_y_cobertura_exacta():
    ids = [row.id for row in KEYLESS_DATA_SOURCES]
    assert len(ids) == len(set(ids))
    assert set(ids) == EXPECTED_IDS


def test_base_url_siempre_https_o_none():
    for row in KEYLESS_DATA_SOURCES:
        if row.base_url is not None:
            assert row.base_url.startswith("https://"), row.id


def test_la_sec_exige_user_agent():
    sec = next(row for row in KEYLESS_DATA_SOURCES if row.id == "sec_edgar")
    assert sec.auth_mode == "user_agent"
    assert "User-Agent" in sec.license_note


def test_ninguna_fuente_sin_clave_admite_byok():
    for row in KEYLESS_DATA_SOURCES:
        assert row.admite_clave_usuario is False, row.id
    yahoo = next(row for row in KEYLESS_DATA_SOURCES if row.id == "yahoo")
    assert "nunca BYOK" in yahoo.license_note


def test_toda_ficha_declara_licencia_y_nombre():
    for row in KEYLESS_DATA_SOURCES:
        assert row.nombre.strip(), row.id
        assert row.license_note.strip(), row.id
        assert row.auth_mode in ("user_agent", "none"), row.id


def test_el_catalogo_no_toca_el_enrutado_macro_del_cerebro():
    # El catálogo declarativo (sin clave) NO se mezcla con el registro macro
    # del cerebro: las fichas keyless no enrutan preguntas.
    assert [spec.id for spec in MACRO_SOURCES] == [
        "ecb",
        "eurostat",
        "bde",
        "ine",
        "treasury",
        "fed_h41",
        "nyfed",
        "bls",
        "bea",
        "census",
        "cot_cftc",
        "oecd",
        "worldbank",
        "bis",
        "boe",
        "bundesbank",
        "dbnomics",
    ]
    assert [s.id for s in sources_for_question("paro de la zona euro")] == ["eurostat"]
    assert sources_for_question("informe de cortos de la AMF") == []


def test_cada_ficha_lleva_terminos_y_atribucion() -> None:
    """A5: fidelidad de licencias — cada ficha cita su fuente primaria y
    declara si la atribucion es obligatoria."""
    for ficha in KEYLESS_DATA_SOURCES:
        assert ficha.atribucion_obligatoria in {"si", "no", "condicional", "desconocido"}, ficha.id
        if ficha.terms_url is None:
            # Solo sin URL cuando no hay fuente primaria unica, y la nota lo explica.
            assert ficha.atribucion_obligatoria == "desconocido", ficha.id
            assert "sin fuente primaria" in ficha.license_note, ficha.id
        else:
            assert ficha.terms_url.startswith("https://"), ficha.id
        assert isinstance(ficha.visible_en_app, bool), ficha.id
        if ficha.atribucion_obligatoria == "condicional":
            assert "condicion" in ficha.license_note.lower(), ficha.id


def test_fichas_no_mostrablas_por_licencia() -> None:
    """Stooq (sec. 5.3: sin redistribucion) y Yahoo (sin recogida automatizada
    ni reuso comercial sin permiso expreso) no se pueden mostrar a usuarios.
    P11: ESEF sin terminos de reuso y holdings de emisores ETF (uso
    personal/interno, sin redistribucion) tampoco."""
    por_id = {f.id: f for f in KEYLESS_DATA_SOURCES}
    assert por_id["stooq"].visible_en_app is False
    assert por_id["yahoo"].visible_en_app is False
    assert por_id["stooq"].terms_url == "https://stooq.com/terms.html"
    assert por_id["esef"].visible_en_app is False
    for etf in ("etf_ishares", "etf_vanguard", "etf_spdr", "etf_amundi_xtrackers", "etf_tematicos_emisor"):
        assert por_id[etf].visible_en_app is False, etf
    # Y las oficiales con reuso acreditado si son mostrables, con atribucion.
    assert por_id["gleif"].visible_en_app is True
    assert "CC0" in por_id["gleif"].license_note
    assert por_id["esma_firds"].visible_en_app is True
    assert por_id["esma_firds"].atribucion_obligatoria == "si"
    assert por_id["boe"].atribucion_obligatoria == "si"
    assert por_id["bundesbank"].atribucion_obligatoria == "si"


def test_el_catalogo_visible_excluye_lo_no_licito() -> None:
    """Contrato para consumidores futuros: la lectura para app/cola sera
    visible_keyless_sources(); si una ficha no mostrable entrara ahi, este
    test falla."""
    visibles = {f.id for f in visible_keyless_sources()}
    assert "stooq" not in visibles
    assert "yahoo" not in visibles
    assert "esef" not in visibles
    assert not any(v.startswith("etf_") for v in visibles)
    assert visibles == {f.id for f in KEYLESS_DATA_SOURCES if f.visible_en_app}
    for ficha in visible_keyless_sources():
        assert ficha.visible_en_app is True


def test_atribuciones_condicionadas_pineadas() -> None:
    """CNMV: condiciones de su nota legal (distribucion fiel; si se vende,
    informar de que es gratis). AMF: cita obligatoria por soporte."""
    por_id = {f.id: f for f in KEYLESS_DATA_SOURCES}
    assert por_id["cnmv"].atribucion_obligatoria == "condicional"
    assert por_id["amf_vad"].atribucion_obligatoria == "si"
    assert "copyright" in por_id["amf_vad"].license_note


def test_default_visible_en_app_es_true_y_solo_las_declaradas_lo_apagan() -> None:
    """Fija el default del campo y el conjunto exacto de fichas ocultas.

    Si alguien cambia el default a False, o apaga otra ficha sin declararlo,
    el catalogo visible cambia sin que ningun test lo note.
    """
    import dataclasses

    from app.services.macro_source_registry import KeylessSourceSpec

    campo = next(f for f in dataclasses.fields(KeylessSourceSpec) if f.name == "visible_en_app")
    assert campo.default is True
    ocultas = {f.id for f in KEYLESS_DATA_SOURCES if not f.visible_en_app}
    assert ocultas == {
        "stooq",
        "yahoo",
        "esef",
        "etf_ishares",
        "etf_vanguard",
        "etf_spdr",
        "etf_amundi_xtrackers",
        "etf_tematicos_emisor",
    }

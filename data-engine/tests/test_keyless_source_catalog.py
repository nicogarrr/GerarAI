"""Catalogo declarativo de fuentes sin clave (pieza 5 del plan BYOK).

Las fichas son solo declarativas (licencia/atribucion/etiqueta): no enrutan
preguntas del cerebro ni cablean conectores. Ninguna fuente sin clave
oficial admite BYOK, jamas.
"""

from app.services.macro_source_registry import (
    KEYLESS_DATA_SOURCES,
    MACRO_SOURCES,
    sources_for_question,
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
    # Fase 1 intacta: mismas fuentes macro, mismo enrutado.
    assert [spec.id for spec in MACRO_SOURCES] == ["ecb", "eurostat"]
    assert [s.id for s in sources_for_question("paro de la zona euro")] == ["eurostat"]
    assert sources_for_question("informe de cortos de la AMF") == []

"""Registro único de fuentes macro: enrutado por pregunta y línea citada."""

from app.services.macro_source_registry import (
    EVIDENCE_SOURCES,
    MACRO_SOURCES,
    MacroSourceSpec,
    indicator_line,
    period_label,
    resolve_fetcher,
    sources_for_question,
)


def test_registry_has_all_seventeen_sources_with_resolvable_fetchers():
    ids = {spec.id for spec in MACRO_SOURCES}
    assert ids == {
        "ecb",
        "eurostat",
        "treasury",
        "nyfed",
        "fed_h41",
        "bls",
        "bea",
        "census",
        "cot_cftc",
        "oecd",
        "worldbank",
        "bde",
        "ine",
        "bis",
        "boe",
        "bundesbank",
        "dbnomics",
    }
    for spec in MACRO_SOURCES:
        assert callable(resolve_fetcher(spec))


def test_evidence_scope_is_exactly_the_original_two_sources():
    # ZONA DE NICo (tesis v2): el pack macro de la tesis/régimen NO cambia
    # con las fuentes nuevas del cerebro. Si alguien amplía este conjunto,
    # es una decisión de producto suya, no un efecto colateral.
    assert [spec.id for spec in EVIDENCE_SOURCES] == ["ecb", "eurostat"]


def test_new_sources_are_cerebro_only():
    for spec in MACRO_SOURCES:
        if spec.id in {"ecb", "eurostat"}:
            assert "evidencia" in spec.ambitos, spec.id
        else:
            assert spec.ambitos == ("cerebro",), spec.id


def test_routing_bce_question_goes_to_ecb_only():
    assert [s.id for s in sources_for_question("¿A cuánto está el tipo del BCE?")] == ["ecb"]
    assert [s.id for s in sources_for_question("¿Cómo va el euríbor?")] == ["ecb"]


def test_routing_euro_area_question_goes_to_eurostat_only():
    assert [s.id for s in sources_for_question("¿Cuál es el paro del área euro?")] == ["eurostat"]
    assert [s.id for s in sources_for_question("¿Y el PIB de la eurozona?")] == ["eurostat"]


def test_routing_eu_panorama_stays_european():
    # «Contexto macro europeo» explícito: solo coyuntura del área euro.
    ids = [s.id for s in sources_for_question("Dame el contexto macro europeo")]
    assert ids == ["ecb", "eurostat"]


def test_routing_general_macro_invokes_panorama_sources_only():
    # Panorama sin geografía: todas las de coyuntura (panorama=True), no las
    # estructurales/posicionamiento (Census, World Bank, COT).
    ids = [s.id for s in sources_for_question("Dame el contexto macro")]
    assert ids == [s.id for s in MACRO_SOURCES if s.panorama and "cerebro" in s.ambitos]
    assert "worldbank" not in ids and "census" not in ids and "cot_cftc" not in ids
    assert "treasury" in ids and "bls" in ids and "ecb" in ids


def test_routing_us_questions_reach_the_new_live_sources():
    assert [s.id for s in sources_for_question("¿A cómo está el bono del Tesoro de EE. UU. a 10 años?")] == [
        "treasury"
    ]
    assert [s.id for s in sources_for_question("¿Cómo está el paro en Estados Unidos?")] == ["bls"]
    assert [s.id for s in sources_for_question("¿Y el CPI de EE. UU.?")] == ["bls"]
    assert [s.id for s in sources_for_question("¿A cuánto está el SOFR?")] == ["nyfed"]
    assert [s.id for s in sources_for_question("¿Cuál es el PIB de Estados Unidos?")] == ["bea"]
    assert [s.id for s in sources_for_question("¿Qué dice el último informe COT de la CFTC?")] == ["cot_cftc"]
    assert [s.id for s in sources_for_question("¿Qué dice el Banco Mundial sobre el PIB de México?")] == [
        "worldbank"
    ]
    # Eurostat geo=ES (#8327), INE (primaria, tras flag) y OCDE responden
    # las tres, cada una citada; ninguna via duplica a la otra.
    assert [s.id for s in sources_for_question("¿Cómo está el paro en España según la OCDE?")] == ["eurostat", "ine", "oecd"]
    assert [s.id for s in sources_for_question("¿Cuánta población tiene Estados Unidos según el censo?")] == [
        "census"
    ]


def test_routing_bis_and_dbnomics_direct_questions_only():
    # P4: BIS/DBnomics responden a su pregunta directa, nunca al panorama.
    assert [s.id for s in sources_for_question("¿Qué tipos oficiales publica el BIS?")] == ["bis"]
    # BdE (primaria PDE) y FMI/DBnomics responden las dos, cada una citada:
    # contraste sin mezclar definiciones, como Eurostat/INE/OCDE en el paro.
    assert [s.id for s in sources_for_question("¿Cuál es la deuda pública de España según el FMI?")] == [
        "bde",
        "dbnomics",
    ]
    panorama = [s.id for s in sources_for_question("Dame el contexto macro")]
    assert "bis" not in panorama and "dbnomics" not in panorama


def test_routing_fed_policy_rate_has_no_source_and_stays_unrouted():
    # El tipo oficial de la Fed no tiene fuente registrada (SOFR no es el
    # fed funds): la pregunta sigue su ruta normal, como antes.
    assert sources_for_question("¿Qué hará la Fed con los tipos?") == []


def test_routing_us_context_never_routes_to_european_sources():
    # Mutante: quitar la guarda de contexto USA -> esta pregunta casa la
    # keyword "tipos de interés del banco central" del BCE y enrutaría al
    # BCE una pregunta de la Fed -> rojo.
    assert sources_for_question("¿tipos de interés del banco central de Estados Unidos?") == []
    # Y con fuente USA registrada: la pregunta la responde ESA, nunca el BCE.
    ids = [s.id for s in sources_for_question("paro de Estados Unidos")]
    assert "ecb" not in ids and "eurostat" not in ids


def test_routing_cot_keyword_does_not_eat_cotizacion():
    # Mutante: «cot» sin frontera de palabra casaría «cotización» -> el tool
    # COT robaría preguntas de precio -> rojo.
    assert sources_for_question("¿cuál es la cotización de ASTS?") == []


def test_routing_bea_keyword_does_not_eat_bearish():
    # Mutante: «bea» sin frontera casaría «bearish» -> rojo.
    assert sources_for_question("¿ves ASTS bearish?") == []


def test_routing_no_macro_question_returns_empty():
    assert sources_for_question("precio de AAPL") == []
    assert sources_for_question("") == []


def test_indicator_line_ok_cites_value_unit_period_and_source():
    line = indicator_line(
        {
            "id": "paro_area_euro",
            "nombre": "Tasa de paro, área euro",
            "unidad": "% de la población activa",
            "fuente": "Eurostat",
            "valor": 6.4,
            "periodo": "2026-09",
            "periodo_texto": "septiembre de 2026",
            "estado": "ok",
            "aviso": None,
        },
        english=False,
    )
    assert "6.4" in line
    assert "% de la población activa" in line
    assert "septiembre de 2026" in line
    assert "Eurostat" in line


def test_indicator_line_stale_keeps_figure_AND_warning():
    # Mutante: perder el aviso cuando hay cifra -> rojo. Avisar, no ocultar.
    line = indicator_line(
        {
            "nombre": "PIB, área euro",
            "unidad": "%",
            "fuente": "Eurostat",
            "valor": 0.3,
            "periodo": "2026-Q2",
            "periodo_texto": "2.º trimestre de 2026",
            "estado": "desfasado",
            "aviso": "Dato desfasado: el último periodo publicado es 2.º trimestre de 2026.",
        },
        english=False,
    )
    assert "0.3" in line
    assert "Dato desfasado" in line


def test_indicator_line_without_value_never_shows_a_figure():
    # Mutante: mostrar cifra con valor None o estado sin_datos -> rojo.
    line = indicator_line(
        {
            "nombre": "Tipo de las operaciones principales de financiación",
            "unidad": "%",
            "fuente": "BCE",
            "valor": None,
            "periodo": None,
            "estado": "no_disponible",
            "aviso": "El BCE no responde ahora mismo. No se muestra ninguna cifra.",
        },
        english=False,
    )
    assert "None" not in line and "%" not in line.split("(BCE)")[0]
    assert "El BCE no responde ahora mismo" in line


def test_indicator_line_english_variant():
    line = indicator_line(
        {
            "nombre": "Euribor 3M",
            "unidad": "%",
            "fuente": "BCE",
            "valor": 2.1,
            "periodo": "2026-11",
            "estado": "ok",
            "aviso": None,
        },
        english=True,
    )
    assert "source: BCE" in line
    assert "period 2026-11" in line


def test_period_label_prefers_human_text():
    assert period_label({"periodo_texto": "septiembre de 2026", "periodo": "2026-09"}) == (
        "septiembre de 2026"
    )
    assert period_label({"periodo": "2026-11"}) == "2026-11"


def test_new_source_registers_as_a_row_not_brain_code(monkeypatch):
    # Una fuente nueva entra como fila del registro: el enrutado la usa sin
    # tocar el cerebro (contrato del diseño aprobado).
    import app.services.macro_source_registry as registry

    fake = MacroSourceSpec(
        id="fuentefalsa",
        nombre="Fuente Falsa",
        fetcher="app.services.macro_source_registry:resolve_fetcher",
        keywords=(r"fuentefalsa",),
    )
    monkeypatch.setattr(registry, "MACRO_SOURCES", (*registry.MACRO_SOURCES, fake))
    assert [s.id for s in registry.sources_for_question("¿qué dice la fuentefalsa?")] == ["fuentefalsa"]


def test_routing_eurostat_spain_keywords():
    # #8327 trajo el fetcher geo=ES: «paro/PIB de España» ya enruta a
    # Eurostat (junto a INE/OCDE cuando estén), sin fingir el área euro.
    assert "eurostat" in [s.id for s in sources_for_question("¿Cuál es el paro de España?")]
    assert "eurostat" in [s.id for s in sources_for_question("¿Y el PIB de España?")]
    assert "eurostat" in [s.id for s in sources_for_question("paro de España según Eurostat")]

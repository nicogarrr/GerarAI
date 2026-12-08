"""Registro único de fuentes macro: enrutado por pregunta y línea citada."""

from app.services.macro_source_registry import (
    MACRO_SOURCES,
    MacroSourceSpec,
    indicator_line,
    period_label,
    resolve_fetcher,
    sources_for_question,
)


def test_registry_has_eurostat_and_ecb_with_resolvable_fetchers():
    ids = {spec.id for spec in MACRO_SOURCES}
    assert ids == {"eurostat", "ecb"}
    for spec in MACRO_SOURCES:
        assert callable(resolve_fetcher(spec))


def test_routing_bce_question_goes_to_ecb_only():
    assert [s.id for s in sources_for_question("¿A cuánto está el tipo del BCE?")] == ["ecb"]
    assert [s.id for s in sources_for_question("¿Cómo va el euríbor?")] == ["ecb"]


def test_routing_euro_area_question_goes_to_eurostat_only():
    assert [s.id for s in sources_for_question("¿Cuál es el paro del área euro?")] == ["eurostat"]
    assert [s.id for s in sources_for_question("¿Y el PIB de la eurozona?")] == ["eurostat"]


def test_routing_general_macro_invokes_every_registered_source():
    ids = [s.id for s in sources_for_question("Dame el contexto macro europeo")]
    assert ids == [s.id for s in MACRO_SOURCES]


def test_routing_excludes_fed_and_us_treasury():
    # La Fed y el Tesoro USA no son las fuentes macro europeas registradas.
    assert sources_for_question("¿Qué hará la Fed con los tipos?") == []
    assert sources_for_question("¿Y el bono del Tesoro de Estados Unidos?") == []


def test_routing_excludes_us_even_with_central_bank_keywords():
    # Mutante: quitar la exclusion Fed/USA -> esta pregunta casa la keyword
    # "tipos de interés del banco central" del BCE y enrutaria mal -> rojo.
    assert sources_for_question("¿tipos de interés del banco central de Estados Unidos?") == []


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

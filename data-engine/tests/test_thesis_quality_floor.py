"""Liston minimo de calidad de tesis (contrato A-G, Nico 7-dic-2026).

PR 1: G (salvedad fija al cierre), C (serie anual >=5 ejercicios con fuente
por fila, o la que haya con aviso), A (aviso explicito de hueco de segmentos)
y E (aviso explicito de hueco volumen/precio). Nunca un dato inventado:
lo que la ingesta no cubre se declara como hueco (avisar en vez de ocultar).
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.models import Company, Document, FinancialFact, Tenant
from app.models.entities import Base
from app.services.thesis_service import ThesisService


def _company() -> Company:
    return Company(
        ticker="T",
        name="Test Co",
        exchange="E",
        currency="USD",
        sector="Software",
        industry="Application Software",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )


def _render(**kwargs) -> str:
    return ThesisService()._render_markdown(
        _company(),
        {},
        {"passed": True, "source_coverage_score": 100, "unsupported_claims": 0},
        {},
        long_term_model={"status": "ok", "persistence": {"version": 1}},
        version=1,
        hypothesis="Hipotesis.",
        catalysts=[],
        invalidation_criteria=["Un criterio."],
        scenario_probabilities=None,
        **kwargs,
    )


def _make_db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.commit()
    db.info["tenant_id"] = 1
    return engine, db


def _fact(db, company, metric, year, value, quarter="FY", tenant_id=1, source_type="SEC"):
    fact = FinancialFact(
        tenant_id=tenant_id,
        company_id=company.id,
        metric=metric,
        value=Decimal(str(value)),
        unit="USD",
        period=f"FY{year}",
        fiscal_year=year,
        fiscal_quarter=quarter,
        source_type=source_type,
    )
    db.add(fact)
    return fact


# --- G: salvedad fija ---


def test_salvedad_fija_al_final_del_memo():
    md = _render()
    assert "no es recomendación de inversión" in md
    from app.services.thesis_service import SALVEDAD_MEMO_ES

    assert SALVEDAD_MEMO_ES in md
    assert md.rstrip().endswith("haz tu propio análisis antes de decidir.")
    # Cierra el documento: nada sustantivo despues de la salvedad.
    tail = md.rsplit("no es recomendación de inversión", 1)[1]
    assert "## " not in tail


# --- A: aviso de hueco de segmentos en el modelo de negocio ---


def test_modelo_de_negocio_declara_hueco_de_segmentos():
    md = _render()
    section = md.split("## 3. Modelo de negocio", 1)[1].split("## 4.", 1)[0]
    assert "segmento" in section.lower()
    assert "sin datos" in section.lower() or "hueco" in section.lower()
    assert (
        "Desglose de ventas por segmento o geografía: sin datos en la ingesta "
        "(hueco declarado, no estimado).\n" in section
    )


# --- E: aviso de hueco volumen/precio junto al crecimiento ---


def test_dcf_inverso_declara_hueco_volumen_precio():
    md = _render()
    section = md.split("## 14. DCF inverso", 1)[1].split("## 15.", 1)[0]
    assert "volumen" in section.lower() and "precio" in section.lower()
    assert "sin" in section.lower() or "no" in section.lower()
    assert (
        "El crecimiento no se descompone en volumen y precio: sin datos en la "
        "ingesta (hueco declarado, no estimado).\n" in section
    )


# --- C: serie historica con fuente por fila ---


def test_serie_historica_cinco_ejercicios_con_fuente_por_fila():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for i, year in enumerate(range(2020, 2026)):
        _fact(db, company, "revenue", year, 1000 + i * 100)
        _fact(db, company, "operating_income", year, 200 + i * 20)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert md.count("| FY") >= 6
    assert md.count("SEC") >= 6
    assert "| Ejercicio | Ingresos | Beneficio operativo | Margen operativo | Moneda | Fuente |\n" in md
    assert "| --- | --- | --- | --- | --- | --- |\n" in md
    assert "| SEC |" in md  # sin source_id: solo el tipo, nunca "#None"
    # Margen del FY2025: 300/1500 = 20,0 %
    assert "20,0" in md
    assert "aviso" not in md.lower()
    assert "Serie corta" not in md  # 6 ejercicios: el liston de 5 esta cubierto
    assert "Sin beneficio operativo" not in md  # hay EBIT: nada que declarar
    engine.dispose()


def test_serie_historica_con_menos_de_cinco_ejercicios_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in (2024, 2025):
        _fact(db, company, "revenue", year, 1000)
        _fact(db, company, "operating_income", year, 200)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "FY2024" in md and "FY2025" in md
    assert "2 ejercicios" in md  # aviso de serie corta, sin ocultar
    assert (
        "Serie corta: 2 ejercicios reportados en la ingesta; el liston pide 5. "
        "Se muestran todos, sin rellenar huecos." in md
    )
    assert "\n| FY2025 |" in md  # filas unidas por salto de linea real
    engine.dispose()


def test_serie_historica_sin_ingresos_no_inventa_tabla():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "| FY" not in md
    assert md == (
        "Sin datos anuales de ingresos reportados en la ingesta: la "
        "serie historica esta pendiente (hueco declarado, no estimado)."
    )
    engine.dispose()


def test_serie_historica_excluye_trimestrales_y_no_reportados():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        _fact(db, company, "revenue", year, 1000)
        _fact(db, company, "operating_income", year, 200)
    _fact(db, company, "revenue", 2026, 999, quarter="Q4")  # solo trimestral
    fake = _fact(db, company, "revenue", 2027, 5000)
    fake.is_reported = False
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "FY2026" not in md  # un trimestre no es un ejercicio anual
    assert "FY2027" not in md
    assert "999" not in md
    engine.dispose()


def test_serie_historica_excluye_hechos_sin_ejercicio_fiscal():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        _fact(db, company, "revenue", year, 1000)
    sin_ano = _fact(db, company, "revenue", 2020, 1000)
    sin_ano.fiscal_year = None
    sin_ano.period = "ND"
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert md.count("| FY") == 5  # el hecho sin ejercicio no entra en la serie
    engine.dispose()


def test_serie_historica_sin_ebit_muestra_ingresos_y_avisa_margen():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        _fact(db, company, "revenue", year, 1000)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "FY2021" in md
    assert "margen" in md.lower()  # declara que falta el beneficio operativo
    assert "| s/d | s/d |" in md  # celdas sin dato, nunca cifras inventadas
    assert (
        "Sin beneficio operativo reportado: el margen operativo queda "
        "pendiente (hueco declarado, no estimado)." in md
    )
    engine.dispose()


def test_serie_historica_aislada_por_empresa():
    engine, db = _make_db()
    company = _company()
    other = Company(
        ticker="O",
        name="Other",
        exchange="E",
        currency="USD",
        company_type="standard",
        valuation_model="standard_dcf",
    )
    db.add_all([company, other])
    db.flush()
    for year in range(2021, 2026):
        _fact(db, other, "revenue", year, 1000)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "| FY" not in md
    engine.dispose()


def test_seccion_5_usa_la_serie_cuando_hay_datos():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        _fact(db, company, "revenue", year, 1000)
        _fact(db, company, "operating_income", year, 200)
    db.commit()
    series = ThesisService()._history_markdown(db, company)
    md = _render(history_markdown=series)
    section = md.split("## 5. Histórico financiero", 1)[1].split("## 6.", 1)[0]
    assert "| FY" in section
    assert "pestaña «Financieros»" not in section
    engine.dispose()


def test_seccion_5_sin_serie_mantiene_aviso_honesto():
    md = _render(history_markdown=None)
    section = md.split("## 5. Histórico financiero", 1)[1].split("## 6.", 1)[0]
    assert "sin" in section.lower() or "pendiente" in section.lower()
    assert (
        "Serie anual no disponible en esta corrida (pendiente); los "
        "últimos resultados con su fuente y periodo están en la sección 4.\n" in section
    )


# --- G en el flujo completo: la salvedad cierra el memo generado ---


def test_generate_deja_la_salvedad_al_final_tras_las_secciones_documentales(monkeypatch):
    from types import SimpleNamespace

    from app.services import thesis_service as module
    from app.services.red_team_service import RedTeamService
    from app.services.thesis_evidence_service import ThesisEvidenceService
    from app.services.thesis_graph_service import ThesisGraphService

    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.commit()

    service = ThesisService()
    monkeypatch.setattr(ThesisEvidenceService, "collect_stored", lambda *a: {})
    monkeypatch.setattr(module, "_prepare_thesis_experts", lambda *a, **k: None)
    monkeypatch.setattr(module.LongTermModelService, "build", lambda *a, **k: {})
    monkeypatch.setattr(
        service.valuation_service,
        "value_company",
        lambda *a: {
            "status": "ok",
            "publishable": False,
            "current_price": 80,
            "base_value": 100,
            "expected_value": 110,
            "margin_of_safety": 0.2,
            "trace": {},
        },
    )
    monkeypatch.setattr(service.valuation_service, "persist_output", lambda *a, **k: None)
    monkeypatch.setattr(
        module.FinancialSnapshotBuilder,
        "build",
        lambda *a: SimpleNamespace(facts={}, excluded_present=[]),
    )
    audit = SimpleNamespace(
        passed=True,
        source_coverage_score=100,
        unsupported_claims=[],
        weak_claims=[],
        data_conflicts=[],
        required_fixes=[],
        as_dict=lambda: {"passed": True, "source_coverage_score": 100, "unsupported_claims": 0},
    )
    monkeypatch.setattr(service.auditor, "audit", lambda **k: audit)
    monkeypatch.setattr(service, "_build_claims", lambda *a: [])
    monkeypatch.setattr(module, "retrieve_thesis_context", lambda *a: [])
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: None)
    monkeypatch.setattr(ThesisGraphService, "build", lambda *a, **k: None)
    monkeypatch.setattr(RedTeamService, "run", lambda *a, **k: None)

    thesis = service.generate(db, "T", stored_evidence_only=True)
    md = thesis.thesis_markdown
    assert md.count("no es recomendación de inversión") == 1
    # El cuerpo completo sobrevive al reorden del cierre (sin truncar ni perder
    # secciones) y la salvedad es el ultimo contenido del documento.
    assert md.startswith(f"# Tesis de {company.ticker}")
    assert "## 22." in md
    assert md.rstrip().endswith("haz tu propio análisis antes de decidir.")
    salvedad_idx = md.rfind("## Salvedad")
    assert salvedad_idx > md.find("## 22.")
    # Las secciones documentales que se anaden tras el render van ANTES del cierre.
    for heading in ("## 23.", "## 24."):
        if heading in md:
            assert md.find(heading) < salvedad_idx
    assert "## " not in md[salvedad_idx + len("## Salvedad") :]
    engine.dispose()


def test_serie_historica_ordena_ascendente_aunque_la_ingesta_desordene():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in (2025, 2021, 2023, 2022, 2024):  # insercion desordenada
        _fact(db, company, "revenue", year, 1000)
        _fact(db, company, "operating_income", year, 200)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    pos = [md.index(f"| FY{year} |") for year in range(2021, 2026)]
    assert pos == sorted(pos)  # salida ascendente por ejercicio
    engine.dispose()


def test_serie_historica_cinco_ejercicios_justos_no_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):  # exactamente el liston: 5
        _fact(db, company, "revenue", year, 1000)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "Serie corta" not in md
    engine.dispose()


def test_serie_historica_limita_a_los_ultimos_diez_ejercicios():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2014, 2026):  # 12 ejercicios
        _fact(db, company, "revenue", year, 1000)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert md.count("| FY") == 10
    assert "FY2015" not in md and "FY2016" in md and "FY2025" in md
    engine.dispose()


def test_serie_historica_acepta_trimestre_nulo_vacio_y_anual():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "revenue", 2023, 1000, quarter=None)
    _fact(db, company, "revenue", 2024, 1000, quarter="")
    _fact(db, company, "revenue", 2025, 1000, quarter="ANNUAL")
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "| FY2023 |" in md and "| FY2024 |" in md and "| FY2025 |" in md
    engine.dispose()


def test_serie_historica_valores_grandes_en_formato_compacto_con_fuente_id():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        fact = _fact(db, company, "revenue", year, 3000000)
        fact.source_id = 7
        ebit = _fact(db, company, "operating_income", year, 1500000)
        ebit.source_id = 7
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    # Fila exacta: compacto es-ES (no la cifra cruda), margen, moneda y fuente
    # con id (misma fuente para ambas metricas: una sola etiqueta).
    assert "| FY2025 | 3 M | 1,5 M | 50,0 % | USD | SEC #7 |" in md
    engine.dispose()


def test_serie_historica_excluye_fuentes_no_reales():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        _fact(db, company, "revenue", year, 1000)
    # Probe del auditor: una fila "seed" mas reciente NO puede colarse.
    _fact(db, company, "revenue", 2024, 999999, source_type="seed")
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "999.999" not in md and "999999" not in md
    assert "| FY2024 | 1.000 |" in md  # gana el dato real
    engine.dispose()


def test_serie_historica_solo_fuentes_no_reales_no_inventa_tabla():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for source in ("seed", "manual", "test", "dummy", "placeholder"):
        _fact(db, company, "revenue", 2024, 1000, source_type=source)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "| FY" not in md
    engine.dispose()


def test_serie_historica_aislada_por_tenant():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.commit()
    # La siembra del otro tenant se hace con SU sesion (las escrituras
    # cross-tenant estan prohibidas); la lectura se hace con tenant 1.
    from sqlalchemy.orm import sessionmaker

    db2 = sessionmaker(engine)()
    db2.info["tenant_id"] = 2
    for year in range(2021, 2026):
        _fact(db2, company, "revenue", year, 1000, tenant_id=2)
    db2.commit()
    db2.close()
    md = ThesisService()._history_markdown(db, company)  # tenant 1 en db.info
    assert "| FY" not in md
    engine.dispose()


def test_serie_historica_duplicados_gana_la_fila_mas_reciente():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        _fact(db, company, "revenue", year, 1000)
    _fact(db, company, "revenue", 2024, 2000)  # reexpresion posterior (id mayor)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "| FY2024 | 2.000 |" in md  # la ultima reexpresion es la vigente
    engine.dispose()


def test_serie_historica_cuatro_ejercicios_justos_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2022, 2026):  # 4 ejercicios: bajo el liston de 5
        _fact(db, company, "revenue", year, 1000)
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "Serie corta: 4 ejercicios" in md
    engine.dispose()


def test_serie_historica_fuentes_distintas_por_metrica_se_declaran():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        revenue = _fact(db, company, "revenue", year, 1000)
        revenue.source_id = 1
        ebit = _fact(db, company, "operating_income", year, 200)
        ebit.source_id = 2
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    assert "SEC #1 / SEC #2 (fuentes distintas)" in md
    engine.dispose()


def test_generate_falla_ruidosamente_si_el_render_no_cierra_con_salvedad(monkeypatch):
    from types import SimpleNamespace

    import pytest

    from app.services import thesis_service as module
    from app.services.red_team_service import RedTeamService
    from app.services.thesis_evidence_service import ThesisEvidenceService
    from app.services.thesis_graph_service import ThesisGraphService

    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.commit()

    service = ThesisService()
    monkeypatch.setattr(ThesisEvidenceService, "collect_stored", lambda *a: {})
    monkeypatch.setattr(module, "_prepare_thesis_experts", lambda *a, **k: None)
    monkeypatch.setattr(module.LongTermModelService, "build", lambda *a, **k: {})
    monkeypatch.setattr(
        service.valuation_service,
        "value_company",
        lambda *a: {
            "status": "ok",
            "publishable": False,
            "current_price": 80,
            "base_value": 100,
            "expected_value": 110,
            "margin_of_safety": 0.2,
            "trace": {},
        },
    )
    monkeypatch.setattr(service.valuation_service, "persist_output", lambda *a, **k: None)
    monkeypatch.setattr(
        module.FinancialSnapshotBuilder, "build", lambda *a: SimpleNamespace(facts={}, excluded_present=[])
    )
    audit = SimpleNamespace(
        passed=True,
        source_coverage_score=100,
        unsupported_claims=[],
        weak_claims=[],
        data_conflicts=[],
        required_fixes=[],
        as_dict=lambda: {"passed": True},
    )
    monkeypatch.setattr(service.auditor, "audit", lambda **k: audit)
    monkeypatch.setattr(service, "_build_claims", lambda *a: [])
    monkeypatch.setattr(module, "retrieve_thesis_context", lambda *a: [])
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: None)
    monkeypatch.setattr(ThesisGraphService, "build", lambda *a, **k: None)
    monkeypatch.setattr(RedTeamService, "run", lambda *a, **k: None)
    # Regresion simulada: el render deja de cerrar con la salvedad fija.
    monkeypatch.setattr(service, "_render_markdown", lambda *a, **k: "# Fixture\n")

    with pytest.raises(RuntimeError) as excinfo:
        service.generate(db, "T", stored_evidence_only=True)
    assert str(excinfo.value) == (
        "el memo renderizado no termina con la salvedad fija: no se genera una tesis sin cierre"
    )
    engine.dispose()


def test_serie_historica_unidades_distintas_declaran_y_margen_sd():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for year in range(2021, 2026):
        _fact(db, company, "revenue", year, 1000)
        ebit = _fact(db, company, "operating_income", year, 200)
        ebit.unit = "EUR"
    db.commit()
    md = ThesisService()._history_markdown(db, company)
    # Monedas mezcladas: se declara y el margen queda s/d (no se inventa).
    assert "USD/EUR (unidades distintas)" in md
    assert "| s/d |" in md
    engine.dispose()


# --- F: contratesis (escenarios + al menos 3 riesgos + salir mal sin empeorar) ---


def _render_con_riesgos(risks) -> str:
    company = _company()
    company.special_risks = risks
    return ThesisService()._render_markdown(
        company,
        {},
        {"passed": True, "source_coverage_score": 100, "unsupported_claims": 0},
        {},
        long_term_model={"status": "ok", "persistence": {"version": 1}},
        version=1,
        hypothesis="Hipotesis.",
        catalysts=[],
        invalidation_criteria=["Un criterio."],
        scenario_probabilities=None,
    )


def _seccion_15(md: str) -> str:
    return md.split("## 15. Bear / Base / Bull", 1)[1].split("## 16.", 1)[0]


def test_contratesis_enumera_los_riesgos_registrados():
    md = _render_con_riesgos(["alpha_risk", "beta_risk", "gamma_risk", "delta_risk"])
    section = _seccion_15(md)
    assert "\nContratesis:\n" in section
    # Numerados desde 1, todos los registrados (via term_es), no solo tres.
    assert "- Riesgo 1: alpha risk\n- Riesgo 2: beta risk\n" in section
    assert "- Riesgo 3: gamma risk\n- Riesgo 4: delta risk" in section
    assert "el listón pide al menos 3" not in section  # el listón está cubierto


def test_contratesis_tres_riesgos_justos_no_avisa():
    md = _render_con_riesgos(["alpha_risk", "beta_risk", "gamma_risk"])
    section = _seccion_15(md)
    assert "el listón pide al menos 3" not in section  # 3 cumple el listón


def test_contratesis_declara_hueco_si_hay_menos_de_tres_riesgos():
    md = _render_con_riesgos(["alpha_risk"])
    section = _seccion_15(md)
    assert "alpha risk" in section  # lo registrado se muestra igualmente
    assert "el listón pide al menos 3" in section  # y el hueco se declara


def test_contratesis_sin_riesgos_registrados_avisa():
    md = _render_con_riesgos([])
    section = _seccion_15(md)
    assert "Sin riesgos específicos registrados en la ingesta.\n" in section
    assert "el listón pide al menos 3" in section
    assert (
        "La ingesta registra 0 riesgos específicos; el listón pide al menos 3: "
        "hueco declarado, pendiente de la lectura de la sección Risk Factors "
        "del último 10-K." in section
    )


def test_contratesis_incluye_salir_mal_sin_que_la_empresa_empeore():
    md = _render_con_riesgos(["a", "b", "c"])
    section = _seccion_15(md)
    assert (
        "La tesis sale mal sin que la empresa empeore si el mercado deja de "
        "pagar el múltiplo que paga hoy (de-rating): el precio cae aunque los "
        "resultados mejoren. Este riesgo no depende de la ejecución de la "
        "compañía." in section
    )


def test_contratesis_riesgos_en_blanco_no_cuentan():
    md = _render_con_riesgos(["", "", " ", "\t"])  # vacios y solo-blancos
    section = _seccion_15(md)
    assert "- Riesgo" not in section  # ningun "Riesgo N" vacio
    assert "La ingesta registra 0 riesgos específicos" in section


def test_contratesis_riesgos_none_no_se_pintan():
    md = _render_con_riesgos([None, "x_risk", "y_risk"])
    section = _seccion_15(md)
    assert "None" not in section
    assert "La ingesta registra 2 riesgos específicos" in section


def test_contratesis_riesgos_duplicados_cuentan_una_vez():
    md = _render_con_riesgos(["a", "a", "a"])
    section = _seccion_15(md)
    assert section.count("- Riesgo") == 1  # deduplicado tras term_es
    assert "La ingesta registra 1 riesgos específicos" in section


def test_contratesis_exactamente_dos_riesgos_avisa():
    md = _render_con_riesgos(["a", "b"])
    section = _seccion_15(md)
    assert section.count("- Riesgo") == 2
    assert "el listón pide al menos 3" in section  # 2 no cumple el listón


# --- D: multiplo ajustado con motivo (junto a lo que exige el precio) ---


def _seed_fcf_shares(db, company, fcf=300, shares=100, year=2025):
    _fact(db, company, "free_cash_flow", year, fcf)
    _fact(db, company, "shares_diluted", year, shares)
    db.commit()


def test_multiplo_ajustado_con_cifras_trazadas():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)  # FCF/accion = 3
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db,
        company,
        {
            "base_value": 60,
            "current_price": 45,
            "value_currency": "USD",
            "reverse_dcf": {"status": "ok", "required_revenue_growth": 0.08},
        },
    )
    assert "15,0x" in md  # precio 45 / FCF por accion 3
    assert "20,0x" in md  # valor base 60 / FCF por accion 3 (el ajustado)
    assert "8,0 %" in md  # motivo: el crecimiento que descuenta el precio
    engine.dispose()


def test_multiplo_ajustado_sin_fcf_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no disponible" in md
    assert "x" not in md.split("no disponible")[1]  # ningun multiplo inventado
    engine.dispose()


def test_multiplo_ajustado_fcf_negativo_no_inventa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company, fcf=-50)
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no disponible" in md  # multiplo negativo no se publica como cifra
    engine.dispose()


def test_multiplo_ajustado_sin_acciones_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, 300)
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no disponible" in md
    engine.dispose()


def test_seccion_14_muestra_el_multiplo_cuando_hay_linea():
    md = _render(adjusted_multiple_line="Múltiplo ajustado de prueba: 20,0x.")
    section = md.split("## 14. DCF inverso", 1)[1].split("## 15.", 1)[0]
    assert "Múltiplo ajustado de prueba: 20,0x." in section


def test_seccion_14_sin_multiplo_mantiene_aviso_honesto():
    md = _render(adjusted_multiple_line=None)
    section = md.split("## 14. DCF inverso", 1)[1].split("## 15.", 1)[0]
    assert "no disponible" in section or "pendiente" in section


# --- D: fronteras y texto exacto del multiplo ajustado ---


def test_multiplo_ajustado_texto_exacto_completo():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    md = ThesisService()._adjusted_multiple_line(
        db,
        company,
        {
            "base_value": 60,
            "current_price": 45,
            "value_currency": "USD",
            "reverse_dcf": {"status": "ok", "required_revenue_growth": 0.08},
        },
    )
    assert md == (
        "Con el FCF reportado y las acciones diluidas de 2025, el FCF por "
        "acción es 3,00: el precio actual paga 15,0x y el valor base "
        "equivale a 20,0x (múltiplo ajustado). Motivo del ajuste: el "
        "precio descuenta un crecimiento de ingresos del 8,0 % anual "
        "(DCF inverso); el múltiplo ajustado expresa el valor base del "
        "modelo en múltiplos del mismo FCF reportado para comparar precio "
        "y valor en la misma unidad."
    )
    engine.dispose()


def test_multiplo_ajustado_sin_crecimiento_requerido_motivo_sin_cifra():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert md.endswith(
        "Motivo del ajuste: el múltiplo ajustado expresa el valor base "
        "del modelo en múltiplos del FCF reportado de hoy."
    )
    assert "anual (DCF inverso)" not in md
    engine.dispose()


def test_multiplo_ajustado_valor_base_invalido_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    service = ThesisService()
    for bad in (None, 0, -1, "60"):
        md = service._adjusted_multiple_line(db, company, {"base_value": bad, "current_price": 45})
        assert md == (
            "Múltiplo ajustado no disponible: falta el valor base de la valoración (hueco declarado)."
        ), bad
    engine.dispose()


def test_multiplo_ajustado_precio_invalido_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    service = ThesisService()
    for bad in (None, 0, -1, "45"):
        md = service._adjusted_multiple_line(db, company, {"base_value": 60, "current_price": bad})
        assert md == (
            "Múltiplo ajustado no disponible: falta el precio de mercado en la valoración (hueco declarado)."
        ), bad
    engine.dispose()


def test_multiplo_ajustado_solo_acciones_falta_fcf():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "shares_diluted", 2025, 100)
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert md == (
        "Múltiplo ajustado no disponible: falta el FCF reportado en la "
        "ingesta (hueco declarado, no estimado)."
    )
    engine.dispose()


def test_multiplo_ajustado_solo_fcf_falta_acciones():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, 300)
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert md == (
        "Múltiplo ajustado no disponible: falta las acciones diluidas "
        "en la ingesta (hueco declarado, no estimado)."
    )
    engine.dispose()


def test_multiplo_ajustado_ambos_ausentes_texto_exacto():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert md == (
        "Múltiplo ajustado no disponible: falta el FCF reportado y las "
        "acciones diluidas en la ingesta (hueco declarado, no estimado)."
    )
    engine.dispose()


def test_multiplo_ajustado_fcf_cero_o_acciones_no_positivas():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    service = ThesisService()
    for fcf, shares in ((0, 100), (300, 0), (300, -100)):
        FinancialFact.__table__.delete()
        db.query(FinancialFact).delete()
        _seed_fcf_shares(db, company, fcf=fcf, shares=shares)
        md = service._adjusted_multiple_line(
            db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
        )
        assert md.startswith(
            "Múltiplo ajustado no disponible: el FCF reportado de 2025 no es positivo y finito"
        ), (fcf, shares)
    engine.dispose()


def test_multiplo_ajustado_fronteras_uno_son_validas():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company, fcf=1, shares=1)
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 1, "current_price": 1, "value_currency": "USD"}
    )
    assert "1,0x" in md and "no disponible" not in md
    engine.dispose()


def test_multiplo_ajustado_trimestre_no_contamina_el_anual():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)  # FY, ids bajos
    _fact(db, company, "free_cash_flow", 2025, 999999, quarter="Q1")
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "15,0x" in md  # gana el FY reportado, no el Q1 mas reciente
    engine.dispose()


def test_multiplo_ajustado_ejercicio_marcado_annual():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, 300, quarter="ANNUAL")
    _fact(db, company, "shares_diluted", 2025, 100, quarter="ANNUAL")
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "15,0x" in md
    engine.dispose()


def test_multiplo_ajustado_sin_marca_de_trimestre():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, 300, quarter=None)
    _fact(db, company, "shares_diluted", 2025, 100, quarter=None)
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "15,0x" in md
    engine.dispose()


def test_multiplo_ajustado_fcf_no_positivo_texto_exacto():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company, fcf=0)
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert md == (
        "Múltiplo ajustado no disponible: el FCF reportado de 2025 no es "
        "positivo y finito o las acciones diluidas no lo son; el múltiplo "
        "carece de sentido económico (hueco declarado)."
    )
    engine.dispose()


def test_multiplo_ajustado_otra_compania_no_contamina():
    engine, db = _make_db()
    mine = _company()
    other = _company()
    other.ticker = "O"
    db.add_all([mine, other])
    db.flush()
    _seed_fcf_shares(db, other)  # datos solo de otra compania
    md = ThesisService()._adjusted_multiple_line(
        db, mine, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no disponible" in md
    engine.dispose()


def test_multiplo_ajustado_solo_no_reportados_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for metric, value in (("free_cash_flow", 300), ("shares_diluted", 100)):
        fact = _fact(db, company, metric, 2025, value)
        fact.is_reported = False
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no disponible" in md
    engine.dispose()


def test_multiplo_ajustado_fuente_seed_no_cuenta():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, 300, source_type="seed")
    _fact(db, company, "shares_diluted", 2025, 100, source_type="seed")
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no disponible" in md
    engine.dispose()


def test_multiplo_ajustado_sin_ejercicio_fiscal_no_cuenta():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    for metric, value in (("free_cash_flow", 300), ("shares_diluted", 100)):
        fact = _fact(db, company, metric, 2025, value)
        fact.fiscal_year = None
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no disponible" in md
    engine.dispose()


def test_multiplo_ajustado_trimestre_vacio_cuenta_como_anual():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, 300, quarter="")
    _fact(db, company, "shares_diluted", 2025, 100, quarter="")
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "15,0x" in md
    engine.dispose()


# --- D: divisas, finitud y ejercicio (reservas del auditor) ---


def test_multiplo_ajustado_divisa_distinta_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    fcf = db.query(FinancialFact).filter_by(metric="free_cash_flow").one()
    fcf.unit = "CNY"
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert md == (
        "Múltiplo ajustado no disponible: el FCF está en CNY y el precio "
        "en USD; mezclar divisas invalida el múltiplo (hueco declarado)."
    )
    engine.dispose()


def test_multiplo_ajustado_sin_moneda_de_valoracion_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    md = ThesisService()._adjusted_multiple_line(db, company, {"base_value": 60, "current_price": 45})
    assert md == (
        "Múltiplo ajustado no disponible: la valoración no declara la "
        "moneda del precio; no se puede homologar con la del FCF (hueco "
        "declarado)."
    )
    engine.dispose()


def test_multiplo_ajustado_no_finitos_ni_bool():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    service = ThesisService()
    for bad in (float("nan"), float("inf"), True):
        md = service._adjusted_multiple_line(
            db, company, {"base_value": bad, "current_price": 45, "value_currency": "USD"}
        )
        assert "falta el valor base" in md, bad
        md = service._adjusted_multiple_line(
            db, company, {"base_value": 60, "current_price": bad, "value_currency": "USD"}
        )
        assert "falta el precio de mercado" in md, bad
    engine.dispose()


def test_multiplo_ajustado_reverse_insufficient_sin_cifra_en_motivo():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    md = ThesisService()._adjusted_multiple_line(
        db,
        company,
        {
            "base_value": 60,
            "current_price": 45,
            "value_currency": "USD",
            "reverse_dcf": {"status": "insufficient", "required_revenue_growth": 0.08},
        },
    )
    assert "8,0 %" not in md
    assert md.endswith(
        "Motivo del ajuste: el múltiplo ajustado expresa el valor base "
        "del modelo en múltiplos del FCF reportado de hoy."
    )
    engine.dispose()


def test_multiplo_ajustado_fcf_varios_ejercicios_gana_el_reciente():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2023, 500)
    _fact(db, company, "free_cash_flow", 2025, 300)
    _fact(db, company, "shares_diluted", 2025, 100)
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "de 2025" in md and "3,00" in md  # gana el FCF de 2025, no el de 2023
    engine.dispose()


def test_multiplo_ajustado_ejercicios_distintos_avisa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, 300)
    _fact(db, company, "shares_diluted", 2024, 100)
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert md == (
        "Múltiplo ajustado no disponible: el FCF reportado es de 2025 y "
        "las acciones diluidas de 2024; mezclar ejercicios distintos "
        "distorsiona el múltiplo (hueco declarado)."
    )
    engine.dispose()


def test_multiplo_ajustado_fcf_infinito_no_se_publica():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "free_cash_flow", 2025, Decimal("Infinity"))
    _fact(db, company, "shares_diluted", 2025, 100)
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "no es positivo y finito" in md
    engine.dispose()
# --- B: >=2 comparables con cifra y fuente (seccion 12) ---


def _peer_company(db, ticker, industry="Application Software"):
    peer = _company()
    peer.ticker = ticker
    peer.name = f"{ticker} Co"  # nombre distinto: si no, el selector lo excluye como mismo emisor
    peer.industry = industry
    db.add(peer)
    db.flush()
    return peer


def _seed_peer_facts(db, peer, revenue=1000, ebit=250, year=2025):
    _fact(db, peer, "market_cap", year, 1000)
    _fact(db, peer, "revenue", year, revenue)
    _fact(db, peer, "operating_income", year, ebit)
    db.commit()


def test_comparables_dos_con_cifra_y_fuente():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1, ebit=300)  # margen 30,0 %
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)  # margen 10,0 %
    md = ThesisService()._comparables_markdown(db, target)
    assert md.startswith(
        "Comparables por misma industria o sector con factor común: "
        "2 con margen operativo trazado de 2 seleccionados; se muestran "
        "2.\n"
        "| Comparable | Margen operativo | Periodo | Fuente |"
    )
    assert "| P1 | 30,0 % | FY2025 | SEC |" in md
    assert "| P2 | 10,0 % | FY2025 | SEC |" in md
    assert "no ofrece" not in md
    engine.dispose()


def test_comparables_uno_solo_avisa():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    md = ThesisService()._comparables_markdown(db, target)
    assert "ofrece 1 comparables" in md and "al menos 2" in md
    assert "| P1 |" not in md  # con menos de 2 no se publica contraste
    engine.dispose()


def test_comparables_cero_avisa():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    md = ThesisService()._comparables_markdown(db, target)
    assert "ofrece 0 comparables" in md and "al menos 2" in md
    engine.dispose()


def test_comparables_par_sin_datos_no_cuenta():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1, ebit=300)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    _peer_company(db, "P3")  # sin hechos: no es muestra
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P1 |" in md and "| P2 |" in md and "| P3 |" not in md
    engine.dispose()


def test_seccion_12_muestra_comparables_cuando_hay_tabla():
    md = _render(
        comparables_markdown="| Comparable | Margen operativo | Periodo | Fuente |\n| P1 | 30,0 % | FY2025 | SEC |"
    )
    section = md.split("## 12. Competencia y foso", 1)[1].split("## 13.", 1)[0]
    assert "| P1 | 30,0 % | FY2025 | SEC |" in section


def test_seccion_12_sin_comparables_aviso_honesto():
    md = _render(comparables_markdown=None)
    section = md.split("## 12. Competencia y foso", 1)[1].split("## 13.", 1)[0]
    assert "no disponible" in section or "pendiente" in section


def test_comparables_cap_tres_filas():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    for ticker, ebit in (("P1", 300), ("P2", 100), ("P3", 200), ("P4", 400)):
        peer = _peer_company(db, ticker)
        _seed_peer_facts(db, peer, ebit=ebit)
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P1 |" in md and "| P2 |" in md and "| P3 |" in md
    assert "| P4 |" not in md  # el liston muestra 3, nunca mas
    engine.dispose()


def test_comparables_tabla_texto_exacto():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1, ebit=300)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    md = ThesisService()._comparables_markdown(db, target)
    assert md == (
        "Comparables por misma industria o sector con factor común: "
        "2 con margen operativo trazado de 2 seleccionados; se muestran "
        "2.\n"
        "| Comparable | Margen operativo | Periodo | Fuente |\n"
        "| --- | --- | --- | --- |\n"
        "| P1 | 30,0 % | FY2025 | SEC |\n"
        "| P2 | 10,0 % | FY2025 | SEC |"
    )
    engine.dispose()


def test_comparables_aviso_texto_exacto():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    md = ThesisService()._comparables_markdown(db, target)
    assert md == (
        "La ingesta ofrece 1 comparables con margen operativo trazado "
        "(el listón pide al menos 2; seleccionados 1 por misma industria "
        "o sector con factor común): hueco declarado, no se publica "
        "contraste con menos de 2 cifras."
    )
    engine.dispose()


def test_comparables_fuente_con_id_de_documento():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1, ebit=300)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    doc = Document(tenant_id=1, company_id=p1.id, title="10-K P1", source_type="SEC")
    db.add(doc)
    db.flush()
    for fact in db.query(FinancialFact).filter_by(company_id=p1.id).all():
        fact.source_id = doc.id
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    assert f"| P1 | 30,0 % | FY2025 | SEC #{doc.id} |" in md
    assert "| P2 | 10,0 % | FY2025 | SEC |" in md
    engine.dispose()


def test_comparables_dos_fuentes_en_un_par():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1, ebit=300)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    ebit_fact = db.query(FinancialFact).filter_by(company_id=p1.id, metric="operating_income").one()
    ebit_fact.source_type = "EDGAR"
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P1 | 30,0 % | FY2025 | SEC, EDGAR |" in md  # orden por id de hecho
    engine.dispose()


def test_comparables_limite_del_selector_es_seis():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    # Par lejano en tamano pero de la misma industria: elegible, ultimo por
    # puntuacion; con limit=6 del selector queda fuera de la muestra.
    for ticker in ("P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8"):
        peer = _peer_company(db, ticker)
        _seed_peer_facts(db, peer)
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    assert (
        "6 con margen operativo trazado de 6 seleccionados; se muestran 3." in md
    )  # limit=6: 8 elegibles, entran 6
    assert md.count("\n| P") == 3  # exactamente 3 filas de comparables
    engine.dispose()


def test_comparables_cinco_con_dato_se_muestran_tres():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    for ticker in ("P1", "P2", "P3", "P4", "P5"):
        peer = _peer_company(db, ticker)
        _seed_peer_facts(db, peer)
    md = ThesisService()._comparables_markdown(db, target)
    assert "5 con margen operativo trazado de 5 seleccionados; se muestran 3." in md
    engine.dispose()


def test_comparables_fuente_seed_no_es_muestra():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    p3 = _peer_company(db, "P3")
    _seed_peer_facts(db, p3, ebit=200)
    for fact in db.query(FinancialFact).filter_by(company_id=p2.id).all():
        fact.source_type = "seed"
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P2 |" not in md  # P2 no cuenta: la cifra era de seed
    assert "| P1 |" in md and "| P3 |" in md  # los validos tras el seed cuentan
    engine.dispose()


def test_comparables_hechos_no_reportados_no_son_muestra():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    p3 = _peer_company(db, "P3")
    _seed_peer_facts(db, p3, ebit=200)
    for fact in db.query(FinancialFact).filter_by(company_id=p2.id).all():
        fact.is_reported = False
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P2 |" not in md
    assert "| P1 |" in md and "| P3 |" in md
    engine.dispose()


def test_comparables_margen_atipico_etiquetado():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=2500)  # margen del 250 %: atipico
    md = ThesisService()._comparables_markdown(db, target)
    assert "250,0 % (atípico:" in md  # etiquetado, nunca lectura normal
    engine.dispose()


def test_comparables_status_no_ok_con_valor_no_es_muestra(monkeypatch):
    from app.services.peer_comparison_service import PeerComparisonService

    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2)
    ok_ids = [fact.id for fact in db.query(FinancialFact).filter_by(company_id=p2.id).all()]

    def fake_compare(self, db, company, **kwargs):
        return {
            "peer_count": 2,
            "peer_count_selected": 2,
            "companies": [
                {
                    "ticker": target.ticker,
                    "is_target": True,
                    "metrics": {
                        "operating_margin": {
                            "status": "ok",
                            "value": "0.25",
                            "period": "FY2025",
                            "source_fact_ids": [],
                        }
                    },
                },
                {
                    "ticker": "P2",
                    "is_target": False,
                    "metrics": {
                        "operating_margin": {
                            "status": "unavailable",
                            "value": "0.10",
                            "period": "FY2025",
                            "source_fact_ids": ok_ids,
                            "atypical": None,
                        }
                    },
                },
                {
                    "ticker": "P1",
                    "is_target": False,
                    "metrics": {
                        "operating_margin": {
                            "status": "ok",
                            "value": "0.30",
                            "period": "FY2025",
                            "source_fact_ids": ok_ids,
                            "atypical": None,
                        }
                    },
                },
            ],
        }

    monkeypatch.setattr(PeerComparisonService, "compare", fake_compare)
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P2 |" not in md  # status no-ok no cuenta aunque traiga valor
    assert "ofrece 1 comparables" in md  # el valido posterior si cuenta (no se rompe el bucle)
    engine.dispose()


def test_comparables_ok_sin_valor_no_es_muestra(monkeypatch):
    from app.services.peer_comparison_service import PeerComparisonService

    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)

    def fake_compare(self, db, company, **kwargs):
        return {
            "peer_count": 2,
            "peer_count_selected": 2,
            "companies": [
                {
                    "ticker": target.ticker,
                    "is_target": True,
                    "metrics": {
                        "operating_margin": {
                            "status": "ok",
                            "value": "0.25",
                            "period": "FY2025",
                            "source_fact_ids": [],
                        }
                    },
                },
                {
                    "ticker": "P1",
                    "is_target": False,
                    "metrics": {
                        "operating_margin": {
                            "status": "ok",
                            "value": "0.30",
                            "period": "FY2025",
                            "source_fact_ids": [],
                            "atypical": None,
                        }
                    },
                },
                {
                    "ticker": "P9",
                    "is_target": False,
                    "metrics": {
                        "operating_margin": {
                            "status": "ok",
                            "value": None,
                            "period": "FY2025",
                            "source_fact_ids": [],
                            "atypical": None,
                        }
                    },
                },
            ],
        }

    monkeypatch.setattr(PeerComparisonService, "compare", fake_compare)
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P9 |" not in md  # valor ausente no cuenta aunque el status diga ok
    engine.dispose()


def test_comparables_documento_no_registrado_se_declara():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1, ebit=300)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    for fact in db.query(FinancialFact).filter_by(company_id=p1.id).all():
        fact.source_id = 999999  # no existe tal documento
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    assert "SEC (documento #999999 no registrado)" in md


# --- PR de seguimiento: reservas #7025, #7026, #7027 ---


def test_contratesis_espacios_al_final_no_inflan_el_conteo():
    company = _company()
    company.special_risks = ["alpha risk", "alpha risk ", "beta risk"]
    md = ThesisService()._contratesis_markdown(company)
    assert "registra 2 riesgos" in md  # "alpha risk " es duplicado tras strip


def test_contratesis_entradas_no_str_se_normalizan():
    company = _company()
    company.special_risks = [5, "beta risk", "gamma risk"]
    md = ThesisService()._contratesis_markdown(company)
    assert "- Riesgo 1: 5" in md  # coaccion a str, nunca pinta el objeto
    assert "registra 3 riesgos" not in md  # 3 validos: sin aviso de hueco


def test_history_sin_tenant_con_auth_requerida_falla_cerrado(monkeypatch):
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "revenue", 2025, 1000)
    db.commit()
    db.info.pop("tenant_id")  # sin contexto de tenant
    monkeypatch.setattr(get_settings(), "research_auth_required", True)
    with pytest.raises(RuntimeError, match="Tenant context"):
        ThesisService()._history_markdown(db, company)
    engine.dispose()


def test_history_sin_tenant_en_desarrollo_legado_no_falla():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _fact(db, company, "revenue", 2025, 1000)
    db.commit()
    db.info.pop("tenant_id")
    md = ThesisService()._history_markdown(db, company)  # dev/test: legado sin scope
    assert "1.000" in md
    engine.dispose()


def test_multiplo_ajustado_divisa_en_minuscula_casa():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    fcf = db.query(FinancialFact).filter_by(metric="free_cash_flow").one()
    fcf.unit = "usd"
    db.commit()
    md = ThesisService()._adjusted_multiple_line(
        db, company, {"base_value": 60, "current_price": 45, "value_currency": "USD"}
    )
    assert "15,0x" in md  # usd == USD tras normalizar
    engine.dispose()


def test_multiplo_ajustado_crecimiento_bool_no_es_cifra():
    engine, db = _make_db()
    company = _company()
    db.add(company)
    db.flush()
    _seed_fcf_shares(db, company)
    md = ThesisService()._adjusted_multiple_line(
        db,
        company,
        {
            "base_value": 60,
            "current_price": 45,
            "value_currency": "USD",
            "reverse_dcf": {"status": "ok", "required_revenue_growth": True},
        },
    )
    assert "100,0 %" not in md
    assert md.endswith(
        "Motivo del ajuste: el múltiplo ajustado expresa el valor base "
        "del modelo en múltiplos del FCF reportado de hoy."
    )
    engine.dispose()


def test_comparables_cifra_mezclada_con_seed_no_es_muestra():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    p3 = _peer_company(db, "P3")
    _seed_peer_facts(db, p3, revenue=1000, ebit=900)
    # El margen de P3 descansa en revenue SEC + operating_income seed:
    # un solo hecho no real invalida la cifra entera, no basta "alguno valido".
    for fact in db.query(FinancialFact).filter_by(company_id=p3.id, metric="operating_income").all():
        fact.source_type = "seed"
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P3 |" not in md  # la cifra mezclada no se publica como SEC
    assert "90,0 %" not in md
    assert "2 con margen operativo trazado de 3 seleccionados; se muestran 2." in md
    engine.dispose()


def test_comparables_cabecera_cuenta_solo_validos_antes_del_cap():
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)
    for ticker in ("P3", "P4"):
        peer = _peer_company(db, ticker)
        _seed_peer_facts(db, peer)
        for fact in db.query(FinancialFact).filter_by(company_id=peer.id).all():
            fact.source_type = "seed"
    db.commit()
    md = ThesisService()._comparables_markdown(db, target)
    # 4 seleccionados con cifra, pero solo 2 validos: la cabecera no cuenta
    # como trazados los pares cuya cifra se descarta.
    assert "2 con margen operativo trazado de 4 seleccionados; se muestran 2." in md
    assert "| P1 |" in md and "| P2 |" in md
    assert "| P3 |" not in md and "| P4 |" not in md
    engine.dispose()


def test_comparables_ok_sin_source_fact_ids_no_es_muestra(monkeypatch):
    # Reserva A2 de #7033: guarda `or not fact_ids` — una metrica ok sin
    # hechos origen no puede publicarse (no hay fuente que mostrar).
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    p1 = _peer_company(db, "P1")
    _seed_peer_facts(db, p1)
    p2 = _peer_company(db, "P2")
    _seed_peer_facts(db, p2, ebit=100)

    from app.services.peer_comparison_service import PeerComparisonService

    real_compare = PeerComparisonService.compare

    def fake_compare(self, db_, company, limit=6, metrics=None):
        result = real_compare(self, db_, company, limit=limit, metrics=metrics)
        for row in result["companies"]:
            if row["ticker"] == "P2":
                row["metrics"]["operating_margin"]["source_fact_ids"] = []
        return result

    monkeypatch.setattr(PeerComparisonService, "compare", fake_compare)
    md = ThesisService()._comparables_markdown(db, target)
    assert "| P2 |" not in md  # sin hechos origen no es muestra
    assert "| P1 |" not in md  # con menos de 2 validos se declara el hueco
    assert "hueco declarado" in md
    engine.dispose()


def test_comparables_filas_ordenadas_por_ticker(monkeypatch):
    # Reserva A2 de #7033: la tabla sale ordenada por ticker (sorted), con
    # independencia del orden en que el selector devuelve los pares. El
    # selector se fuerza a devolver el orden invertido: sin el sorted de la
    # salida la tabla saldria PZ, PM, PA.
    engine, db = _make_db()
    target = _company()
    db.add(target)
    db.flush()
    _seed_peer_facts(db, target)
    for ticker in ("PZ", "PA", "PM"):
        peer = _peer_company(db, ticker)
        _seed_peer_facts(db, peer)

    from app.services.peer_comparison_service import PeerComparisonService

    real_compare = PeerComparisonService.compare

    def reversed_compare(self, db_, company, limit=6, metrics=None):
        result = real_compare(self, db_, company, limit=limit, metrics=metrics)
        result["companies"] = list(reversed(result["companies"]))
        return result

    monkeypatch.setattr(PeerComparisonService, "compare", reversed_compare)
    md = ThesisService()._comparables_markdown(db, target)
    filas = [line for line in md.splitlines() if line.startswith("| P")]
    assert [line.split("|")[1].strip() for line in filas] == ["PA", "PM", "PZ"]
    engine.dispose()

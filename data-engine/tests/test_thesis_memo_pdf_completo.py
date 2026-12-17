"""Memo de tesis completo para PDF: posicion/peso, sensibilidad, fuentes y metadatos.

La descarga del propio usuario lleva su posicion y peso en cartera (solo con
contexto de tenant), la sensibilidad es aritmetica etiquetada sobre cifras
persistidas, las fuentes llevan cita exacta y enlace, y los metadatos de
portada solo viajan cuando la ruta pide la variante PDF. Sin esas opciones
(conocimiento/audio) nada de eso aparece: la cartera es privada.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    Claim,
    ClaimEvidence,
    Company,
    Document,
    Portfolio,
    Position,
    SourceAudit,
    ThesisSection,
    ThesisVersion,
)
from app.models.entities import FundamentalModelVersion
from app.services.thesis_memo import build_memo_markdown
from app.valuation.margin_convention import MARGIN_OF_SAFETY_CONVENTION

TABLES = [
    Company.__table__,
    ThesisVersion.__table__,
    ThesisSection.__table__,
    Claim.__table__,
    ClaimEvidence.__table__,
    SourceAudit.__table__,
    FundamentalModelVersion.__table__,
    Portfolio.__table__,
    Position.__table__,
    Document.__table__,
]


def _db(with_position: bool = True):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=TABLES)
    db = Session(engine)
    db.info["tenant_id"] = 1
    company = Company(
        ticker="ITX.MC", name="Inditex", exchange="BME", currency="EUR",
        sector="Consumo", industry="Textil", company_type="standard",
        valuation_model="multiples", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    other = Company(
        ticker="SAN.MC", name="Santander", exchange="BME", currency="EUR",
        sector="Banca", industry="Banca", company_type="standard",
        valuation_model="multiples", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add_all([company, other])
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=3, status="published", rating="hold",
        thesis_markdown="# Tesis\n\n## 1. Resumen\nTexto.",
        executive_summary="Resumen.", hypothesis="Hipotesis.",
        catalysts=[], invalidation_criteria=["Margen bajo."],
        scenario_probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25},
        bear_value=Decimal("40"), base_value=Decimal("50"),
        bull_value=Decimal("60"), expected_value=Decimal("50"),
        current_price=Decimal("55"), margin_of_safety=Decimal("-0.1"),
        data_confidence_score=90, source_coverage_score=85,
        red_team_score=70, valuation_risk_score=65,
        input_fingerprint="huella-1",
        valuation_basis={
            "price_as_of": "2026-12-11",
            "margin_of_safety_convention": MARGIN_OF_SAFETY_CONVENTION,
        },
    )
    thesis.created_at = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
    thesis.updated_at = thesis.created_at
    db.add(thesis)
    db.flush()
    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="t",
        algorithm_version="t", framework_key="multiples", horizon_years=5,
        status="ok", publishable=True, input_fingerprint="huella-1",
        forecast_fingerprint="f", market_snapshot_fingerprint="m",
        valuation_snapshot_fingerprint="v",
    ))
    claim = Claim(company_id=company.id, thesis_version_id=thesis.id,
                  statement="Ventas de 39.864 millones.", claim_type="thesis")
    db.add(claim)
    db.flush()
    evidence = ClaimEvidence(
        claim_id=claim.id, source_url="https://example.com/resultados",
        source_tier="primary", summary="Nota oficial",
        quote="Las ventas crecieron un 3,2%",
    )
    evidence.created_at = datetime(2026, 12, 12, 9, 5, tzinfo=UTC)
    evidence.updated_at = evidence.created_at
    db.add(evidence)
    if with_position:
        portfolio = Portfolio(name="Principal", base_currency="EUR")
        db.add(portfolio)
        db.flush()
        db.add_all([
            Position(
                portfolio_id=portfolio.id, company_id=company.id,
                quantity=Decimal("100"), average_cost=Decimal("40"),
                market_price=Decimal("55"), market_value=Decimal("5500"),
                currency="EUR", base_currency="EUR",
                market_value_native=Decimal("5500"),
                market_value_base=Decimal("5500"),
                unrealized_pnl_base=Decimal("1500"),
                as_of=date(2026, 12, 11),
                statement_as_of=date(2026, 12, 1),
            ),
            Position(
                portfolio_id=portfolio.id, company_id=other.id,
                quantity=Decimal("10"), average_cost=Decimal("4"),
                market_price=Decimal("4.5"), market_value=Decimal("45"),
                currency="EUR", base_currency="EUR",
                market_value_native=Decimal("4500"),
                market_value_base=Decimal("4500"),
                as_of=date(2026, 12, 11),
            ),
        ])
    db.commit()
    return db, company, thesis


def test_memo_completo_posicion_peso_sensibilidad_fuentes_y_metadatos():
    db, company, thesis = _db()
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    # Posicion y peso: 5.500 / (5.500 + 4.500) = 55,00 %.
    assert "## Posición y peso en cartera" in memo
    assert "| Cantidad | 100 |" in memo
    assert "| Peso en cartera | 55,00 % |" in memo
    assert "Fecha del extracto" in memo
    # Sensibilidad derivada: 40/55-1 = -27,3 %; contribuciones 10+25+15 = 50.
    assert "### Sensibilidad de escenarios (derivada)" in memo
    assert "| Bajista | 40,00 EUR | 25 % | -27,3 % | 10,00 EUR |" in memo
    assert "Suma de contribuciones: 50,00 EUR" in memo
    # Fuentes: bibliografía numerada con cita exacta, nivel en español y enlace.
    assert "1. [primaria]" in memo
    assert "Ventas de 39.864 millones." in memo
    assert "«Las ventas crecieron un 3,2%»" in memo
    assert "[fuente](https://example.com/resultados)" in memo
    assert "(registrada el 12 dic 2026)" in memo
    # Metodologia + disclaimer bilingue.
    assert "## Metodología y límites" in memo
    assert "Not financial advice" in memo
    # Metadatos de portada para el PDF.
    assert "<!-- gerarai-pdf:{" in memo
    assert '"ticker":"ITX.MC"' in memo
    assert '"margin_of_safety":-0.1' in memo


def test_sin_opciones_no_hay_posicion_ni_metadatos():
    """Conocimiento/audio usan el memo por defecto: la cartera no viaja."""
    db, company, thesis = _db()
    memo = build_memo_markdown(db, company, thesis)
    assert "Posición y peso en cartera" not in memo
    assert "gerarai-pdf" not in memo
    # La sensibilidad si: es aritmetica de la propia tesis, sin datos privados.
    assert "Sensibilidad de escenarios (derivada)" in memo


def test_sin_posicion_se_declara_y_sin_tenant_no_se_lee_cartera():
    db, company, thesis = _db(with_position=False)
    memo = build_memo_markdown(db, company, thesis, include_position=True)
    assert "Sin posición registrada en ITX.MC" in memo

    db2, company2, thesis2 = _db()
    db2.info.pop("tenant_id", None)
    # Sin tenant: o se declara no disponible o la lectura falla cerrada
    # (tenant_filters); en ningun caso sale la posicion de nadie.
    try:
        memo2 = build_memo_markdown(db2, company2, thesis2, include_position=True)
    except RuntimeError:
        memo2 = ""
    assert "Peso en cartera |" not in memo2
    assert "55,00 %" not in memo2


def test_borrador_no_lleva_posicion_ni_cifras_en_metadatos():
    db, company, thesis = _db()
    memo = build_memo_markdown(
        db, company, thesis, draft=True, include_position=True, pdf_metadata=True
    )
    assert "Posición y peso en cartera" not in memo
    assert '"price":null' in memo
    assert '"rating":null' in memo
    assert "Sensibilidad de escenarios" not in memo


def _seed_expert_panel(db, company, thesis):
    """Corrida persistida del panel: otra versión borrador + sección expert_team."""
    panel_thesis = ThesisVersion(
        company_id=company.id, version=4, status="draft", rating="watch",
        thesis_markdown="# Equipo de expertos", executive_summary="Panel.",
        input_fingerprint="panel-1",
    )
    panel_thesis.created_at = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    panel_thesis.updated_at = panel_thesis.created_at
    db.add(panel_thesis)
    db.flush()
    section = ThesisSection(
        thesis_version_id=panel_thesis.id, company_id=company.id,
        section_key="expert_team", title="Equipo de expertos",
        body="Veredicto del equipo.", status="draft", order_index=850,
        metadata_={
            "source": "expert_team", "workflow_run_id": 77,
            "verdict": {"source": "judge", "label": "positive",
                        "rationale": "La evidencia fundamental pesa más."},
            "judge_timed_out": False,
            "validated_claims": 3, "dropped_claims": 1,
            "experts": [
                {"name": "fundamental", "status": "ok", "stance": "positive",
                 "summary": "Márgenes sólidos.",
                 "claims": [{"text": "Margen bruto del 58,3 %.", "citations": ["s1"]}],
                 "dropped": [{"text": "Sin cita.", "reason": "no_citation"}]},
                {"name": "risk", "status": "ok", "stance": "negative",
                 "summary": "Valoración exigente.",
                 "claims": [{"text": "PER de 29,4 veces.", "citations": ["s1"]}],
                 "dropped": []},
            ],
            "sources": [{"id": "s1", "title": "Resultados FY2025",
                         "url": "https://example.com/resultados", "date": "2026-03-11"}],
            "conflicts": [{"type": "stance", "positive": ["fundamental"],
                           "negative": ["risk"]}],
        },
    )
    section.created_at = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    section.updated_at = section.created_at
    db.add(section)
    db.commit()
    return panel_thesis


def test_v2_catalizadores_completos_y_reglas_medibles():
    db, company, thesis = _db()
    thesis.catalysts = [
        {"label": "Resultados FY2026", "date": "2027-03-10", "confirmed": True,
         "time": "time-pre-market", "eps_forecast": 2.1, "fiscal_label": "FY2026",
         "url": "https://example.com/agenda"},
        {"label": "Próximo informe (estimado)", "date": "2027-06-03",
         "estimated": True, "basis": "cadencia de informes"},
        {"label": "Subvención oficial", "date": "2027-01-15",
         "amount": "12 M€", "source": "official_catalyst"},
    ]
    thesis.invalidation_rules = [
        {"metric": "precio", "operator": ">", "threshold": 50,
         "description": "El precio supera el valor base."},
        {"metric": "metrica:roic", "operator": "<", "threshold": 0.08,
         "description": None},
    ]
    db.commit()
    memo = build_memo_markdown(db, company, thesis)
    assert "| 10 mar 2027 | Resultados FY2026 | confirmado |" in memo
    assert "antes de la apertura" in memo
    assert "BPA estimado 2,10" in memo
    assert "[fuente](https://example.com/agenda)" in memo
    assert "| 3 jun 2027 | Próximo informe (estimado) | estimado |" in memo
    assert "importe 12 M€" in memo
    # Reglas medibles en tabla.
    assert "### Reglas medibles que vigila GerarAI" in memo
    assert "| precio | > | 50 | El precio supera el valor base. |" in memo
    assert "| roic | < | 0,08 | — |" in memo
    # Gráfico de escenarios emitido con las cifras persistidas.
    assert "```gerarai-chart" in memo
    assert '"values": [40.0, 50.0, 60.0, 50.0]' in memo


def test_v2_fuentes_join_documento_sin_duplicar():
    db, company, thesis = _db()
    doc = Document(
        company_id=company.id, title="Resultados consolidados FY2025",
        source_type="IR", source_url="https://example.com/doc",
        published_at=datetime(2026, 3, 11, tzinfo=UTC),
    )
    db.add(doc)
    db.flush()
    # Evidencia como la de la generación: document_id sin source_url ni quote.
    claim2 = Claim(company_id=company.id, thesis_version_id=thesis.id,
                   statement="Caja neta de 10.958 millones.", claim_type="thesis")
    db.add(claim2)
    db.flush()
    db.add(ClaimEvidence(claim_id=claim2.id, document_id=doc.id,
                         source_tier="official", summary="Nota"))
    claim3 = Claim(company_id=company.id, thesis_version_id=thesis.id,
                   statement="Beneficio neto de 6.220 millones.", claim_type="thesis")
    db.add(claim3)
    db.flush()
    db.add(ClaimEvidence(claim_id=claim3.id, document_id=doc.id,
                         source_tier="official", summary="Nota",
                         quote="El beneficio neto se incrementó un 6,0%"))
    db.commit()
    memo = build_memo_markdown(db, company, thesis)
    # Bibliografía numerada: la fuente del documento aparece una sola vez
    # con sus dos afirmaciones; la de URL directa es otra entrada.
    assert memo.count("**Resultados consolidados FY2025**") == 1
    assert "publicado el 11 mar 2026" in memo
    assert "[fuente](https://example.com/doc)" in memo
    assert "Caja neta de 10.958 millones." in memo
    assert "«El beneficio neto se incrementó un 6,0%»" in memo
    assert "1. [primaria]" in memo
    assert "2. [oficial]" in memo


def test_v2_grupo_expertos_presente_ausente_y_con_puerta():
    db, company, thesis = _db()
    # Sin corrida: se declara, no se inventa.
    memo = build_memo_markdown(db, company, thesis, include_expert_panel=True)
    assert "## Grupo de expertos" in memo
    assert "Sin corrida del panel registrada" in memo
    # Sin la opción (conocimiento/audio): ni sección ni declaración.
    memo_default = build_memo_markdown(db, company, thesis)
    assert "Grupo de expertos" not in memo_default

    _seed_expert_panel(db, company, thesis)
    memo = build_memo_markdown(db, company, thesis, include_expert_panel=True)
    assert "Última corrida persistida del panel: 12 dic 2026" in memo
    assert "borrador no aprobado" in memo
    assert "Veredicto del juez: **a favor**." in memo
    assert "La evidencia fundamental pesa más." in memo
    assert "| Fundamental | a favor | respondió | 1 | 1 |" in memo
    assert "| Riesgo | en contra | respondió | 1 | 0 |" in memo
    assert "Margen bruto del 58,3 %. [1]" in memo
    assert "Fundamental a favor y Riesgo en contra." in memo
    assert "1. Resultados FY2025 (11 mar 2026)" in memo
    # La sección genérica no duplica el panel y el borrador no lo lleva.
    assert "### Equipo de expertos" not in memo
    memo_draft = build_memo_markdown(
        db, company, thesis, draft=True, include_expert_panel=True)
    assert "Grupo de expertos" not in memo_draft
    assert "Veredicto del juez" not in memo_draft


def test_v2_dedupe_analisis_y_fail_open():
    db, company, thesis = _db()
    thesis.thesis_markdown = (
        "# Tesis\n\n"
        "## 1. Resumen ejecutivo\nResumen duplicado.\n\n"
        "## 2. Hipótesis\nHipótesis duplicada.\n\n"
        "## 4. Últimos resultados\nResultados reales.\n\n"
        "## 3. Modelo de negocio\nNegocio real.\n\n"
        "## 15. Bear / Base / Bull\nEscenarios duplicados.\n\n"
        "## 17. Qué invalidaría la tesis\nInvalidación duplicada.\n\n"
        "## 20. Fuentes\nInventario de ingesta.\n\n"
        "## Salvedad\nEsto no es recomendación.\n"
    )
    db.commit()
    memo = build_memo_markdown(db, company, thesis)
    assert "Resumen duplicado." not in memo
    assert "Hipótesis duplicada." not in memo
    assert "Escenarios duplicados." not in memo
    assert "Invalidación duplicada." not in memo
    assert "Apartado «1. Resumen ejecutivo» del texto persistido: ver «Resumen ejecutivo»" in memo
    assert "### 20. Cobertura de ingesta" in memo
    # Reorden profesional: negocio (3) antes que resultados (4); salvedad al final.
    assert memo.index("### 3. Modelo de negocio") < memo.index("### 4. Últimos resultados")
    assert memo.index("### Salvedad") > memo.index("### 20. Cobertura de ingesta")

    # Fail-open: título que no casa exacto se imprime entero y no se reordena.
    thesis.thesis_markdown = (
        "# Tesis\n\n## 4. Últimos resultados\nResultados.\n\n"
        "## 2. Hipótesis de trabajo\nHipótesis distinta que no casa.\n"
    )
    db.commit()
    memo2 = build_memo_markdown(db, company, thesis)
    assert "Hipótesis distinta que no casa." in memo2
    assert "Apartado «2." not in memo2
    assert memo2.index("### 4. Últimos resultados") < memo2.index("### 2. Hipótesis de trabajo")


def test_v2_impacto_en_cartera_por_escenario():
    db, company, thesis = _db()
    memo = build_memo_markdown(db, company, thesis, include_position=True)
    # 100 acciones; cartera total base 10.000; escenarios 40/50/60/50.
    assert "#### Impacto en cartera por escenario (derivado)" in memo
    # Bajista: importe 4.000; peso 4.000/(10.000-5.500+4.000)=47,06 %.
    assert "| Bajista | 40,00 EUR | 4.000,00 EUR | 47,06 % |" in memo
    # Base/esperado: importe 5.000; peso 5.000/9.500=52,63 %.
    assert "| Base | 50,00 EUR | 5.000,00 EUR | 52,63 % |" in memo
    assert "| Alcista | 60,00 EUR | 6.000,00 EUR | 57,14 % |" in memo


@pytest.mark.parametrize("language", ["es", "en"])
@pytest.mark.parametrize("case", ["missing", "mixed", "adr", "partial", "reversed"])
def test_pdf_historico_no_avala_valoraciones_sin_cuadre(language, case):
    db, company, thesis = _db()
    if case == "missing":
        thesis.scenario_probabilities = None
    elif case == "mixed":
        # Los pesos existen, pero 150/220/300 al 20/55/25 dan 226, no 235.
        thesis.bear_value, thesis.base_value, thesis.bull_value = 150, 220, 300
        thesis.scenario_probabilities = {"bear": 0.20, "base": 0.55, "bull": 0.25}
        thesis.expected_value = Decimal("235")
    elif case == "adr":
        # Cuadra por acción ordinaria, no en la unidad impresa (por ADR).
        thesis.valuation_basis = {
            **thesis.valuation_basis, "adr_ratio": 2,
            "listed_share_values": {"bear": 80, "base": 100, "bull": 120, "expected": 119},
        }
    elif case == "partial":
        thesis.scenario_probabilities = {"bear": 0.25, "base": 0.49, "bull": 0.25}
    else:
        thesis.bear_value, thesis.bull_value = thesis.bull_value, thesis.bear_value
    db.commit()
    original = (thesis.expected_value, thesis.scenario_probabilities, thesis.valuation_basis)
    memo = build_memo_markdown(
        db, company, thesis, language=language, include_position=True, pdf_metadata=True,
    )
    meta = json.loads(memo.split("<!-- gerarai-pdf:")[1].split(" -->")[0])
    assert meta["valuation_review"] == ("missing_weights" if case == "missing" else "unreconciled")
    assert meta["expected"] == {"mixed": 235, "adr": 119}.get(case, 50)
    assert meta["price"] == 55 and meta["price_as_of"] == "2026-12-11"
    assert meta["rating"] is None and meta["margin_of_safety"] is None
    assert all(value is None for value in meta["probabilities"].values())
    assert ("Valuation under review" if language == "en" else "Valoración en revisión") in memo
    assert ("Historical expected value" if language == "en" else "Valor esperado histórico") in memo
    assert " · rating " not in memo
    assert "gerarai-chart" not in memo
    assert ("| Expected | pending |" if language == "en" else "| Esperado | pendiente |") in memo
    if case == "mixed":
        # Misma descarga sin los metadatos de PDF: el Markdown tampoco avala el descuadre.
        legacy = build_memo_markdown(db, company, thesis, language=language, include_position=True)
        assert ("Historical expected value: €235.00" if language == "en" else
                "Valor esperado histórico: 235,00 EUR") in legacy
        assert " · rating " not in legacy and "gerarai-pdf" not in legacy
    assert "https://example.com/resultados" in memo
    assert not db.dirty
    assert original == (thesis.expected_value, thesis.scenario_probabilities, thesis.valuation_basis)


@pytest.mark.parametrize(("language", "weight"), [("es", "19,5 %"), ("en", "19.5%")])
def test_pdf_verificado_conserva_pesos_fraccionarios_y_valoracion(language, weight):
    db, company, thesis = _db()
    thesis.scenario_probabilities = {"bear": 0.195, "base": 0.61, "bull": 0.195}
    db.commit()
    memo = build_memo_markdown(db, company, thesis, language=language, pdf_metadata=True)
    meta = json.loads(memo.split("<!-- gerarai-pdf:")[1].split(" -->")[0])
    assert "valuation_review" not in meta and meta["rating"]
    assert meta["expected"] == 50 and meta["margin_of_safety"] == -0.1
    assert meta["probabilities"] == thesis.scenario_probabilities
    assert memo.count(f"| {weight} |") == 4  # Bajista y alcista en tabla y sensibilidad.
    assert "gerarai-chart" in memo


@pytest.mark.parametrize("language", ["es", "en"])
def test_pdf_no_declara_completo_el_veredicto_en_revision(monkeypatch, language):
    from app.services import thesis_memo

    monkeypatch.setattr(thesis_memo, "completeness_gate_enabled", lambda: True)
    db, company, thesis = _db()
    thesis.expected_value = Decimal("57.82")
    db.commit()
    memo = build_memo_markdown(db, company, thesis, language=language, pdf_metadata=True)
    metadata = json.loads(memo.split("<!-- gerarai-pdf:")[1].split(" -->")[0])
    assert metadata["completeness"]["blocks"]["verdict_scenarios"] == "missing"
    assert ("| Verdict and scenario valuation | MISSING:" if language == "en" else
            "| Veredicto y valoración por escenarios | FALTA:") in memo

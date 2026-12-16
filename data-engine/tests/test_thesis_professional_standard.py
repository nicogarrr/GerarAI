"""Estándar profesional de tesis (benchmark) tras flag apagado.

Apagado: memo, PDF y prompt del generador idénticos a los de antes.
Encendido: la puerta de completitud (#8390) pasa de presencia a calidad
—tarjeta de decisión p. 1, dos preguntas, puente EV→equity y dilución,
citas inline por afirmación, kill switches completos, foso falsable,
pre-mortem, bandas, sensibilidad, revisión/caducidad, regla de cartera,
una cifra por métrica y aritmética sellada— y el memo lleva la
plantilla/rúbrica de 11 secciones v7. Sin esos bloques: borrador incompleto.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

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
from app.services import (
    thesis_deep_narrative,
    thesis_memo,
    thesis_pdf_service,
    thesis_professional_standard,
)
from app.services.thesis_completeness import evaluate_thesis_completeness
from app.services.thesis_memo import build_memo_markdown
from app.services.thesis_professional_standard import (
    STANDARD_TEMPLATE,
    professional_standard_prompt_block,
)

TABLES = [
    Company.__table__, ThesisVersion.__table__, ThesisSection.__table__,
    Claim.__table__, ClaimEvidence.__table__, SourceAudit.__table__,
    FundamentalModelVersion.__table__, Portfolio.__table__,
    Position.__table__, Document.__table__,
]

# Presencia completa (#8390) pero calidad ausente: sin tarjeta con
# rúbrica, sin dos preguntas, sin puente, sin citas inline, etc.
PRESENCE_ONLY_MARKDOWN = """# Tesis

## 4b. Últimos resultados
Ventas y beneficio del último ejercicio, con fuente oficial.

## 5. Histórico financiero
Serie de cinco ejercicios de ventas y márgenes.

## 6. Flujo de caja libre
FCF e inversión por ejercicio.

## 7. Balance
Caja neta y deuda por ejercicio.

## 11. Riesgos
Riesgos de divisa, consumo y ejecución.

## 18. Qué vigilar
Hitos: resultados, apertura de tiendas y cuello de capacidad.
"""

PROFESSIONAL_MARKDOWN = """# Tesis

## 1. Tarjeta de decisión
Precio con fecha, esperado y rango, veredicto e invalidación principal.
Confianza con método: rúbrica de confianza publicada por bloques.

## 2. Dos preguntas separadas
Primera: ¿es una empresa valiosa? Segunda: ¿es una oportunidad hoy a
este precio? Qué NO necesita la tesis: no necesita ganar en todas las
categorías. Contratesis mediocre sin catástrofe cuantificada [1].

## 2b. Introducción de la empresa
Esto es la empresa: qué vende, a quién, cadena de valor con quién pone
qué, modelo de negocio y cómo cobra hoy y cómo cobraría [1].

## 3. Historia
Fundación e historia año a año; tabla promesa contra entrega con
retrasos; financiación y dilución histórica; una cicatriz con doble
lectura [1][2].

## 4. Directivos y gobierno
Equipo directivo con trayectoria; consejo con independientes; control
y poder de voto; incentivos y compensación en acciones; insiders y
Form 4; sucesión explícita [3].

La lógica de la empresa: por qué ganaría dinero y qué tiene que
salir bien; qué puede romperlo; y qué significa para la tesis.

## 4b. Últimos resultados
Ventas y beneficio del último ejercicio, con fuente oficial [1].

## 5. Histórico financiero
Serie de cinco ejercicios de ventas y márgenes [2].

## 6. Flujo de caja libre
FCF e inversión por ejercicio [2].

## 7. Balance
Caja neta y deuda por ejercicio [3].

## 8. Producto, clientes y competencia
Producto y segmentos: moda por segmentos y canales; clientes finales y
acuerdos con proveedores que sostienen los ingresos; competencia medida
contra rivales nombrados por cuota y precio [2].

## 9. Situación actual
Situación actual: la noticia fechada 2026-12-10 confirma ventas del
trimestre; las noticias recientes se integran en el relato, no como
lista de titulares [1].

## 10. Finanzas en profundidad
Finanzas por segmentos con margen por segmento; liquidez y caja neta
cuantificadas, runway no aplica con caja neta; deuda neta negativa y
vencimientos por tramo declarados; guía de la empresa publicada y
contrastada con lo entregado [2][3].

## 12. Competencia y foso
Foso como mecanismos falsables: mecanismo de escasez gestionable, con
condición de erosión observable si la reventa cae bajo el precio de
tienda; mecanismo de distribución directa, erosión si el canal mayorista
gana peso. Tabla comparativa con rivales [3].

## 13. Valoración
Puente EV a equity por escenario: EV menos deuda neta futura igual a
equity; waterfall de dilución de acciones nuevas por escenario;
comparables con fuente para los múltiplos. Sensibilidad a ingresos,
margen y descuento; cálculo inverso de qué descuenta el precio.
Bandas de precio: añadir, mantener, recortar y salir según banda.

## 11. Riesgos
Pre-mortem: la inversión salió mal sin catástrofe; cadena de fracaso
mediocre con margen comprimido. Regla de decisión: un amarillo obliga a
revalorar, dos amarillos o un rojo obligan a recortar, el crítico sale.

## 18. Qué vigilar
Cuello de botella marginal de capacidad y estructural de proveedores;
hitos operativos con estado: en curso, ventana de dos trimestres y
dependencia de la apertura de tiendas; catalizadores fechados. Revisión obligatoria tras
resultados; esta versión caduca en la fecha del kill switch principal.
Tamaño máximo de cartera con pérdida tolerable declarada e impacto por
escenario sobre la posición.
"""

KILL_SWITCHES = [
    {"metric": "metrica:margen_bruto", "operator": "<", "threshold": 0.55,
     "source": "resultados trimestrales oficiales", "action": "recortar"},
    {"metric": "precio", "operator": ">", "threshold": 70,
     "source": "cierre de mercado", "action": "salir sin evidencia nueva"},
    {"metric": "metrica:ventas", "operator": "<", "threshold": 0,
     "source": "informe anual", "action": "revalorar en 30 días"},
]

VALUATION_BASIS = {
    "price_as_of": "2026-12-11",
    "lean_seal": {"sha256": "a" * 64, "lean_version": "4.x",
                  "compiled_at": "2026-12-12T10:00:00Z"},
}


def _db(*, markdown=PRESENCE_ONLY_MARKDOWN, claims=3, rules=None, basis=None, quote=True,
        expected=Decimal("50"), margin=Decimal("-0.1"), probs=None):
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
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=3, status="published", rating="hold",
        thesis_markdown=markdown,
        executive_summary="Resumen.", hypothesis="Hipotesis.",
        catalysts=[{"label": "Resultados FY2026", "date": "2027-03-10",
                    "confirmed": True}],
        invalidation_criteria=["Margen bruto bajo el 55 %."],
        invalidation_rules=rules,
        scenario_probabilities=probs or {"bear": 0.25, "base": 0.5, "bull": 0.25},
        bear_value=Decimal("40"), base_value=Decimal("50"),
        bull_value=Decimal("60"), expected_value=expected,
        current_price=Decimal("55"), margin_of_safety=margin,
        data_confidence_score=90, source_coverage_score=85,
        red_team_score=70, valuation_risk_score=65,
        input_fingerprint="huella-1",
        valuation_basis=basis,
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
    for i in range(claims):
        claim = Claim(company_id=company.id, thesis_version_id=thesis.id,
                      statement=f"Afirmación {i}.", claim_type="thesis")
        db.add(claim)
        db.flush()
        db.add(ClaimEvidence(
            claim_id=claim.id, source_url=f"https://example.com/fuente-{i}",
            source_tier="primary", summary="Nota oficial",
            quote="Cita exacta registrada." if quote else None,
        ))
    portfolio = Portfolio(name="Principal", base_currency="EUR")
    db.add(portfolio)
    db.flush()
    db.add(Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("100"), average_cost=Decimal("40"),
        market_price=Decimal("55"), market_value=Decimal("5500"),
        currency="EUR", base_currency="EUR",
        market_value_native=Decimal("5500"),
        market_value_base=Decimal("5500"),
        unrealized_pnl_base=Decimal("1500"),
        as_of=date(2026, 12, 11),
    ))
    db.commit()
    return db, company, thesis


def _enable_standard(monkeypatch):
    monkeypatch.setattr(thesis_memo, "professional_standard_enabled", lambda: True)
    monkeypatch.setattr(
        thesis_pdf_service, "professional_standard_enabled", lambda: True)
    # Aislamiento: el barrido nace encendido desde 2026-12-15.
    monkeypatch.setattr(thesis_memo, "discovery_sweep_enabled", lambda: False)
    monkeypatch.setattr(
        thesis_pdf_service, "discovery_sweep_enabled", lambda: False)
    monkeypatch.setattr(
        thesis_deep_narrative, "professional_standard_enabled", lambda: True)


def test_flag_apagado_y_sin_estandar_en_memo_ni_prompt(monkeypatch):
    monkeypatch.setattr(
        thesis_professional_standard, "get_settings",
        lambda: SimpleNamespace(thesis_professional_standard_enabled=False),
    )
    assert thesis_professional_standard.professional_standard_enabled() is False
    db, company, thesis = _db()
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True)
    assert "Estándar profesional de tesis" not in memo
    assert "Calidad:" not in memo
    assert "BORRADOR INCOMPLETO" not in memo
    request = thesis_deep_narrative._build_request([])
    assert "ESTÁNDAR PROFESIONAL" not in request.messages[0].content


def test_plantilla_once_secciones_v7_y_bloque_de_prompt():
    assert [s.key for s in STANDARD_TEMPLATE] == [
        "decision_card", "company_introduction", "history",
        "management_governance", "product_moat", "finances",
        "bottlenecks_catalysts", "valuation", "risks", "portfolio",
        "follow_up",
    ]
    block = professional_standard_prompt_block().lower()
    for needle in ("dos preguntas", "introducción de la empresa", "historia",
                   "directivos", "puente ev a equity", "kill switches",
                   "pre-mortem", "una sola cifra por métrica", "hueco"):
        assert needle in block


def test_presencia_completa_pero_calidad_incompleta_es_borrador(monkeypatch):
    _enable_standard(monkeypatch)
    # La puerta de presencia sola diría completa; la de calidad no.
    db, company, thesis = _db()
    presence = evaluate_thesis_completeness(
        db, company, thesis, include_position=True)
    assert presence.complete
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True)
    assert "BORRADOR INCOMPLETO" in memo
    assert "estándar profesional" in memo
    assert "## Estándar profesional de tesis (plantilla y rúbrica)" in memo
    assert "| 1. Portada y tarjeta de decisión |" in memo
    raw = memo.split("<!-- gerarai-pdf:", 1)[1].split(" -->", 1)[0]
    meta = json.loads(raw)
    assert meta["completeness"]["complete"] is False
    missing = meta["completeness"]["missing"]
    for key in (
        "quality_decision_card", "quality_two_questions",
        "quality_company_introduction", "quality_history",
        "quality_management_governance", "quality_narrative_style",
        "quality_product_customers_competition",
        "quality_current_situation_news", "quality_finances_depth",
        "quality_bottlenecks_milestones",
        "quality_ev_equity_bridge", "quality_inline_citations",
        "quality_kill_switches", "quality_moat_falsifiable",
        "quality_premortem", "quality_price_bands", "quality_sensitivity",
        "quality_review_expiry", "quality_portfolio_rule",
        "quality_one_figure_consistency", "quality_verified_arithmetic",
    ):
        assert key in missing, key
    # Los bloques de presencia siguen presentes: no se inventan faltantes.
    assert "finances" not in missing and "sources" not in missing


def test_estandar_completo_cierra_sin_rotulo(monkeypatch):
    _enable_standard(monkeypatch)
    db, company, thesis = _db(
        markdown=PROFESSIONAL_MARKDOWN, rules=KILL_SWITCHES,
        basis=dict(VALUATION_BASIS))
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True, quality=True)
    assert report.complete, [(b.key, b.detail_es) for b in report.missing]
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True)
    assert "BORRADOR INCOMPLETO" not in memo
    assert "Bloques núcleo y de calidad del estándar profesional presentes" in memo
    raw = memo.split("<!-- gerarai-pdf:", 1)[1].split(" -->", 1)[0]
    assert json.loads(raw)["completeness"]["complete"] is True


def test_consistencia_caza_aritmetica_que_no_cuadra():
    # Esperado que no es el ponderado (50) y margen con signo cambiado:
    # los errores internos del benchmark, cazados cifra a cifra.
    db, company, thesis = _db(
        markdown=PROFESSIONAL_MARKDOWN, rules=KILL_SWITCHES,
        basis=dict(VALUATION_BASIS),
        expected=Decimal("58"), margin=Decimal("0.1"))
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True, quality=True)
    block = next(b for b in report.blocks
                 if b.key == "quality_one_figure_consistency")
    assert not block.present
    assert "ponderado" in block.detail_es
    assert "margen coherente" in block.detail_es


def test_kill_switch_sin_fuente_ni_accion_no_cierra():
    rules = [{"metric": "precio", "operator": ">", "threshold": 70}] * 3
    db, company, thesis = _db(
        markdown=PROFESSIONAL_MARKDOWN, rules=rules,
        basis=dict(VALUATION_BASIS))
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True, quality=True)
    block = next(b for b in report.blocks if b.key == "quality_kill_switches")
    assert not block.present
    assert "0/3 reglas" in block.detail_es


def test_estandar_solo_enciende_la_puerta_completa_y_el_prompt(monkeypatch):
    _enable_standard(monkeypatch)
    # Puerta de presencia apagada: el estándar solo ya rotula y plantilla.
    monkeypatch.setattr(thesis_memo, "completeness_gate_enabled", lambda: False)
    monkeypatch.setattr(
        thesis_pdf_service, "completeness_gate_enabled", lambda: False)
    db, company, thesis = _db()
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True)
    assert "BORRADOR INCOMPLETO" in memo
    assert "## Estándar profesional de tesis (plantilla y rúbrica)" in memo
    request = thesis_deep_narrative._build_request([])
    assert "ESTÁNDAR PROFESIONAL DE TESIS" in request.messages[0].content
    # PDF backend legado: mismo rótulo, sin posición (no aplica cartera).
    captured = {}

    def fake_build(data, **kwargs):
        captured["data"] = data
        captured["kwargs"] = kwargs
        return b"%PDF-fake"

    monkeypatch.setattr(thesis_pdf_service, "build_thesis_pdf", fake_build)
    monkeypatch.setattr(
        thesis_pdf_service, "_build_decision_summary", lambda *a: ["Resumen."])
    content, _filename = thesis_pdf_service.export_thesis_pdf_for_ticker(db, "ITX.MC")
    assert content == b"%PDF-fake"
    summary = captured["data"].decision_summary
    joined = " ".join(summary)
    assert "BORRADOR INCOMPLETO" in joined
    assert "estándar profesional" in joined
    assert "tarjeta de decisión" in joined


def test_regla_cartera_no_aplica_sin_descarga_del_usuario():
    db, company, thesis = _db(
        markdown=PROFESSIONAL_MARKDOWN, rules=KILL_SWITCHES,
        basis=dict(VALUATION_BASIS))
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=False, quality=True)
    block = next(b for b in report.blocks if b.key == "quality_portfolio_rule")
    assert not block.applicable
    assert "no aplica" in block.detail_es
    assert report.complete, [(b.key, b.detail_es) for b in report.missing]


def test_enlace_sin_cita_exacta_no_respalda_la_afirmacion():
    # Antes bastaba el enlace: las citas exactas se contaban pero no se
    # exigían. Sin cita literal, fuentes y citas inline quedan en falta.
    db, company, thesis = _db(
        markdown=PROFESSIONAL_MARKDOWN, rules=KILL_SWITCHES,
        basis=dict(VALUATION_BASIS), quote=False)
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True, quality=True)
    assert not report.complete
    sources = next(b for b in report.blocks if b.key == "sources")
    assert not sources.present
    assert "0/3 con cita exacta" in sources.detail_es
    inline = next(b for b in report.blocks
                  if b.key == "quality_inline_citations")
    assert not inline.present
    assert "cita exacta" in inline.detail_es


def test_citas_inline_escalan_con_las_afirmaciones():
    # 3 citas distintas ya no cierran una tesis de 30 afirmaciones.
    db, company, thesis = _db(
        markdown=PROFESSIONAL_MARKDOWN, rules=KILL_SWITCHES,
        basis=dict(VALUATION_BASIS), claims=30)
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True, quality=True)
    inline = next(b for b in report.blocks
                  if b.key == "quality_inline_citations")
    assert not inline.present
    assert "mínimo 15 para 30 afirmaciones" in inline.detail_es


def test_sin_situacion_actual_ni_producto_es_borrador():
    markdown = PROFESSIONAL_MARKDOWN.split("## 8. Producto")[0] + \
        "## 12. Competencia y foso" + \
        PROFESSIONAL_MARKDOWN.split("## 12. Competencia y foso", 1)[1]
    db, company, thesis = _db(
        markdown=markdown, rules=KILL_SWITCHES, basis=dict(VALUATION_BASIS))
    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True, quality=True)
    missing = {b.key for b in report.missing}
    assert "quality_current_situation_news" in missing
    assert "quality_finances_depth" in missing

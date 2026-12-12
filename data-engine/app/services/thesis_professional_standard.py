"""Estándar profesional de tesis GerarAI: plantilla, rúbrica y puerta de calidad.

Benchmark 2026-12-12 (referencias Idafe/Hermès, nota oficial Hermès y BN,
contra nuestra v4; ejemplo v5 ASTS): lo que separa una tesis profesional de
un resumen bonito no es la extensión, es que la decisión se pueda auditar
en la primera página y que cada afirmación, cada puente de valoración y
cada regla de actuación estén escritos con su fuente, su umbral y su
acción. Este módulo convierte ese benchmark en estándar del generador:

- ``STANDARD_TEMPLATE``: las 12 secciones de la plantilla, en orden, con
  los elementos obligatorios de cada una. Se imprime en el memo (tras
  flag) como rúbrica visible y se inyecta como instrucción en la
  narrativa profunda del generador (tras el mismo flag).
- ``evaluate_professional_standard``: amplía la puerta de completitud
  (#8390) de presencia a calidad. La puerta de presencia comprueba que
  hay veredicto, finanzas, fuentes, hitos, riesgos y posición; esta
  comprueba que esos bloques cumplen el estándar (tarjeta de decisión,
  dos preguntas, puente EV→equity con dilución, citas inline por
  afirmación, kill switches completos, foso falsable, pre-mortem,
  bandas, sensibilidad, revisión/caducidad, regla de cartera,
  consistencia una-cifra-por-métrica y aritmética sellada). Sin esos
  bloques el documento es «borrador incompleto», igual que sin los
  bloques núcleo: se declara, no se rellena.

Tras flag apagado por defecto (``THESIS_PROFESSIONAL_STANDARD_ENABLED``):
apagado, ningún consumidor cambia (ni memo, ni PDF, ni prompt). Encendido,
la evaluación de calidad se suma a la de presencia aunque la puerta de
presencia esté apagada: encender el estándar es encender la puerta
completa. Solo se evalúa lo persistido en la versión; nada se recalcula
salvo la aritmética de consistencia sobre cifras persistidas (probabili-
dades, esperado ponderado, margen), que es exactamente lo que se audita.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import Claim, ClaimEvidence, Company, Position, ThesisSection, ThesisVersion
from app.services.thesis_completeness import CompletenessBlock, _headings, _norm
from app.services.thesis_lean_seal import lean_seal_of, seal_sha256


def professional_standard_enabled() -> bool:
    """Flag del estándar; apagado = comportamiento actual idéntico."""
    return bool(getattr(get_settings(), "thesis_professional_standard_enabled", False))


@dataclass(frozen=True)
class TemplateSection:
    """Una sección de la plantilla profesional y sus elementos obligatorios."""

    key: str
    title_es: str
    title_en: str
    requires_es: str
    requires_en: str


# Orden del ejemplo v5 (benchmark): decisión primero, evidencia después,
# cartera y seguimiento al final. Cada sección responde una pregunta.
STANDARD_TEMPLATE: tuple[TemplateSection, ...] = (
    TemplateSection(
        "decision_card", "1. Tarjeta de decisión (página 1)", "1. Decision card (page 1)",
        "precio con fecha y mercado, valor esperado y rango de escenarios, rentabilidad "
        "implícita, veredicto, peso real, tamaño máximo, bandas de precio, invalidación "
        "principal, revisión/caducidad y confianza con rúbrica publicada",
        "price with date and market, expected value and scenario range, implied return, "
        "verdict, actual weight, maximum size, price bands, main invalidation, "
        "review/expiry and confidence with a published rubric",
    ),
    TemplateSection(
        "two_questions", "2. La pregunta precio contra valor", "2. The price-versus-value question",
        "dos preguntas separadas (¿empresa valiosa? ≠ ¿oportunidad hoy a este precio?), "
        "qué tiene que pasar en orden, qué NO necesita la tesis y contratesis mediocre "
        "sin catástrofe cuantificada",
        "two separate questions (valuable company? ≠ opportunity today at this price?), "
        "what must happen in order, what the thesis does NOT need, and a quantified "
        "mediocre counter-thesis without catastrophe",
    ),
    TemplateSection(
        "business_accounting", "3. Qué vende y cómo leer su contabilidad",
        "3. What it sells and how to read its accounting",
        "modelo de negocio con conductores físicos (volumen × precio × mix) y qué métrica "
        "manda y cuáles engañan en esta empresa antes de valorar",
        "business model with physical drivers (volume × price × mix) and which metric "
        "rules and which mislead in this company before valuing it",
    ),
    TemplateSection(
        "moat", "4. Foso: mecanismos falsables y competencia medida",
        "4. Moat: falsifiable mechanisms and measured competition",
        "cada ventaja como mecanismo causal con su condición de erosión observable y "
        "tabla comparativa cuantitativa con lo no comparable declarado",
        "each advantage as a causal mechanism with its observable erosion condition and "
        "a quantitative comparison table with the non-comparable declared",
    ),
    TemplateSection(
        "finances", "5. Finanzas: serie, segmentos, runway y deuda",
        "5. Finances: series, segments, runway and debt",
        "serie histórica en tabla con doble lente (publicado/subyacente), runway en meses "
        "con las dos lecturas, vencimientos por tramo y coste de la dilución (SBC)",
        "historical series in a table with a double lens (reported/underlying), runway in "
        "months with both readings, maturities by tranche and dilution cost (SBC)",
    ),
    TemplateSection(
        "bottlenecks", "6. Cuellos de botella e hitos verificados",
        "6. Bottlenecks and verified milestones",
        "cuello marginal y estructural, hitos con fecha, estado y fuente, y la señal de "
        "que el cuello sigue atascado",
        "marginal and structural bottleneck, milestones with date, state and source, and "
        "the signal that the bottleneck is still stuck",
    ),
    TemplateSection(
        "annual_model", "7. Modelo anual por escenario",
        "7. Annual model per scenario",
        "conductores físicos → ingresos → margen → capex → flujo libre por año y escenario, "
        "con unit economics y huecos físicos declarados",
        "physical drivers → revenue → margin → capex → free cash flow per year and "
        "scenario, with unit economics and declared physical gaps",
    ),
    TemplateSection(
        "valuation_bridge", "8. Valoración: puente completo y sensibilidad",
        "8. Valuation: full bridge and sensitivity",
        "puente EV→equity por escenario con deuda neta futura, waterfall de dilución, "
        "comparables con fuente, descuento único justificado, cálculo inverso (qué "
        "descuenta el precio), descomposición del retorno y sensibilidad/heatmap",
        "EV→equity bridge per scenario with future net debt, dilution waterfall, sourced "
        "comparables, a single justified discount rate, reverse calculation (what the "
        "price discounts), return decomposition and sensitivity/heatmap",
    ),
    TemplateSection(
        "catalysts", "9. Catalizadores con fecha, probabilidad e impacto",
        "9. Catalysts with date, probability and impact",
        "cada catalizador fechado con probabilidad rotulada como juicio e impacto en el "
        "valor esperado si ocurre y si falla",
        "each catalyst dated with probability labelled as judgement and impact on the "
        "expected value if it happens and if it fails",
    ),
    TemplateSection(
        "kill_switches", "10. Kill switches, riesgos y pre-mortem",
        "10. Kill switches, risks and pre-mortem",
        "kill switches con métrica + umbral + fuente + acción + segundo orden, regla de "
        "decisión ante activaciones y pre-mortem con cadenas de fracaso sin catástrofe",
        "kill switches with metric + threshold + source + action + second order, a "
        "decision rule for triggers and a pre-mortem with failure chains without catastrophe",
    ),
    TemplateSection(
        "portfolio", "11. Cartera: impacto, tamaño máximo y bandas",
        "11. Portfolio: impact, maximum size and bands",
        "posición y peso reales, impacto por escenario en divisa base y %, regla de tamaño "
        "máximo con pérdida tolerable declarada, bandas añadir/mantener/recortar/salir, "
        "divisa y fiscalidad",
        "actual position and weight, scenario impact in base currency and %, maximum-size "
        "rule with declared tolerable loss, add/hold/trim/exit bands, currency and tax",
    ),
    TemplateSection(
        "follow_up", "12. Seguimiento, glosario, metodología y fuentes",
        "12. Follow-up, glossary, methodology and sources",
        "qué vigilar, dónde y con qué frecuencia, revisión obligatoria y caducidad de la "
        "versión, glosario llano, metodología con límites y bibliografía enlazada con "
        "citas inline numeradas por afirmación",
        "what to watch, where and how often, mandatory review and version expiry, plain "
        "glossary, methodology with limits and linked bibliography with numbered inline "
        "citations per claim",
    ),
)


def standard_template_lines(*, en: bool = False) -> list[str]:
    """Plantilla/rúbrica visible en el memo (solo con el flag encendido)."""
    if en:
        out = [
            "## Professional thesis standard (template and rubric)",
            "",
            "This report is judged against the GerarAI professional standard "
            "(benchmark 2026-12-12). The template, in order, and what each "
            "section must contain; the quality gate above says which blocks "
            "this version meets and which are missing, with where they were "
            "looked for. A missing block is declared, never filled in.",
            "",
            "| Section | Must contain |",
            "|---|---|",
        ]
        out += [f"| {s.title_en} | {s.requires_en} |" for s in STANDARD_TEMPLATE]
        out.append("")
        return out
    out = [
        "## Estándar profesional de tesis (plantilla y rúbrica)",
        "",
        "Este informe se juzga contra el estándar profesional de GerarAI "
        "(benchmark 2026-12-12). La plantilla, en orden, y lo que cada "
        "sección debe contener; la puerta de calidad de arriba dice qué "
        "bloques cumple esta versión y cuáles faltan, con dónde se "
        "buscaron. Un bloque ausente se declara, nunca se rellena.",
        "",
        "| Sección | Debe contener |",
        "|---|---|",
    ]
    out += [f"| {s.title_es} | {s.requires_es} |" for s in STANDARD_TEMPLATE]
    out.append("")
    return out


def professional_standard_prompt_block() -> str:
    """Instrucción de rúbrica para el generador narrativo (tras flag).

    No cambia el esquema de salida de la narrativa profunda (cuatro
    secciones): exige que dentro de ellas se cubra el estándar y que lo
    que el paquete de hechos no sostiene se declare hueco, no se invente.
    """
    sections = "; ".join(f"{s.title_es}: {s.requires_es}" for s in STANDARD_TEMPLATE)
    return (
        " ESTÁNDAR PROFESIONAL DE TESIS (benchmark GerarAI): la tesis completa "
        "debe poder auditarse contra esta plantilla en orden — "
        + sections
        + ". Dentro de tus secciones cubre expresamente: las dos preguntas "
        "separadas (empresa valiosa no es lo mismo que oportunidad hoy a este "
        "precio); el foso como mecanismos falsables con su condición de "
        "erosión, no como adjetivo; la contratesis mediocre sin catástrofe; "
        "el pre-mortem (cadenas de fracaso plausibles); y qué tendría que "
        "pasar, en orden, para que la tesis gane. Cada afirmación material "
        "se apoya en los fact_ids de su sección (cita por afirmación, nunca "
        "bibliografía huérfana). Puente EV a equity, dilución futura, bandas "
        "de precio, kill switches con métrica, umbral, fuente y acción, "
        "regla de cartera y fecha de revisión/caducidad solo se afirman si "
        "los hechos del paquete los sostienen; si no constan, nómbralos como "
        "hueco concreto en lo_que_no_sabemos en vez de inventarlos. Una sola "
        "cifra por métrica en todo el texto: si dos hechos dan cifras "
        "distintas para la misma métrica, declara la discrepancia en vez de "
        "elegir en silencio."
    )


def _corpus(thesis: ThesisVersion, sections: list[ThesisSection]) -> str:
    """Texto persistido de la versión, normalizado para buscar marcadores."""
    parts = [
        thesis.thesis_markdown or "",
        thesis.hypothesis or "",
        thesis.executive_summary or "",
    ]
    parts += [f"{s.title}\n{s.body or ''}" for s in sections]
    for item in thesis.narrative_sections or []:
        if isinstance(item, dict):
            parts.append(str(item.get("titulo") or ""))
            parts += [str(p) for p in (item.get("parrafos") or [])]
    return _norm("\n".join(parts))


def _has(corpus: str, *needles: str) -> bool:
    return any(needle in corpus for needle in needles)


def _block(key, label_es, label_en, missing_es, missing_en, searched_es, searched_en,
           *, applicable=True, ok_es="cumple el estándar", ok_en="meets the standard"):
    return CompletenessBlock(
        key=key, label_es=label_es, label_en=label_en,
        present=applicable and not missing_es, applicable=applicable,
        detail_es=(ok_es if not applicable or not missing_es
                   else "falta: " + ", ".join(missing_es)),
        detail_en=(ok_en if not applicable or not missing_en
                   else "missing: " + ", ".join(missing_en)),
        searched_es=searched_es, searched_en=searched_en,
    )


def _basis(thesis: ThesisVersion) -> dict:
    return thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}


def _probs(thesis: ThesisVersion) -> dict[str, float] | None:
    probs = thesis.scenario_probabilities or {}
    values = {}
    for key in ("bear", "base", "bull"):
        value = probs.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return None
        values[key] = float(value)
    return values


def _decision_card_block(thesis: ThesisVersion, corpus: str) -> CompletenessBlock:
    missing_es, missing_en = [], []
    rating = (thesis.rating or "").strip()
    if not rating or rating in ("insufficient_data", "blocked", "incomplete_price"):
        missing_es.append("veredicto en la tarjeta")
        missing_en.append("verdict on the card")
    if thesis.current_price is None:
        missing_es.append("precio")
        missing_en.append("price")
    if not _basis(thesis).get("price_as_of"):
        missing_es.append("fecha del precio (price_as_of)")
        missing_en.append("price date (price_as_of)")
    for field, es, en in (
        ("bear_value", "valor bajista", "bear value"),
        ("base_value", "valor base", "base value"),
        ("bull_value", "valor alcista", "bull value"),
        ("expected_value", "valor esperado", "expected value"),
        ("margin_of_safety", "rentabilidad implícita/margen", "implied return/margin"),
    ):
        if getattr(thesis, field) is None:
            missing_es.append(es)
            missing_en.append(en)
    if not (thesis.invalidation_criteria or thesis.invalidation_rules):
        missing_es.append("invalidación principal")
        missing_en.append("main invalidation")
    # Confianza con método: un score suelto sin rúbrica es el «85/95/80/35
    # sin método» que el benchmark castiga; se exige la rúbrica en el texto.
    if not _has(corpus, "confianza con metodo", "rubrica de confianza",
                "confidence rubric", "confidence with method"):
        missing_es.append("confianza con rúbrica publicada")
        missing_en.append("confidence with a published rubric")
    return _block(
        "quality_decision_card",
        "Calidad: tarjeta de decisión (p. 1)", "Quality: decision card (p. 1)",
        missing_es, missing_en,
        "rating, precio y price_as_of, escenarios, margen, invalidación y rúbrica de "
        "confianza de la versión persistida",
        "the stored version's rating, price and price_as_of, scenarios, margin, "
        "invalidation and confidence rubric",
    )


def _two_questions_block(corpus: str) -> CompletenessBlock:
    missing_es, missing_en = [], []
    if not _has(corpus, "empresa valiosa", "calidad de la empresa", "buena empresa",
                "posicion valiosa", "valuable company", "company quality",
                "dos preguntas"):
        missing_es.append("primera pregunta: ¿empresa valiosa?")
        missing_en.append("first question: valuable company?")
    if not _has(corpus, "oportunidad hoy", "buena inversion hoy", "a este precio",
                "precio de hoy", "opportunity today", "at this price",
                "dos preguntas"):
        missing_es.append("segunda pregunta: ¿oportunidad hoy a este precio?")
        missing_en.append("second question: opportunity today at this price?")
    if not _has(corpus, "que no necesita", "no necesita la tesis", "does not need",
                "not needed"):
        missing_es.append("qué NO necesita la tesis")
        missing_en.append("what the thesis does NOT need")
    return _block(
        "quality_two_questions",
        "Calidad: dos preguntas (empresa vs oportunidad)",
        "Quality: two questions (company vs opportunity)",
        missing_es, missing_en,
        "análisis, secciones y narrativa persistidos de la versión",
        "the version's stored analysis, sections and narrative",
    )


def _bridge_block(corpus: str) -> CompletenessBlock:
    missing_es, missing_en = [], []
    if not _has(corpus, "puente ev", "puente de valoracion", "ev a equity",
                "ev->equity", "ev to equity", "enterprise value to equity",
                "valor de empresa a", "puente base"):
        missing_es.append("puente EV→equity explícito")
        missing_en.append("explicit EV→equity bridge")
    if not _has(corpus, "deuda neta", "net debt", "caja neta", "net cash"):
        missing_es.append("deuda/caja neta en el puente (no cero implícito)")
        missing_en.append("net debt/cash in the bridge (not implicit zero)")
    if not _has(corpus, "dilucion", "dilution", "waterfall", "acciones nuevas",
                "new shares"):
        missing_es.append("dilución futura (waterfall de acciones)")
        missing_en.append("future dilution (share waterfall)")
    if not _has(corpus, "comparables", "comparable", "multiplos de pares",
                "peer multiples"):
        missing_es.append("comparables con fuente para los múltiplos")
        missing_en.append("sourced comparables for the multiples")
    return _block(
        "quality_ev_equity_bridge",
        "Calidad: puente EV→equity y dilución obligatorios",
        "Quality: mandatory EV→equity bridge and dilution",
        missing_es, missing_en,
        "apartado de valoración del análisis/secciones/narrativa persistidos",
        "the valuation section of the stored analysis/sections/narrative",
    )


def _inline_citations_block(db: Session, thesis: ThesisVersion, corpus: str) -> CompletenessBlock:
    total = db.scalar(
        select(func.count()).select_from(Claim).where(
            Claim.thesis_version_id == thesis.id, *tenant_filters(db, Claim)
        )
    ) or 0
    sourced = db.scalar(
        select(func.count(func.distinct(Claim.id)))
        .select_from(Claim)
        .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            (ClaimEvidence.source_url.is_not(None)) | (ClaimEvidence.document_id.is_not(None)),
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    ) or 0
    evidence = db.scalar(
        select(func.count()).select_from(ClaimEvidence)
        .join(Claim, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            (ClaimEvidence.source_url.is_not(None)) | (ClaimEvidence.document_id.is_not(None)),
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    ) or 0
    refs = {int(n) for n in re.findall(r"\[(\d{1,3})\]", corpus)}
    missing_es, missing_en = [], []
    if total == 0 or sourced < total:
        missing_es.append(f"afirmaciones con fuente enlazable ({sourced}/{total})")
        missing_en.append(f"claims with a linkable source ({sourced}/{total})")
    if len(refs) < 3:
        missing_es.append(f"citas inline numeradas por afirmación ({len(refs)} distintas, mínimo 3)")
        missing_en.append(f"numbered inline citations per claim ({len(refs)} distinct, minimum 3)")
    if refs and evidence and max(refs) > evidence:
        missing_es.append(
            f"citas inline huérfanas (máxima [{max(refs)}] con {evidence} evidencias)")
        missing_en.append(
            f"orphan inline citations (highest [{max(refs)}] with {evidence} evidence rows)")
    return _block(
        "quality_inline_citations",
        "Calidad: citas inline por afirmación", "Quality: inline citations per claim",
        missing_es, missing_en,
        "afirmaciones/evidencias de la versión y marcadores [n] del texto persistido",
        "the version's claims/evidence and [n] markers in the stored text",
        ok_es=f"{sourced}/{total} afirmaciones con fuente y {len(refs)} citas inline distintas",
        ok_en=f"{sourced}/{total} claims sourced and {len(refs)} distinct inline citations",
    )


def _kill_switches_block(thesis: ThesisVersion, corpus: str) -> CompletenessBlock:
    rules = [r for r in (thesis.invalidation_rules or []) if isinstance(r, dict)]

    def complete(rule: dict) -> bool:
        metric = str(rule.get("metric") or "").strip()
        threshold = rule.get("threshold")
        source = str(rule.get("source") or rule.get("fuente") or "").strip()
        action = str(rule.get("action") or rule.get("accion") or "").strip()
        return bool(metric and threshold is not None and source and action)

    complete_rules = [r for r in rules if complete(r)]
    missing_es, missing_en = [], []
    if len(complete_rules) < 3:
        missing_es.append(
            f"kill switches completos métrica+umbral+fuente+acción "
            f"({len(complete_rules)}/{len(rules)} reglas, mínimo 3)")
        missing_en.append(
            f"complete kill switches metric+threshold+source+action "
            f"({len(complete_rules)}/{len(rules)} rules, minimum 3)")
    if not _has(corpus, "regla de decision", "decision rule", "amarillo", "yellow"):
        missing_es.append("regla de decisión ante activaciones (1 amarillo revalora, "
                          "2 amarillos o 1 rojo recorta, crítico sale)")
        missing_en.append("decision rule for triggers (1 yellow revalues, "
                          "2 yellows or 1 red trims, critical exits)")
    return _block(
        "quality_kill_switches",
        "Calidad: kill switches métrica+umbral+fuente+acción",
        "Quality: kill switches metric+threshold+source+action",
        missing_es, missing_en,
        "invalidation_rules estructuradas (metric/threshold/source/action) y regla de "
        "decisión en el texto persistido",
        "structured invalidation_rules (metric/threshold/source/action) and the decision "
        "rule in the stored text",
    )


def _moat_block(corpus: str, headings: list[str]) -> CompletenessBlock:
    missing_es, missing_en = [], []
    if not _has(corpus, "foso", "moat", "ventaja competitiva", "competitive advantage"):
        missing_es.append("apartado de foso")
        missing_en.append("moat section")
    if not _has(corpus, "mecanismo", "mechanism"):
        missing_es.append("foso como mecanismos, no como adjetivo")
        missing_en.append("moat as mechanisms, not as an adjective")
    if not _has(corpus, "erosion", "dejaria de operar", "deja de operar",
                "would stop working", "condicion de ruptura"):
        missing_es.append("condición de erosión observable por mecanismo")
        missing_en.append("observable erosion condition per mechanism")
    return _block(
        "quality_moat_falsifiable",
        "Calidad: foso falsable con erosión", "Quality: falsifiable moat with erosion",
        missing_es, missing_en,
        "encabezados y texto de foso/competencia persistidos",
        "stored moat/competition headings and text",
    )


def _premortem_block(corpus: str) -> CompletenessBlock:
    missing_es, missing_en = [], []
    if not _has(corpus, "pre-mortem", "premortem", "pre mortem"):
        missing_es.append("pre-mortem estructurado")
        missing_en.append("structured pre-mortem")
    if not _has(corpus, "contratesis", "escenario mediocre", "mediocre",
                "sin catastrofe", "sin que haga falta una catastrofe",
                "counter-thesis", "without catastrophe"):
        missing_es.append("contratesis mediocre sin catástrofe cuantificada")
        missing_en.append("quantified mediocre counter-thesis without catastrophe")
    return _block(
        "quality_premortem",
        "Calidad: pre-mortem y contratesis mediocre",
        "Quality: pre-mortem and mediocre counter-thesis",
        missing_es, missing_en,
        "apartado de riesgos/red team del texto persistido",
        "the risks/red-team section of the stored text",
    )


def _price_bands_block(thesis: ThesisVersion, corpus: str) -> CompletenessBlock:
    basis = _basis(thesis)
    structured = basis.get("price_bands") or basis.get("bandas_precio")
    verbs = [v for v in ("anadir", "mantener", "recortar", "salir",
                         "add", "hold", "trim", "exit") if v in corpus]
    has_bands = bool(structured) or (
        _has(corpus, "bandas de precio", "bandas:", "price bands") and len(set(verbs)) >= 3
    )
    missing_es = [] if has_bands else [
        "bandas de precio añadir/mantener/recortar/salir (no veredicto binario)"]
    missing_en = [] if has_bands else [
        "add/hold/trim/exit price bands (not a binary verdict)"]
    return _block(
        "quality_price_bands",
        "Calidad: bandas de precio", "Quality: price bands",
        missing_es, missing_en,
        "valuation_basis.price_bands o bandas en el texto persistido",
        "valuation_basis.price_bands or bands in the stored text",
    )


def _sensitivity_block(corpus: str) -> CompletenessBlock:
    drivers = [d for d in ("ingresos", "margen", "descuento", "dilucion",
                           "probabilidades", "multiplo", "revenue", "margin",
                           "discount", "dilution", "probabilities", "multiple")
               if d in corpus]
    missing_es, missing_en = [], []
    if not _has(corpus, "sensibilidad", "sensitivity", "heatmap"):
        missing_es.append("análisis de sensibilidad")
        missing_en.append("sensitivity analysis")
    if len(set(drivers)) < 2:
        missing_es.append("sensibilidad sobre al menos dos conductores del modelo")
        missing_en.append("sensitivity over at least two model drivers")
    if not _has(corpus, "que descuenta el precio", "calculo inverso",
                "what the price discounts", "reverse calculation", "reverse dcf",
                "dcf inverso"):
        missing_es.append("cálculo inverso: qué descuenta el precio")
        missing_en.append("reverse calculation: what the price discounts")
    return _block(
        "quality_sensitivity",
        "Calidad: sensibilidad y cálculo inverso",
        "Quality: sensitivity and reverse calculation",
        missing_es, missing_en,
        "apartado de valoración del texto persistido",
        "the valuation section of the stored text",
    )


def _review_block(thesis: ThesisVersion, corpus: str) -> CompletenessBlock:
    basis = _basis(thesis)
    catalysts = [c for c in (thesis.catalysts or []) if isinstance(c, dict)]
    dated = [c for c in catalysts if str(c.get("date") or c.get("when") or "").strip()]
    missing_es, missing_en = [], []
    if not dated:
        missing_es.append("calendario de catalizadores fechados")
        missing_en.append("dated catalyst calendar")
    if not (basis.get("review_date") or basis.get("next_review")
            or _has(corpus, "revision obligatoria", "mandatory review",
                    "proxima revision", "next review")):
        missing_es.append("fecha/evento de revisión obligatoria")
        missing_en.append("mandatory review date/event")
    if not (basis.get("expiry_date") or basis.get("expires_at")
            or _has(corpus, "caduca", "caducidad", "expiry", "expires")):
        missing_es.append("caducidad de esta versión")
        missing_en.append("expiry of this version")
    return _block(
        "quality_review_expiry",
        "Calidad: calendario de revisión y caducidad",
        "Quality: review calendar and expiry",
        missing_es, missing_en,
        "catalizadores fechados, valuation_basis review/expiry y texto de seguimiento",
        "dated catalysts, valuation_basis review/expiry and follow-up text",
    )


def _portfolio_rule_block(db: Session, company: Company, thesis: ThesisVersion,
                          corpus: str, *, include_position: bool) -> CompletenessBlock:
    searched_es = "posiciones del usuario y regla de tamaño en el texto/valuation_basis"
    searched_en = "the user's positions and the sizing rule in the text/valuation_basis"
    if not include_position:
        return _block(
            "quality_portfolio_rule",
            "Calidad: regla de cartera", "Quality: portfolio rule",
            ["no aplica"], ["not applicable"], searched_es, searched_en,
            applicable=False,
            ok_es="no aplica a esta descarga (no se lee ninguna cartera)",
            ok_en="not applicable to this download (no portfolio is read)",
        )
    missing_es, missing_en = [], []
    if session_tenant_id(db) is None:
        missing_es.append("contexto de usuario para leer la posición")
        missing_en.append("user context to read the position")
        positions = []
    else:
        positions = [
            p for p in db.scalars(
                select(Position).where(
                    Position.company_id == company.id, *tenant_filters(db, Position)
                )
            ).all() if p.quantity
        ]
    basis = _basis(thesis)
    if not (basis.get("max_weight") or basis.get("tamano_maximo")
            or _has(corpus, "tamano maximo", "peso maximo", "maximum size",
                    "max weight", "regla de tamano", "sizing rule")):
        missing_es.append("regla de tamaño máximo")
        missing_en.append("maximum-size rule")
    if positions and not _has(corpus, "perdida tolerable", "tolerable loss",
                               "impacto en cartera", "portfolio impact",
                               "impacto por escenario"):
        missing_es.append("impacto por escenario / pérdida tolerable declarada")
        missing_en.append("scenario impact / declared tolerable loss")
    if not positions and not _has(corpus, "seguimiento", "watchlist", "sin posicion"):
        missing_es.append("declaración de seguimiento sin posición")
        missing_en.append("watchlist declaration with no position")
    return _block(
        "quality_portfolio_rule",
        "Calidad: regla de cartera", "Quality: portfolio rule",
        missing_es, missing_en, searched_es, searched_en,
    )


def _consistency_block(thesis: ThesisVersion) -> CompletenessBlock:
    """Una cifra por métrica: la aritmética persistida tiene que cuadrar.

    Es el verificador cifra a cifra que caza los errores internos del
    benchmark (probabilidades que no suman, esperado que no es el
    ponderado, margen con signo cambiado, escenarios desordenados).
    Tolerancias de redondeo declaradas; fuera de ellas es discrepancia.
    """
    missing_es, missing_en = [], []
    probs = _probs(thesis)
    values = {}
    for key, field in (("bear", "bear_value"), ("base", "base_value"),
                       ("bull", "bull_value")):
        raw = getattr(thesis, field)
        values[key] = float(raw) if raw is not None else None
    if probs is None:
        missing_es.append("probabilidades bajista/base/alcista persistidas")
        missing_en.append("stored bear/base/bull probabilities")
    elif not 0.98 <= sum(probs.values()) <= 1.02:
        missing_es.append(f"probabilidades que sumen 100 % (suman {sum(probs.values()):.2f})")
        missing_en.append(f"probabilities summing to 100% (they sum {sum(probs.values()):.2f})")
    if None not in values.values() and not (
        values["bear"] <= values["base"] <= values["bull"]  # type: ignore[operator]
    ):
        missing_es.append("escenarios ordenados bajista ≤ base ≤ alcista")
        missing_en.append("ordered scenarios bear ≤ base ≤ bull")
    expected = float(thesis.expected_value) if thesis.expected_value is not None else None
    if probs is not None and None not in values.values() and expected is not None:
        weighted = sum(probs[k] * values[k] for k in probs)  # type: ignore[operator]
        tolerance = max(abs(expected) * 0.01, 0.05)
        if abs(weighted - expected) > tolerance:
            missing_es.append(
                f"valor esperado = ponderado por probabilidad "
                f"({expected:.2f} frente a {weighted:.2f})")
            missing_en.append(
                f"expected value = probability-weighted "
                f"({expected:.2f} vs {weighted:.2f})")
    price = float(thesis.current_price) if thesis.current_price is not None else None
    margin = float(thesis.margin_of_safety) if thesis.margin_of_safety is not None else None
    if price and expected and margin is not None:
        conventions = ((expected - price) / expected, expected / price - 1)
        if min(abs(margin - c) for c in conventions) > 0.02:
            missing_es.append(
                f"margen coherente con precio y esperado ({margin:.3f} frente a "
                f"{conventions[0]:.3f} en (V-P)/V)")
            missing_en.append(
                f"margin consistent with price and expected ({margin:.3f} vs "
                f"{conventions[0]:.3f} under (V-P)/V)")
    if price is not None and not _basis(thesis).get("price_as_of"):
        missing_es.append("un solo precio con fecha (price_as_of)")
        missing_en.append("a single dated price (price_as_of)")
    return _block(
        "quality_one_figure_consistency",
        "Calidad: consistencia, una cifra por métrica",
        "Quality: consistency, one figure per metric",
        missing_es, missing_en,
        "probabilidades, escenarios, esperado, precio y margen persistidos "
        "(aritmética de verificación, tolerancia de redondeo 1 %)",
        "stored probabilities, scenarios, expected value, price and margin "
        "(verification arithmetic, 1% rounding tolerance)",
    )


def _arithmetic_seal_block(thesis: ThesisVersion) -> CompletenessBlock:
    seal = lean_seal_of(thesis)
    if seal is not None:
        return _block(
            "quality_verified_arithmetic",
            "Calidad: aritmética verificada (sello Lean)",
            "Quality: verified arithmetic (Lean seal)",
            [], [],
            "sello Lean persistido en valuation_basis.lean_seal",
            "Lean seal stored in valuation_basis.lean_seal",
            ok_es=(f"sello Lean compilado (SHA-256 {seal_sha256(seal)}): aritmética y "
                   "lógica verificadas, supuestos a la vista"),
            ok_en=(f"compiled Lean seal (SHA-256 {seal_sha256(seal)}): arithmetic and "
                   "logic verified, assumptions in plain sight"),
        )
    return _block(
        "quality_verified_arithmetic",
        "Calidad: aritmética verificada (sello Lean)",
        "Quality: verified arithmetic (Lean seal)",
        ["sello de aritmética verificada (Lean) compilado; la consistencia interna "
         "no es una prueba"],
        ["compiled verified-arithmetic (Lean) seal; internal consistency is not a proof"],
        "sello Lean persistido en valuation_basis.lean_seal",
        "Lean seal stored in valuation_basis.lean_seal",
    )


def evaluate_professional_standard(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    *,
    sections: list[ThesisSection] | None = None,
    include_position: bool = False,
) -> tuple[CompletenessBlock, ...]:
    """Bloques de calidad del estándar sobre lo persistido; no escribe nada."""
    if sections is None:
        sections = list(
            db.scalars(
                select(ThesisSection)
                .where(ThesisSection.thesis_version_id == thesis.id)
                .order_by(ThesisSection.order_index, ThesisSection.id)
            ).all()
        )
    corpus = _corpus(thesis, sections)
    headings = _headings(thesis, sections)
    return (
        _decision_card_block(thesis, corpus),
        _two_questions_block(corpus),
        _bridge_block(corpus),
        _inline_citations_block(db, thesis, corpus),
        _kill_switches_block(thesis, corpus),
        _moat_block(corpus, headings),
        _premortem_block(corpus),
        _price_bands_block(thesis, corpus),
        _sensitivity_block(corpus),
        _review_block(thesis, corpus),
        _portfolio_rule_block(db, company, thesis, corpus,
                              include_position=include_position),
        _consistency_block(thesis),
        _arithmetic_seal_block(thesis),
    )

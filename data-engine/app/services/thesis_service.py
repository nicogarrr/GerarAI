"""Thesis generation with evidence fingerprinting and honest insufficient-data handling."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session, object_session

from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models import (
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FinancialFact,
    FundamentalModelVersion,
    MarketPrice,
    SourceAudit,
    ThesisVersion,
)
from app.services.claim_drift import NOT_SOURCE_TYPES, claim_drift_metadata
from app.services.claim_scope import supersede_claims_of
from app.services.company_resolver import resolve_company
from app.services.framework_terms_es import framework_term_es
from app.services.inferred_input_service import validate as validate_inferred
from app.services.long_term_model_service import LongTermModelService
from app.services.memo_text_es import (
    date_es,
    industry_es,
    money_thesis,
    number_es,
    percent_es,
    primary_question_es,
    sector_es,
    term_es,
    unit_es,
)
from app.services.number_format import format_compact_es
from app.services.source_auditor import SourceAuditor
from app.services.source_hierarchy_service import classify_source
from app.services.text_clip import clip_words
from app.services.thesis_context import library_evidence_identity, retrieve_thesis_context
from app.services.thesis_deep_narrative import (
    deterministic_narrative,
    is_sin_datos,
    maybe_deep_narrative,
)
from app.services.thesis_invalidation_rules import (
    RULES_ORIGIN_KEY,
    rules_for_valuation,
)
from app.services.thesis_narrative_llm import evidence_sections
from app.services.thesis_news_narrative import prepare_news_narrative, sin_datos
from app.services.thesis_provenance import (
    build_inputs_provenance,
    classify_origin,
    inputs_provenance_from_snapshot,
)
from app.services.ticker_ownership_signals import ownership_fact_lines, ownership_markdown
from app.services.valuation_service import ValuationService
from app.valuation.engines.base import (
    MODEL_VERSION,
    margin_of_safety_from_upside,
    margin_of_safety_reference,
)
from app.valuation.financial_snapshot import FinancialSnapshotBuilder
from app.valuation.margin_convention import MARGIN_OF_SAFETY_CONVENTION
from app.valuation.moat_framework import empty_moat_framework

_HORA_ES = {
    "time-pre-market": "antes de la apertura",
    "time-after-hours": "tras el cierre",
    "time-not-supplied": "hora no indicada",
    "before-market": "antes de la apertura",
    "after-market": "tras el cierre",
}


def _hora_es(value: object) -> str:
    return _HORA_ES.get(str(value), str(value))


logger = logging.getLogger(__name__)


def log_narrative_modes(sections: list[dict]) -> None:
    # Counts only. No customer data, ticker, story title, content or provider values.
    counts = dict.fromkeys(("llm", "factual", "static", "unknown"), 0)
    for section in sections:
        mode = section.get("mode")
        counts[mode if isinstance(mode, str) and mode in counts else "unknown"] += 1
    logger.info(
        "thesis.narrative_sections stage=flushed llm=%d factual=%d static=%d unknown=%d",
        counts["llm"], counts["factual"], counts["static"], counts["unknown"],
    )


PROMPT_VERSION = "thesis-render-v6-derived-invalidation-rules"

# Salvedad fija de cierre del memo (liston G del contrato de calidad). La
# anade el codigo, nunca el modelo: no se puede omitir ni reescribir.
SALVEDAD_MEMO_ES = (
    "## Salvedad\n\n"
    "Esto no es recomendación de inversión. Es una síntesis ordenada de "
    "datos verificables con las salvedades indicadas: contrasta las fuentes "
    "y haz tu propio análisis antes de decidir."
)

# Keys de missing_inputs (literales en long_term_model_service) CUBIERTAS por
# un input presente-excluido. La métrica excluida y la key de missing viven en
# espacios de nombres distintos (metric «revenue» vs key «no_revenue_reported»)
# y la resta literal nunca las empareja: la tarjeta pediría como ausente un
# dato presente-no-utilizable (contradicción 0presente→faltante). Solo se
# cubre «no_revenue_reported»: revenue excluido implica ingresos REPORTADOS
# no utilizables (0/no positivos/no finitos en el ancla), que es exactamente
# esa key. «annual_revenue_missing» (solo trimestrales) y
# «revenue_history_two_periods» son ausencias reales distintas y se siguen
# pidiendo. Guarda de sincronía en tests: si el literal se renombra, falla.
_EXCLUDED_COVERS_MISSING: dict[str, frozenset[str]] = {
    "revenue": frozenset({"no_revenue_reported"}),
}


def _split_missing_ask(missing: list, excluded_items: list | None) -> tuple[list, list]:
    """(ausentes reales, presentes-no-utilizables) desde missing + excluidos.

    Empareja la métrica excluida literal Y las keys de missing que cubre
    (_EXCLUDED_COVERS_MISSING). Las presentes se deduplican por métrica."""
    excl = {
        str(e.get("metric")): e
        for e in (excluded_items or [])
        if isinstance(e, dict) and e.get("metric")
    }
    covered: dict[str, str] = {}
    for metric in excl:
        for key in _EXCLUDED_COVERS_MISSING.get(metric, frozenset()):
            covered[key] = metric
    ausentes: list = []
    presentes: list = []
    seen_metrics: set[str] = set()
    for key in missing:
        ks = str(key)
        owner = ks if ks in excl else covered.get(ks)
        if owner is None:
            ausentes.append(key)
        elif owner not in seen_metrics:
            seen_metrics.add(owner)
            presentes.append(excl[owner])
    return ausentes, presentes



_ESTIMATED_METRIC_ES = {
    "net_debt": "Deuda neta",
    "shares_diluted": "Acciones diluidas",
    "total_debt": "Deuda total",
    "cash_and_equivalents": "Caja",
}
_ESTIMATED_STATUS_ES = {
    "confirmed": "confirmado",
    "single_source": "estimado: una sola fuente, no oficial",
    "discrepancy": "estimado: fuentes en desacuerdo",
    "primary_only": "estimado: fuente oficial de otro cierre",
    "metodologia": "metodología, no dato de mercado propio",
}


def estimated_inputs_markdown(valuation: dict) -> str:
    """Linea «Inputs estimados» de la tesis: cada pieza del puente que no salio
    del cierre ancla, con su etiqueta, metodo, periodo y fuentes. Vacio si no
    hay ninguna (la tesis de siempre no cambia)."""
    items = valuation.get("estimated_inputs") or []
    if not items:
        return ""
    parts = []
    for item in items:
        raw_metric = str(item.get("metric"))
        metric = _ESTIMATED_METRIC_ES.get(raw_metric, raw_metric)
        if raw_metric == "holding_company_discount":
            metric = "Descuento de holding"
        elif raw_metric.startswith("segment_") and raw_metric.endswith("_valuation_multiple"):
            segment = raw_metric[len("segment_") : -len("_valuation_multiple")].replace("_", " ")
            metric = f"Múltiplo EV/ventas del segmento {segment}"
        status = _ESTIMATED_STATUS_ES.get(str(item.get("status")), "estimado")
        value = item.get("value")
        if not isinstance(value, (int, float)):
            shown = "N/D"
        elif abs(value) < 100 and float(value) != int(value):
            # Ratios (multiplos, descuentos): ,0f los dejaba en 0 o 4.
            shown = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        else:
            shown = f"{float(value):,.0f}".replace(",", ".")
        cited = ""
        if item.get("status") == "metodologia":
            sources = [
                f"{src.get('source')} ({src.get('url')})" if src.get("url") else str(src.get("source"))
                for src in (item.get("sources") or [])
                if isinstance(src, dict) and src.get("source")
            ]
            cited = f"; fuente: {' y '.join(sources)}" if sources else "; fuente no disponible"
        parts.append(
            f"{metric} {shown} ({status}; {item.get('method') or 'cruce de fuentes'}; "
            f"periodo {item.get('period') or 'N/D'}; {item.get('note') or ''}{cited})".replace("; )", ")")
        )
    return "\nInputs estimados (no salen del cierre ancla oficial): " + " · ".join(parts) + "."


def latest_missing_inputs(db: Session, company_id: int) -> list[str] | None:
    """Inputs pendientes del modelo fundamental persistido mas reciente.

    Lee el snapshot completo que LongTermModelService persiste en
    FundamentalModelVersion.model_snapshot (missing_core + drivers
    obligatorios + blockers), sin tocar el esquema. None si la empresa
    no tiene modelo fundamental persistido: la UI distingue "sin
    pendientes conocidos" (lista vacia) de "sin informacion" (None).
    """
    model = db.scalar(
        select(FundamentalModelVersion)
        .where(FundamentalModelVersion.company_id == company_id)
        .order_by(desc(FundamentalModelVersion.version))
        .limit(1)
    )
    if model is None:
        return None
    return missing_inputs_from_model(model)


def missing_inputs_from_model(model: FundamentalModelVersion) -> list[str]:
    """Misma lectura de pendientes para consultas individuales y por lotes."""
    snapshot = model.model_snapshot or {}
    # Mismo criterio que en generación (_pendings_markdown/_card_summary):
    # un input presente-excluido persistido (p. ej. ingresos reportados 0)
    # no se pide como ausente en la tarjeta. Snapshots antiguos sin
    # valuation.excluded_inputs comportan igual que antes (set vacío).
    valuation = snapshot.get("valuation") or {}
    missing = sorted(
        set(
            (snapshot.get("missing_inputs") or [])
            + (snapshot.get("missing_mandatory_drivers") or [])
        )
    )
    ausentes, _presentes = _split_missing_ask(missing, valuation.get("excluded_inputs"))
    return sorted(str(k) for k in ausentes)


def resolve_fact_sources(
    db: Session, company_id: int, fact_ids: list[int]
) -> dict[int, dict]:
    """fact_id -> fuente documental (url/fecha/titulo/tipo) resuelta desde
    FinancialFact.source_id -> Document. Nunca se toma de lo declarado."""
    sources: dict[int, dict] = {}
    if not fact_ids:
        return sources
    rows = db.execute(
        select(FinancialFact, Document)
        .join(Document, Document.id == FinancialFact.source_id)
        .where(
            FinancialFact.id.in_(fact_ids),
            FinancialFact.company_id == company_id,
        )
    ).all()
    for fact, doc in rows:
        sources[fact.id] = {
            "metric": fact.metric,
            "fact_value": fact.value,
            "unit": fact.unit,
            "period": fact.period,
            "is_reported": fact.is_reported,
            "url": doc.source_url,
            "date": doc.published_at.date().isoformat() if doc.published_at else None,
            "title": doc.title,
            "source_type": doc.source_type,
        }
    return sources


def latest_inputs_provenance(
    db: Session, company_id: int, valuation_basis: dict | None = None
) -> list[dict] | None:
    """Inputs etiquetados (dato/derivado/estimacion_llm/supuesto) del modelo
    fundamental persistido mas reciente. None si no hay modelo persistido."""
    model = db.scalar(
        select(FundamentalModelVersion)
        .where(FundamentalModelVersion.company_id == company_id)
        .order_by(desc(FundamentalModelVersion.version))
        .limit(1)
    )
    used_inputs = (valuation_basis or {}).get("inferred_inputs_used") or []
    if model is None and not used_inputs:
        return None
    items = inputs_provenance_from_snapshot(model.model_snapshot if model else {})
    fact_ids = sorted({fid for it in items for fid in (it.get("source_fact_ids") or [])})
    sources = resolve_fact_sources(db, company_id, fact_ids)
    classified = classify_origin(items, sources)
    # Politica del producto: sin base documentada no hay etiqueta INFERIDO "disfrazada";
    # el input se omite (la seccion de datos pendientes lo declara N/D).
    classified = [
        item
        for item in classified
        if not (item.get("origen") == "INFERIDO" and item.get("base_documentada") is False)
    ]
    # Inputs INFERIDO que la valoracion de ESTA tesis consumio (trace persistido
    # en valuation_basis). Se anaden aparte: no sustituyen la historia del modelo
    # (p. ej. la mediana fcf_margin), el usuario ve ambos.
    for used in (valuation_basis or {}).get("inferred_inputs_used") or []:
        key = used.get("input_key")
        value = used.get("value")
        base = used.get("base_inferencia")
        urls = list(used.get("urls_inferencia") or [])
        # Re-validacion contra las reglas ACTUALES: un input que la valoracion
        # consumio siendo valido puede dejar de serlo (p. ej. rango endurecido
        # despues). Antes se omitia en silencio y el registro «esta tesis
        # consumio X» desaparecia; ahora se conserva marcado
        # «consumido (hoy no valido)»: el historico no se falsea.
        hoy_no_valido = bool(validate_inferred(key, value, base, urls))
        classified.append(
            {
                "key": f"{key}_usado_en_valoracion",
                "label": "estimacion_llm",
                "value": value,
                "unit": "decimal",
                "method": base,
                "source_fact_ids": [],
                "confidence": None,
                "source_type": "inferred_input",
                "period": None,
                "origen": "INFERIDO",
                "fuentes": [],
                "base_inferencia": base,
                "urls_inferencia": urls,
                "base_documentada": True,
                "inferred_input_id": used.get("inferred_input_id"),
                "validez": "consumido_hoy_no_valido" if hoy_no_valido else "vigente",
            }
        )
    return classified

# Etiquetas es-ES de las métricas que alimentan claims visibles. El fallback
# humaniza el código (guiones bajos a espacios) sin exponerlo tal cual.
_METRIC_LABELS_ES = {
    "revenue": "ingresos",
    "free_cash_flow": "flujo de caja libre",
    "net_debt": "deuda neta",
    "shares_diluted": "acciones diluidas",
    "fcf_margin": "margen de FCF",
    "revenue_growth": "crecimiento de ingresos",
    "operating_cash_flow": "flujo de caja operativo",
    "capital_expenditure": "gasto de capital (CapEx)",
    "cash_and_equivalents": "efectivo y equivalentes",
    "total_debt": "deuda total",
    "minority_interest": "intereses minoritarios",
    "preferred_stock": "acciones preferentes",
}


def _no_financial_debt_note(fact: FinancialFact) -> str | None:
    """Etiqueta por periodo cuando net_debt se derivo como -caja por AUSENCIA
    de concepto de deuda (EXEL: sin deuda financiera reportada en el 10-K).

    La ingesta la persiste en el documento fuente
    (metadata_["net_debt_no_financial_debt_periods"]); la UI no lee esa
    metadata, asi que el matiz viaja en el texto del claim, que es el canal
    que la ficha si muestra. Mismo documento para toda la tanda: la carga
    perezosa resuelve una vez por la identity map.
    """
    # Facts transitorios del snapshot (no persistidos) no pueden cargar la
    # relacion perezosamente: sin sesion o sin source_id no hay nota.
    session = object_session(fact)
    if session is None or fact.source_id is None:
        return None
    source = session.get(Document, fact.source_id)
    if source is None:
        return None
    notes = (source.metadata_ or {}).get("net_debt_no_financial_debt_periods") or {}
    note = notes.get(fact.period)
    return str(note) if note else None


def _metric_claim_statement(ticker: str, metric: str, fact: FinancialFact) -> str:
    """Texto del claim de una métrica, en español y con la cifra formateada.

    Antes: "RKLB revenue is 200966000000.000000 for FY2025." (inglés y valor
    crudo de la columna Numeric(24, 6)). La unidad solo se muestra cuando es
    una divisa ISO (USD, EUR...); unidades como "shares" no aportan.
    """
    # El conjunto de métricas posibles es cerrado (DURATION_METRICS +
    # INSTANT_METRICS del snapshot) y esta tabla lo cubre entero. Si llega una
    # clave desconocida, se muestra como dato crudo entre comillas en vez de
    # "humanizarla" a una frase en inglés dentro del texto en español.
    label = _METRIC_LABELS_ES.get(metric) or f'dato "{metric}"'

    if metric in {"fcf_margin", "revenue_growth"} and fact.unit in {"decimal", "ratio"}:
        return f"{ticker}: {label} de {_thesis_percent(float(fact.value))} ({fact.period})."
    value = format_compact_es(fact.value) or str(fact.value)
    unit = fact.unit if fact.unit and len(fact.unit) == 3 and fact.unit.isupper() else None
    amount = f"{value} {unit}" if unit else value
    return f"{ticker}: {label} de {amount} ({fact.period})."

_CODE_ES = {
    "research_candidate": "candidata de investigación",
    "standard_dcf": "DCF estándar",
    "indicative_assumptions": "supuestos indicativos",
    "financial_facts": "datos financieros reportados",
    "traceable_wacc": "WACC trazable",
    "generic_fcf": "FCF genérico",
    "fact_anchored_sensitivity": "sensibilidad anclada a datos",
    "preview_only": "solo vista previa",
    "no_revenue_reported": "sin ingresos reportados",
    "revenue": "ingresos",
    "fcf_margin": "margen FCF",
    "shares_diluted": "acciones diluidas",
    "net_debt": "deuda neta",
    "market_price": "precio de mercado",
    "wacc": "WACC",
    "terminal_growth": "crecimiento terminal",
    "revenue_growth": "crecimiento de ingresos",
    "gross_margin": "margen bruto",
    "operating_margin": "margen operativo",
    "net_margin": "margen neto",
    "unassigned": "sin asignar",
}


def _ltm_version_es(version: object) -> str:
    """Versión del motor de largo plazo para el memo: nunca el `None` de Python."""
    return f"`{version}`" if version not in (None, "") else "sin versión persistida"


# Estados de "sin valoracion publicable": la tesis no usa precio, se deduplica
# por firma y no puntua como final. quema_de_caja es un veredicto con dato
# reportado (decision 7-dic-2026), no un hueco de datos, pero comparte flujo.
_NON_VALUATION_STATUSES = frozenset({"insufficient_data", "quema_de_caja"})

_LTM_STATUS_ES = {
    "ok": "completo",
    "insufficient_data": "datos insuficientes (faltan ingresos, margen de caja o acciones)",
    "preview_only": "vista previa (falta un WACC con fuentes)",
    # Snapshots anteriores al 27/10/2026, cuando un KPI operativo sin dato
    # bloqueaba el modelo.
    "missing_mandatory_drivers": "con datos operativos pendientes",
    "blocked": "bloqueado",
}


def _ltm_status_es(status: object) -> str:
    """Estado del motor de largo plazo en español, nunca el código interno."""
    if not status:
        return "sin estado"
    return _LTM_STATUS_ES.get(str(status)) or _code_es(status)


def _driver_gaps_es(long_term_model: dict) -> str:
    """KPIs del marco sin dato como «X: sin dato (motivo)»; no bloquean."""
    gaps = long_term_model.get("driver_gaps")
    if gaps is None:
        gaps = [{"key": key, "motivo": None} for key in long_term_model.get("missing_mandatory_drivers") or []]
    if not gaps:
        return "todos con dato"
    parts = []
    for gap in gaps:
        motivo = gap.get("motivo")
        key = str(gap.get("key"))
        label = framework_term_es(key) or term_es(key)
        parts.append(f"{label}: sin dato ({motivo})" if motivo else f"{label}: sin dato")
    return "; ".join(parts) + ". No bloquean la valoración, que proyecta con el crecimiento histórico"


def _question_sentence_es(question: str) -> str:
    """Cierra una pregunta en español: «¿...?», no «¿....»."""
    text = question.rstrip(" .?!")
    return f"{text}?" if text.startswith("¿") else f"{text}."


def _code_es(code) -> str:
    """Código técnico -> texto en español; si no hay traducción, se muestra legible sin guiones bajos."""
    text = str(code if code is not None else "N/D")
    return _CODE_ES.get(text) or text.replace("_", " ")


def _thesis_money(value: float, currency: str | None) -> str:
    return money_thesis(value, currency)


def _thesis_percent(value: float) -> str:
    return percent_es(value)


def _pct_es(value: object) -> str:
    """Fracción (0,25) -> «25 %»; ausente = N/D; texto original si no es numérica."""
    if value is None:
        return "N/D"
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return str(value)
    text = f"{number * 100:.1f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{text} %"


def _band_es(band: object) -> str:
    """Banda de margen [mín, base, máx] legible; N/D si falta."""
    if not isinstance(band, (list, tuple)) or not band:
        return "N/D"
    return " / ".join(_pct_es(v) for v in band)


def _notice_es(trace: dict) -> str:
    """Aviso de valoración en español. Los motores guardan el aviso en inglés
    (trazas técnicas); el memo nunca debe mostrar texto en inglés crudo."""
    raw = str(trace.get("notice") or "").strip()
    if not raw:
        return ""
    if raw.startswith("INDICATIVE RANGE"):
        return (
            "RANGO INDICATIVO: usa un margen FCF supuesto porque no hay un "
            "balance coherente. No es un valor justo final; resuelve los "
            "inputs que faltan antes de publicar."
        )
    if raw.startswith("Valuation computed"):
        return (
            "Valoración calculada con inputs que no se pueden rastrear hasta "
            "una fuente fechada: las cifras son una orientación, no una "
            "valoración final."
        )
    return ""


def _excluded_reason_es(item: dict) -> str:
    """Frase honesta por razon de exclusion (presente-excluido, nunca gating).

    present_not_usable NO cierra con «no hace falta aportarlo»: un 0 reportado
    existe y no alimenta el DCF, pero evidencia reciente de ingresos positivos
    siempre puede aportarse y regenera la tesis. Los demas motivos (periodo,
    derivado de componentes) si son datos que no hace falta aportar.
    """
    metric_es = term_es(str(item.get("metric")))
    reason = item.get("reason")
    available = item.get("available_period") or "periodo desconocido"
    anchor_p = item.get("anchor_period") or "desconocida"
    if reason == "present_not_usable":
        detail = item.get("detail") or "el valor reportado no alimenta una valoración calculable"
        return (
            f"{metric_es}: {detail} ({available}); no se pide como dato ausente "
            "y, si hay evidencia reciente de ingresos positivos, aportarla regenera la tesis"
        )
    if reason == "components_excluded":
        return (
            f"{metric_es}: se deriva de deuda total y efectivo que tenemos fuera "
            f"del periodo ancla ({available}); no hace falta aportarlo"
        )
    return (
        f"{metric_es}: disponible de {available}; el ancla de ingresos es "
        f"{anchor_p} y un DCF no mezcla ejercicios distintos; no hace falta aportarlo"
    )


def engine_stale(valuation_basis: dict | None) -> bool | None:
    """True si el motor de valoracion cambio desde que se genero la tesis.

    Compara la version del motor persistida en ``valuation_basis
    ["engine_version"]`` (la estampa ``_valuation_basis`` desde el trace del
    motor) con la ``MODEL_VERSION`` actual del codigo. Sin ruido del
    scheduler: no mira timestamps ni recálculos, solo la version del motor,
    que cambia unicamente cuando cambia el codigo del motor.

    None (honesto) para tesis generadas antes de esta senal, que no llevan
    version persistida: no se afirma ni vigente ni desactualizado.
    """
    version = (valuation_basis or {}).get("engine_version")
    if not version:
        return None
    from app.valuation.engines.base import MODEL_VERSION

    return version != MODEL_VERSION


def _last_official_close_date(as_of: datetime | None):
    """Última fecha de sesión US con cierre oficial que ``as_of`` pudo conocer.

    Reutiliza la regla REAL del escritor de cierres (market_close_sync:
    sesión cerrada a partir de las 16:30 NY, lunes-viernes); no es una hora
    inventada aquí. Festivos US no modelados: igual que el escritor.
    """
    if as_of is None:
        return None
    from app.services.market_close_sync import _NY, _SESSION_CLOSED_AFTER

    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=UTC)
    local = as_of.astimezone(_NY)
    day = local.date()
    if local.weekday() >= 5 or (local.hour, local.minute) < _SESSION_CLOSED_AFTER:
        day -= timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
    return day



def valuation_method_lines(valuation: dict) -> list[str]:
    """Método del valor razonable cuando es una estimación con método.

    Capex normalizado / DCF multietapa (``valuation_label``), su explicación,
    el aviso 0,2x–5x con el rango por múltiplos y lo que descuenta el precio
    (DCF inverso). Sin etiqueta ni aviso no añade nada.
    """
    lines: list[str] = []
    label = valuation.get("valuation_label")
    if label:
        lines.append(f"- Valor razonable: {label} (no es un dato reportado; método abajo)")
        lines.extend(f"  - {note}" for note in valuation.get("valuation_notes") or [])
    warning = valuation.get("plausibility_warning")
    if isinstance(warning, dict) and warning.get("message_es"):
        lines.append(f"- Aviso: {warning['message_es']}")
    fair_range = valuation.get("fair_value_range")
    if isinstance(fair_range, dict) and fair_range.get("components"):
        parts = "; ".join(
            f"{item.get('label')}: {number_es(item.get('value'))}"
            for item in fair_range["components"]
            if isinstance(item.get("value"), (int, float))
        )
        lines.append(
            f"- Rango de contraste: {number_es(fair_range.get('low'))}–{number_es(fair_range.get('high'))} "
            f"{fair_range.get('currency') or ''} ({parts})".rstrip()
        )
    reverse = valuation.get("reverse_dcf") or {}
    if label and isinstance(reverse, dict) and reverse.get("explanation_es"):
        lines.append(f"- Qué descuenta el precio: {reverse['explanation_es']}")
    return lines

#: Clave interna (no se guarda en la traza): etiquetas del escéptico para el contraste con el consenso.
_SKEPTIC_LABELS = "_esceptico_labels"


def _esceptico_context(db: Session | None, ticker: str) -> tuple[float | None, dict | None]:
    """Resuelve ``market_cap_usd`` y ``consensus_reconciliation`` desde la BD para el escéptico (fail-safe)."""
    if db is None or not hasattr(db, "scalars"):
        return None, None
    market_cap_usd: float | None = None
    consensus_reconciliation: dict | None = None
    try:
        company = resolve_company(db, ticker)
        if company is None:
            return None, None
        from datetime import date

        from app.models import FinancialFact, ThesisVersion

        # Selección canónica (A21): antes ganaba el id más alto, así que un
        # hecho viejo reingerido hoy desplazaba a la cap que enseñan ficha/
        # watchlist/Cerebro y el escéptico contrastaba el consenso contra
        # otra capitalización. Si la canónica no es USD se convierte con
        # FX vigente (convert_amount); sin tipo, cae al starting_point.
        from app.services.derived_market_cap_service import select_canonical_cap_fact
        from app.services.user_sotp_service import convert_amount

        mc_fact = select_canonical_cap_fact(list(db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric == "market_cap",
            )
        ).all()))
        if mc_fact is not None and mc_fact.value is not None and mc_fact.value.is_finite() and mc_fact.value > 0:
            if str(mc_fact.unit or "").upper() == "USD":
                market_cap_usd = float(mc_fact.value)
            elif mc_fact.unit:
                conv = convert_amount(db, float(mc_fact.value), str(mc_fact.unit), "USD", local_today())
                if conv is not None and conv[0] > 0:
                    market_cap_usd = float(conv[0])
        if market_cap_usd is None:
            try:
                from app.services.shareholder_irr_service import starting_point

                sp, _h, _w, _c = starting_point(db, company, today=date.today())
                raw_cap = float(sp.market_cap) * 1_000_000.0
                if raw_cap > 0:
                    if sp.currency == "USD":
                        market_cap_usd = raw_cap
                    else:
                        conv = convert_amount(db, raw_cap, sp.currency, "USD", local_today())
                        if conv is not None and conv[0] > 0:
                            market_cap_usd = float(conv[0])
            except Exception:  # noqa: BLE001
                market_cap_usd = None

        latest_tv = db.scalars(
            select(ThesisVersion)
            .where(ThesisVersion.company_id == company.id)
            .order_by(ThesisVersion.version.desc(), ThesisVersion.id.desc())
        ).first()
        if latest_tv is not None and isinstance(latest_tv.valuation_basis, dict):
            cc = latest_tv.valuation_basis.get("consensus_check")
            if isinstance(cc, dict) and cc.get("status") not in (None, "disabled", "sin_consenso", "no_comparable"):
                consensus_reconciliation = dict(cc)
    except Exception:  # noqa: BLE001 - el escéptico sigue sin estos extras
        return market_cap_usd, consensus_reconciliation
    return market_cap_usd, consensus_reconciliation


async def _run_thesis_experts(
    db: Session,
    ticker: str,
    *,
    reasoner=None,
    market_cap_usd: float | None = None,
    consensus_reconciliation: dict | None = None,
) -> dict:
    """Etapas del roster, en orden, en la misma sesión y transacción de la tesis."""
    from app.services.expert_team.analyst_blend import run_analyst_blend
    from app.services.expert_team.analyst_notes_source import analyst_notes_source
    from app.services.expert_team.esceptico import labels_for_reconciliation, run_esceptico
    from app.services.expert_team.recopilador import run_recopilador
    from app.services.expert_team.roster import pipeline_experts
    from app.services.expert_team.service import provider_reasoner, run_context

    ctx = run_context(db, ticker=ticker, mode="thesis")
    if reasoner is None:
        reasoner = provider_reasoner(db=db, commit_usage=False)
    history = None
    history_loaded = False

    async def load_history(symbol):
        nonlocal history, history_loaded
        if not history_loaded:
            from app.services.analyst_history_service import analyst_history_service

            history = await analyst_history_service.get(symbol)
            history_loaded = True
        return history

    stages = []
    labels: dict = {}
    # Notas de analista verificadas (#4582): evidencia extra de la mezcla y del escéptico.
    notes = [analyst_notes_source(db)]
    for spec in pipeline_experts():
        if spec.name == "recopilador":
            result = await run_recopilador(db, ctx=ctx, reasoner=reasoner, spec=spec, enabled=True)
        elif spec.name == "mezcla_analistas":
            result = await run_analyst_blend(
                db, ctx=ctx, reasoner=reasoner, spec=spec, enabled=True, load_history=load_history,
                extra_sources=notes,
            )
        elif spec.name == "esceptico":
            # Tras el Recopilador (inventario) y la mezcla: juzga cada impulsor con cita literal.
            mc_usd, rec = market_cap_usd, consensus_reconciliation
            if mc_usd is None or rec is None:
                auto_mc, auto_rec = _esceptico_context(db, ticker)
                mc_usd = mc_usd if mc_usd is not None else auto_mc
                rec = rec if rec is not None else auto_rec
            result = await run_esceptico(
                db,
                ctx=ctx,
                reasoner=reasoner,
                spec=spec,
                enabled=True,
                market_cap_usd=mc_usd,
                consensus_reconciliation=rec,
                extra_sources=notes,
            )
            labels = labels_for_reconciliation(result.beliefs)
        else:
            raise ValueError(f"Etapa de tesis no soportada: {spec.name}")
        stages.append({"name": spec.name, **result.as_dict()})
    # El consenso es una referencia externa, nunca un input que fuerce el valor.
    try:
        reference = await load_history(ticker)
    except Exception as exc:  # diagnóstico opcional; no inventar consenso si falla la fuente
        failed = {"stages": stages, "consensus": None, "consensus_error": type(exc).__name__}
        if labels:
            failed[_SKEPTIC_LABELS] = labels
        return failed
    consensus = reference.consensus
    out = {
        "stages": stages,
        "consensus": consensus.mean if consensus is not None else None,
        "consensus_source": reference.source_url,
    }
    if labels:
        out[_SKEPTIC_LABELS] = labels
    return out


def _expert_inputs_from_pipeline(pipeline: dict | None) -> dict:
    """Adapta las etapas de ``_prepare_thesis_experts`` al formato de inputs."""
    if not isinstance(pipeline, dict):
        return {}
    if pipeline.get("error"):
        return {"status": f"error:{pipeline['error']}"}
    stages = {
        stage.get("name"): {k: v for k, v in stage.items() if k != "name"}
        for stage in pipeline.get("stages") or []
        if isinstance(stage, dict)
    }
    recopilador = stages.get("recopilador") or {}
    analista = stages.get("mezcla_analistas") or {}
    if not recopilador and not analista:
        return {}
    from app.services.expert_team.pipeline import pipeline_inputs_status

    return {
        "status": pipeline_inputs_status(recopilador, analista),
        "recopilador": recopilador,
        "analista": analista,
        "errors": [],
    }


def _experts_timeout() -> float:
    """Plazo de las tres etapas juntas: la suma de sus plazos más margen (antes 120 s fijos, menos que una etapa
    con reintento en el proveedor de la app)."""
    from app.services.expert_team import roster

    specs = (roster.recopilador_expert(), roster.analyst_blend_expert(), roster.esceptico_expert())
    return sum(float(spec.timeout_s) for spec in specs) + 60.0


def _prepare_thesis_experts(db: Session, ticker: str, *, stored_evidence_only: bool) -> dict | None:
    """Equipo de expertos ANTES de valorar, dentro de la transacción de la tesis (solo con EXPERT_TEAM_ENABLED).
    Un fallo o un plazo vencido no rompe la tesis: queda como ``error`` en la traza."""
    from app.core.config import get_settings

    if not get_settings().expert_team_enabled or stored_evidence_only:
        return None
    import asyncio

    # No mover una Session ni sus escrituras a un hilo que pueda sobrevivir al timeout.
    # Las rutas async deben offload la generación sync completa, no solo esta etapa.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        timeout = _experts_timeout()

        async def bounded():
            return await asyncio.wait_for(_run_thesis_experts(db, ticker), timeout=timeout)

        from app.services.async_bridge import run_from_any_context

        try:
            return run_from_any_context(bounded())
        except Exception as exc:  # noqa: BLE001 - el equipo no bloquea la tesis
            logger.warning("equipo de expertos de la tesis %s omitido: %s", ticker, type(exc).__name__)
            return {"stages": [], "error": type(exc).__name__, "consensus": None}
    raise RuntimeError("La generación de tesis con expertos debe ejecutarse fuera del event loop")


#: Tope del equipo tras confirmar la tesis (tres etapas; la tesis v2 y el desglose SOTP van en el mismo job).
AFTER_COMMIT_TIMEOUT_S = 300.0


def run_thesis_experts_after_commit(db: Session, ticker: str, *, ran_before: bool = False) -> dict | None:
    """Equipo de expertos de la tesis DESPUÉS de confirmarla, para la tesis v2 (THESIS_EXPERTS_ENABLED, defecto
    encendido). Así su trabajo no se pierde aunque EXPERT_TEAM_ENABLED (chat y paso previo) siga apagado, también
    en las tesis de seguimiento, y nunca pone en riesgo la tesis ya guardada:

    - corre fuera de su transacción y confirma antes de cada llamada al modelo (una llamada larga con la
      transacción abierta la corta Postgres a los ``idle_in_transaction_session_timeout_ms``);
    - un fallo o un plazo vencido se registran y devuelven ``error``; nunca lanza.

    ``ran_before`` = el paso previo ya corrió en esta tesis y guardó su salida: no se repite.
    """
    from app.core.config import get_settings

    if not get_settings().thesis_experts_enabled or ran_before:
        return None
    import asyncio

    from app.services.async_bridge import run_from_any_context
    from app.services.expert_team.service import provider_reasoner
    from app.services.expert_team.thesis_v2_experts import store_pipeline

    db.commit()
    base = provider_reasoner(db=db, commit_usage=True)

    async def reasoner(system, user, max_tokens, task):
        db.commit()  # sin transacción abierta mientras el modelo piensa
        return await base(system, user, max_tokens, task)

    async def bounded():
        # Tope propio: va antes de la tesis v2 dentro del mismo job (límite de 10 min del worker).
        return await asyncio.wait_for(_run_thesis_experts(db, ticker, reasoner=reasoner), timeout=AFTER_COMMIT_TIMEOUT_S)

    try:
        pipeline = run_from_any_context(bounded())
    except Exception as exc:  # noqa: BLE001 - la tesis ya está confirmada
        db.rollback()
        logger.warning("equipo de expertos tras la tesis %s omitido: %s", ticker, type(exc).__name__)
        return {"stages": [], "error": type(exc).__name__}
    try:
        from app.services.company_resolver import resolve_company

        company = resolve_company(db, ticker)
        if company is not None:
            store_pipeline(db, company.id, pipeline)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("salida del equipo de expertos de %s no guardada (%s)", ticker, type(exc).__name__)
    return pipeline


def _store_thesis_experts(db: Session, company, pipeline: dict | None) -> None:
    """Deja la salida del equipo (también la del escéptico, que no escribe) para la tesis v2."""
    if not pipeline or not pipeline.get("stages"):
        return
    try:
        from app.services.expert_team.thesis_v2_experts import store_pipeline

        with db.begin_nested():
            store_pipeline(db, company.id, pipeline)
    except Exception as exc:  # noqa: BLE001 - nunca rompe la tesis
        logger.warning("salida del equipo de expertos no guardada (%s)", type(exc).__name__)


def _apply_thesis_consensus(valuation: dict, pipeline: dict | None) -> None:
    if pipeline is None:
        return
    from app.valuation.consensus_sanity import apply_consensus_sanity, consensus_sanity_for_dcf

    labels = pipeline.pop(_SKEPTIC_LABELS, None) or None
    valuation.setdefault("trace", {})["expert_pipeline"] = pipeline
    sanity = consensus_sanity_for_dcf(
        valuation, consensus=pipeline.get("consensus"), our_value=valuation.get("base_value"),
        consensus_source=pipeline.get("consensus_source"), labels=labels,
    )
    # La tesis pide contraste, no autorización para despublicar ni topar escenarios.
    apply_consensus_sanity(valuation, sanity, enabled=True, block_publication=False)


CONSENSUS_UNEXPLAINED_WARNING_SHARE = 0.75
CONSENSUS_WARNING_CODE = "consenso_fuera_de_rango_sin_conciliar"


def _apply_consensus_warning(valuation: dict, check: dict) -> None:
    """Aviso visible (no bloqueo) si el valor cae fuera del rango de objetivos del
    consenso y la conciliacion deja sin explicar mas del 75 % de la diferencia.

    Criterio de Nico: avisar, no esconder. Cifras y elegibilidad del motor intactas."""
    if check.get("status") != "revisar" or check.get("outside_target_range") is not True:
        return
    share = check.get("residual_share")
    if isinstance(share, bool) or not isinstance(share, int | float):
        return
    if share <= CONSENSUS_UNEXPLAINED_WARNING_SHARE:
        return
    consensus = check.get("consensus") or {}
    comparison = check.get("comparison") or {}
    mean = comparison.get("consensus_mean")  # ya en la unidad del valor (GBp -> GBP, etc.)
    if mean is None and comparison.get("factor") in (None, 1, 1.0):
        mean = consensus.get("mean") if consensus.get("mean") is not None else consensus.get("median")
    check["warning"] = {
        "code": CONSENSUS_WARNING_CODE,
        "our_value": check.get("our_value"),
        "consensus": mean,
        "gap_pct": check.get("gap_pct"),
        "target_low": check.get("target_low"),
        "target_high": check.get("target_high"),
        "residual_share": share,
        "blocks_publication": False,
    }
    warnings = list(valuation.get("publication_warnings") or [])
    if CONSENSUS_WARNING_CODE not in warnings:
        warnings.append(CONSENSUS_WARNING_CODE)
    valuation["publication_warnings"] = warnings


def _apply_value_driver_warning(valuation: dict, check: dict) -> None:
    """Keep inventory diagnostics without changing the engine publication decision."""
    check["block_publication"] = False
    if not check.get("publishable", True):
        warning = check.get("blocker") or "impulsor_material_sin_tratar"
        warnings = list(valuation.get("publication_warnings") or [])
        if warning not in warnings:
            warnings.append(warning)
        valuation["publication_warnings"] = warnings


# Dos hechos reportados de revenue del mismo periodo que difieren mas de este
# factor no pueden respaldar una afirmacion (CPT FY2025: 12,97 MUSD vs 1.573,5
# MUSD para el mismo 2025-12-31:FY). Avisar, nunca ocultar.
REVENUE_SERIES_CONFLICT_RATIO = 2.0


def _revenue_series_conflict(
    db: Session, company_id: int, payload: dict
) -> dict | None:
    """Conflicto de serie en revenue: otro hecho reportado del MISMO periodo
    difiere mas de REVENUE_SERIES_CONFLICT_RATIO.

    Caso real (CPT FY2025, medido por el Piloto en prod): la tesis marcaba
    «respaldada / 1 prueba: ingresos 12,97 MUSD» (partida residual de
    RevenueFromContract...) mientras la vista de finanzas mostraba 1.573,5
    MUSD (ingreso de arrendador) para el mismo 2025-12-31:FY. Una cifra que
    no concilia con la serie no puede salir «respaldada»: avisa (la cifra y
    la conflictiva quedan visibles en metadata), no oculta.
    """
    if payload.get("predicate") != "revenue" or not payload.get("source_id"):
        return None
    period = payload.get("period")
    value = payload.get("object")
    if not period or not isinstance(value, (int, float)) or not value:
        return None
    others = db.scalars(
        select(FinancialFact).where(
            FinancialFact.company_id == company_id,
            FinancialFact.metric == "revenue",
            FinancialFact.period == str(period),
            FinancialFact.is_reported.is_(True),
        )
    ).all()
    claim_abs = abs(float(value))
    for other in others:
        other_abs = abs(float(other.value))
        if not other_abs or other_abs == claim_abs:
            continue  # el propio hecho del claim u otro con la misma cifra
        ratio = max(claim_abs, other_abs) / min(claim_abs, other_abs)
        if ratio > REVENUE_SERIES_CONFLICT_RATIO:
            return {
                "warning": "conflicto de serie: dos hechos reportados de ingresos del mismo periodo difieren mas de 2x",
                "claim_value": float(value),
                "conflicting_value": float(other.value),
                "conflicting_source_id": other.source_id,
                "ratio": round(ratio, 3),
            }
    return None


def _earnings_label(confirmed: object) -> str:
    """Firme solo con fecha confirmada; False o None (desconocido) = estimado."""
    return "Próximos resultados" if confirmed is True else "Próximos resultados (estimado)"


class ThesisService:
    def __init__(self) -> None:
        self.valuation_service = ValuationService()
        self.auditor = SourceAuditor()

    def data_freshness(
        self, db: Session, company_id: int, *, as_of: datetime | None = None
    ) -> datetime | None:
        """Marca temporal del dato mas reciente que alimenta una tesis.

        Mira hechos financieros, precios, noticias y documentos de la empresa;
        si alguno es posterior a thesis.created_at, la version esta obsoleta
        (stale) y conviene regenerar.

        ``as_of`` es el updated_at de la versión contra la que se mide: sin
        él no hay ancla de sesión y el criterio de precios se omite (los
        hechos/noticias/documentos se miran igual). Los llamadores con una
        versión concreta deben pasarlo siempre.
        """
        from app.models import Document, FinancialFact, MarketPrice, NewsEvent

        latest_seen: datetime | None = None
        # F317: las fuentes tenant-owned se filtran explícitamente o una
        # actualización de otro tenant marcaría obsoleta esta tesis sin
        # cambiar su información. Medido en SQLAlchemy 2.1.6: los agregados
        # MAX SI heredan with_loader_criteria; el filtro queda como segunda
        # capa y fail-closed. MarketPrice es global por diseño y sigue global.
        tenant_id = db.info.get("tenant_id")
        for model in (FinancialFact, NewsEvent, Document):
            stmt = select(func.max(model.updated_at)).where(model.company_id == company_id)
            if tenant_id is not None:
                stmt = stmt.where(model.tenant_id == tenant_id)
            stamp = db.scalar(stmt)
            if stamp is not None and (latest_seen is None or stamp > latest_seen):
                latest_seen = stamp

        # Precios: el refresco spot PISA updated_at de la fila de HOY en cada
        # tick sin cambiar nada material, así que updated_at no vale aquí.
        # Solo cuenta una barra de CIERRE OFICIAL (source="yfinance", la única
        # fuente que el ecosistema considera cierre —ver market_close_sync—)
        # cuya fecha de sesión sea posterior a la última sesión cerrada que la
        # versión pudo conocer. Así: tick intradía NO, barra de sesión cerrada
        # nueva SÍ, backfill de fechas viejas NO. Las correcciones de cierres
        # viejos no se distinguen de un backfill con estos campos (limitación
        # declarada); hechos/noticias/documentos sí las capturan.
        anchor = _last_official_close_date(as_of)
        if anchor is not None:
            official = db.scalar(
                select(func.max(MarketPrice.date)).where(
                    MarketPrice.company_id == company_id,
                    MarketPrice.source == "yfinance",
                )
            )
            if official is not None and official > anchor:
                # date > anchor ⇒ la barra se escribió al cerrar esa sesión,
                # siempre después de as_of: su updated_at la delata sin
                # comparaciones sintéticas.
                stamp = db.scalar(
                    select(func.max(MarketPrice.updated_at)).where(
                        MarketPrice.company_id == company_id,
                        MarketPrice.source == "yfinance",
                    )
                )
                if stamp is not None and (latest_seen is None or stamp > latest_seen):
                    latest_seen = stamp
        return latest_seen

    def latest(self, db: Session, ticker: str) -> ThesisVersion | None:
        company = resolve_company(db, ticker)
        if not company:
            return None
        return db.scalar(
            select(ThesisVersion)
            .where(ThesisVersion.company_id == company.id)
            .order_by(desc(ThesisVersion.version))
            .limit(1)
        )

    def latest_published(self, db: Session, ticker: str) -> ThesisVersion | None:
        """Ultima version PUBLICADA vigente; None si la empresa no tiene ninguna."""
        company = resolve_company(db, ticker)
        if not company:
            return None
        return db.scalar(
            select(ThesisVersion)
            .where(
                ThesisVersion.company_id == company.id,
                ThesisVersion.status == "published",
            )
            .order_by(desc(ThesisVersion.version))
            .limit(1)
        )

    def latest_shared_published(self, db: Session, ticker: str) -> ThesisVersion | None:
        """Tesis publicada de CUALQUIER tenant para una empresa pública.

        La investigación sobre empresas cotizadas no es un dato privado del
        tenant: una tesis aprobada se comparte en solo lectura. La cartera,
        la watchlist, las notas y las alertas siguen siendo privadas.
        """
        company = resolve_company(db, ticker)
        if not company:
            return None
        return db.scalar(
            select(ThesisVersion)
            .where(
                ThesisVersion.company_id == company.id,
                ThesisVersion.status == "published",
            )
            .order_by(desc(ThesisVersion.version), desc(ThesisVersion.created_at))
            .limit(1)
            .execution_options(include_all_tenants=True)
        )

    def by_version(self, db: Session, ticker: str, version: int) -> ThesisVersion | None:
        company = resolve_company(db, ticker)
        if not company:
            return None
        return db.scalar(
            select(ThesisVersion)
            .where(
                ThesisVersion.company_id == company.id,
                ThesisVersion.version == version,
            )
            .limit(1)
        )

    @staticmethod
    def _stamp_research_cache(db: Session, company: Company, thesis: ThesisVersion) -> None:
        """Estampa la huella material + espejo Redis (best-effort).

        Permite que versiones anteriores a la caché incremental entren en
        ella tras la primera generación completa que las reutiliza.
        """
        try:
            from app.core.config import get_settings
            from app.core.i18n import language_from_db
            from app.services.research_cache import stamp_material_fingerprint

            stamp_material_fingerprint(
                db,
                company,
                thesis,
                prompt_version=PROMPT_VERSION,
                language=language_from_db(db),
                max_age_hours=get_settings().research_cache_max_age_hours,
            )
        except Exception:  # noqa: BLE001 - sin huella solo se pierde el atajo
            logger.warning(
                "caché de investigación no estampada para %s",
                company.ticker,
                exc_info=True,
            )

    @staticmethod
    def _insufficient_signature(valuation: dict, material_fp: str) -> dict:
        """Firma estructurada de una valoracion insufficient_data.

        Motivo, motor, metodo, entradas faltantes y huella de la evidencia SIN el
        precio (documentos, hechos, noticias, modelo). Solo dos versiones con la
        misma firma completa son equivalentes.
        """
        trace = valuation.get("trace") or {}
        return {
            "reason": trace.get("reason"),
            "engine": trace.get("engine"),
            "method": trace.get("method"),
            "missing_inputs": sorted(str(x) for x in (valuation.get("missing_inputs") or [])),
            "material_fp": material_fp,
        }

    @staticmethod
    def _same_insufficient_signature(existing, signature: dict | None) -> bool:
        """True solo con evidencia previa explicita e identica; sin firma previa NO se deduplica."""
        if signature is None or existing.status not in _NON_VALUATION_STATUSES:
            return False
        basis = existing.valuation_basis
        if not isinstance(basis, dict):
            return False
        previous = basis.get("insufficient_signature")
        return isinstance(previous, dict) and previous == signature

    def _input_fingerprint(
        self,
        db: Session,
        company: Company,
        valuation: dict,
        long_term_model: dict,
        news_items: list[dict] | None = None,
        include_price: bool = True,
    ) -> str:
        # Identidad = contenido, nunca la fila: sin ids ni updated_at.
        # Re-ingerir el mismo filing/hecho crea filas nuevas o toca
        # updated_at; con ids en la huella eso solo versionaba la tesis
        # con el mismo resumen (ASTS v52-v75). Duplicados cuentan una vez.
        documents = sorted(
            {
                checksum
                or "|".join(
                    str(part or "")
                    for part in (
                        title,
                        source_type,
                        source_url,
                        published_at.isoformat() if published_at else None,
                    )
                )
                for checksum, title, source_type, source_url, published_at in db.execute(
                    select(
                        Document.checksum,
                        Document.title,
                        Document.source_type,
                        Document.source_url,
                        Document.published_at,
                    ).where(
                        Document.company_id == company.id,
                        *tenant_filters(db, Document),
                    )
                ).all()
            }
        )
        facts = sorted(
            {
                "|".join(
                    str(part if part is not None else "")
                    for part in (
                        metric,
                        period,
                        value,
                        unit,
                        is_reported,
                        source_type,
                        filed,
                    )
                )
                for metric, period, value, unit, is_reported, source_type, filed in db.execute(
                    select(
                        FinancialFact.metric,
                        FinancialFact.period,
                        FinancialFact.value,
                        FinancialFact.unit,
                        FinancialFact.is_reported,
                        FinancialFact.source_type,
                        FinancialFact.filed,
                    ).where(
                        FinancialFact.company_id == company.id,
                        *tenant_filters(db, FinancialFact),
                    )
                ).all()
            }
        )
        market_price = db.scalar(
            select(MarketPrice)
            .where(MarketPrice.company_id == company.id)
            .order_by(desc(MarketPrice.date))
            .limit(1)
        )
        payload = {
            "documents": documents,
            "facts": facts,
            "market_price": (
                (f"{market_price.date.isoformat()}:{market_price.close}" if market_price else None)
                if include_price
                else "excluded"
            ),
            "model_version": MODEL_VERSION,
            "margin_of_safety_convention": MARGIN_OF_SAFETY_CONVENTION,
            "prompt_version": PROMPT_VERSION,
            "valuation_status": valuation.get("status"),
            # Los gates posteriores al motor (consenso, impulsores, defaults de
            # inputs) también gobiernan la publicación: si cambian, la huella
            # debe cambiar para no devolver una versión final antigua.
            "valuation_publishable": bool(valuation.get("publishable")),
            "publication_blockers": sorted(str(b) for b in (valuation.get("publication_blockers") or [])),
            "consensus_status": (valuation.get("consensus_check") or {}).get("status"),
            "value_drivers_status": (valuation.get("value_drivers") or {}).get("status"),
            "engine": (valuation.get("trace") or {}).get("engine"),
            "input_source": (valuation.get("trace") or {}).get("input_source"),
            "fundamental_model_fingerprint": (
                long_term_model.get("persistence") or {}
            ).get("input_fingerprint"),
            "fundamental_model_status": long_term_model.get("status"),
            "missing_mandatory_drivers": long_term_model.get(
                "missing_mandatory_drivers"
            ),
            # Una noticia nueva (aunque no cambie ningun fact financiero) es
            # evidencia material: debe disparar una nueva version en generacion
            # normal. Se incluye la identidad y la procedencia COMPLETA de cada
            # noticia (id, titular integro, fecha con su procedencia, medio y
            # url): una correccion de atribucion tambien regenera la narrativa.
            "news": sorted(
                {
                    f"{item.get('source_headline') or item.get('title') or ''}"
                    f":{item.get('date') or ''}:{item.get('date_source') or ''}"
                    f":{item.get('source') or ''}:{item.get('url') or ''}"
                    for item in (news_items or [])
                }
            ),
            # Biblioteca etiquetada con el ticker (nota propia, tesis
            # adoptada/forkeada y correcciones): entra en el contexto RAG
            # de la tesis, asi que su identidad por contenido forma parte
            # de la huella; adoptarla/sincronizarla regenera la version en
            # vez de devolver la anterior por el atajo.
            "library_evidence": library_evidence_identity(db, company),
        }
        raw = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def generate(
        self,
        db: Session,
        ticker: str,
        force_new_version: bool = False,
        phase_callback=None,
        *,
        stored_evidence_only: bool = False,
        refresh_receipt: dict | None = None,
        include_deep_narrative: bool = False,
    ) -> ThesisVersion:
        """Persist model, valuation, thesis, evidence, graph and red team atomically.

        phase_callback(name) fires when generation ACTUALLY enters each real
        phase (async job progress; never synthetic progress).

        Todo el trabajo ocurre en un SAVEPOINT: un fallo revierte solo lo
        escrito por esta generación (nunca ``db.rollback()`` global, que
        descartaría trabajo ajeno pendiente en la sesión).
        """
        # i18n B: narrativas, debate y revision heredan el idioma guardado
        # del tenant/peticion (db.info lo puebla get_db o el worker).
        from app.core.i18n import language_from_db, reset_language_scope, set_language_scope

        # Investigación incremental (P0): si la evidencia material del
        # ticker no cambió y la última versión sigue fresca, se reutiliza
        # sin recoger evidencia (red), sin expertos (LLM) y sin valorar.
        # Antes el atajo por huella llegaba tras todo ese trabajo. Nunca
        # con force_new_version ni narrativa profunda pedida; cualquier
        # fallo de la sonda degrada a la generación completa.
        if not force_new_version and not include_deep_narrative:
            try:
                from app.core.config import get_settings

                settings = get_settings()
                if settings.research_incremental_enabled:
                    company = resolve_company(db, ticker)
                    if company is not None:
                        from app.services.research_cache import (
                            cached_thesis_if_unchanged,
                        )

                        hit = cached_thesis_if_unchanged(
                            db,
                            company,
                            prompt_version=PROMPT_VERSION,
                            language=language_from_db(db),
                            max_age_hours=settings.research_cache_max_age_hours,
                        )
                        if hit is not None:
                            return hit
            except Exception:  # noqa: BLE001 - la caché nunca rompe la generación
                logger.warning(
                    "sonda incremental falló para %s; generación completa",
                    ticker,
                    exc_info=True,
                )

        _lang_token = set_language_scope(language_from_db(db))
        try:
            return self._generate_with_scope(
                db, ticker, force_new_version, phase_callback,
                stored_evidence_only=stored_evidence_only,
                refresh_receipt=refresh_receipt,
                include_deep_narrative=include_deep_narrative,
            )
        finally:
            reset_language_scope(_lang_token)

    def _generate_with_scope(
        self,
        db: Session,
        ticker: str,
        force_new_version: bool = False,
        phase_callback=None,
        *,
        stored_evidence_only: bool = False,
        refresh_receipt: dict | None = None,
        include_deep_narrative: bool = False,
    ) -> ThesisVersion:
        # La narrativa se prepara sin transacción de tesis ni sesión en red.
        narrative_sections = prepare_news_narrative(db, ticker)
        savepoint = db.begin_nested()
        try:
            thesis = self._generate_atomic(
                db, ticker, force_new_version, phase_callback, savepoint=savepoint,
                prepared_narrative=narrative_sections,
                stored_evidence_only=stored_evidence_only,
                refresh_receipt=refresh_receipt,
                include_deep_narrative=include_deep_narrative,
            )
        except Exception as exc:
            # Guard the savepoint: the phase callback and _generate_atomic both
            # commit, which closes the nested transaction. A blind
            # savepoint.rollback() then raised ResourceClosedError and MASKED the
            # real failure, so the job reported "ResourceClosedError" and could
            # not classify it as retryable. The writes already committed by
            # those callbacks stay either way, so surfacing the cause is what
            # makes the failure diagnosable.
            try:
                if savepoint.is_active:
                    savepoint.rollback()
            except Exception:  # noqa: BLE001 - never mask the original error
                logger.warning(
                    "No se pudo revertir el savepoint de la generación de tesis: %s",
                    type(exc).__name__,
                )
            raise
        return thesis

    def _generate_atomic(
        self,
        db: Session,
        ticker: str,
        force_new_version: bool = False,
        phase_callback=None,
        savepoint=None,
        prepared_narrative=None,
        stored_evidence_only=False,
        refresh_receipt=None,
        include_deep_narrative: bool = False,
    ) -> ThesisVersion:
        def _phase(name: str) -> None:
            if phase_callback is not None:
                phase_callback(name)

        company = resolve_company(db, ticker)
        if not company:
            raise ValueError(f"Unknown ticker: {ticker}")

        # Auto-ingesta best-effort (ley: ninguna tesis insufficient_data si la
        # empresa tiene filings): SEC companyfacts + Finnhub quote/profile +
        # filings/news/earnings/IR/tesis. Nunca rompe la generacion.
        _phase("collect_evidence")
        from app.services.tracked_evidence import tracked_evidence

        evidence: dict = tracked_evidence(refresh_receipt) if stored_evidence_only else {}
        try:
            from app.services.thesis_evidence_service import ThesisEvidenceService

            if not stored_evidence_only:
                evidence = ThesisEvidenceService().collect(db, company) or {}
        except Exception:
            evidence = {}
        if stored_evidence_only:
            # Empresas seguidas: sin red, pero las noticias/transcripciones/tesis
            # externas ya guardadas SI cuentan (antes se omitian y la tesis salia
            # sin noticias aunque estuvieran en la base).
            try:
                from app.services.thesis_evidence_service import ThesisEvidenceService

                stored = ThesisEvidenceService().collect_stored(db, company)
                sources = evidence.setdefault("sources", {})
                for key, block in (stored.get("sources") or {}).items():
                    sources.setdefault(key, block)
            except Exception as exc:  # noqa: BLE001 - la tesis tracked no se rompe, pero se registra
                logger.warning(
                    "tracked stored evidence merge falló (%s); solo recibo SEC",
                    type(exc).__name__,
                )

        expert_pipeline = _prepare_thesis_experts(
            db, ticker, stored_evidence_only=stored_evidence_only,
        )
        # Inputs de los expertos ANTES de modelar (Recopilador + mezcla de
        # analistas). Ya los corre _prepare_thesis_experts: se reutilizan sus
        # etapas en lugar de lanzar el mismo pipeline dos veces contra el LLM.
        expert_inputs = _expert_inputs_from_pipeline(expert_pipeline)
        _phase("build_fundamental_model")
        long_term_model = LongTermModelService().build(
            db, company, horizon=5, commit=False
        )
        _phase("run_valuation")
        valuation = self.valuation_service.value_company(db, company)
        # Coherencia de precio: si la valoración trae valor justo pero
        # perdió el precio (p. ej. divisa no probada en su camino), se
        # resuelve el precio de mercado fechado y se deja constancia;
        # la tesis no puede decir «falta precio» habiendo cierre. La
        # misma doctrina aplica a los estados sin valoración
        # (insufficient_data, quema_de_caja): sin valor justo la tesis
        # sigue citando el cierre fechado (decisión declarada).
        if valuation.get("current_price") is None and (
            isinstance(valuation.get("expected_value"), (int, float))
            or valuation.get("status") in _NON_VALUATION_STATUSES
        ):
            try:
                from app.services.valuation_service import resolve_model_price

                resolved = resolve_model_price(db, company.id)
                if (
                    resolved is not None
                    and resolved.currency_origin == "declared"
                    # El filtro de cierre oficial SOLO aplica a la extension
                    # (estados sin valoracion): el backfill preexistente de
                    # tesis valoradas ya admitia un intradia declarado.
                    and (
                        resolved.source == "market_close"
                        or valuation.get("status") not in _NON_VALUATION_STATUSES
                    )
                ):
                    valuation["current_price"] = resolved.value
                    trace = valuation.setdefault("trace", {})
                    # Contrato de cierre completo: numero, fecha, divisa y
                    # procedencia viajan al artefacto (valuation_basis), no
                    # solo la cifra.
                    trace["price_backfilled_for_thesis"] = {
                        "value": resolved.value,
                        "currency": resolved.currency,
                        "as_of": resolved.as_of.isoformat() if resolved.as_of else None,
                        "source": resolved.source,
                    }
                    trace["price_as_of"] = (
                        resolved.as_of.isoformat() if resolved.as_of else None
                    )
                    trace["price_currency"] = resolved.currency
            except Exception as exc:  # noqa: BLE001 - el precio no rompe la tesis
                logger.warning(
                    "precio de tesis no resuelto para %s: %s",
                    company.ticker,
                    type(exc).__name__,
                )
        _apply_thesis_consensus(valuation, expert_pipeline)
        _store_thesis_experts(db, company, expert_pipeline)
        # Los KPIs operativos del marco sin dato ya no despublican la
        # valoracion: se declaran «sin dato (motivo)» en el memo (seccion 3)
        # y siguen en la traza. Solo los inputs centrales del modelo
        # (status insufficient_data del motor) bloquean.
        missing_drivers = long_term_model.get("missing_mandatory_drivers") or []
        valuation.setdefault("trace", {})["fundamental_model"] = {
            "model_version_id": (long_term_model.get("persistence") or {}).get(
                "model_version_id"
            ),
            "version": (long_term_model.get("persistence") or {}).get("version"),
            "framework": (long_term_model.get("framework") or {}).get("key"),
            "status": long_term_model.get("status"),
            "publishable": long_term_model.get("publishable"),
            "missing_mandatory_drivers": missing_drivers,
        }
        valuation["long_term_model"] = long_term_model
        # Consenso e inventario son avisos: conservan cifras y elegibilidad del motor.
        consensus_check: dict = {}
        try:
            from app.services.thesis_consensus_service import apply_consensus_control

            consensus_check = apply_consensus_control(
                db, company, valuation, block_publication=False,
            )
            _apply_consensus_warning(valuation, consensus_check)
        except Exception as exc:  # noqa: BLE001 - el control no rompe la tesis
            logger.warning(
                "control de consenso omitido para %s: %s",
                company.ticker,
                type(exc).__name__,
            )
            consensus_check = {"status": f"error:{type(exc).__name__}"}
        value_drivers_check: dict = {}
        try:
            from app.services.value_driver_publication_service import value_driver_gate

            value_drivers_check = value_driver_gate(db, company)
            _apply_value_driver_warning(valuation, value_drivers_check)
        except Exception as exc:  # noqa: BLE001 - el inventario no rompe la tesis
            logger.warning(
                "puerta de impulsores omitida para %s: %s",
                company.ticker,
                type(exc).__name__,
            )
            value_drivers_check = {"status": f"error:{type(exc).__name__}"}
        # Los gates posteriores al motor pueden añadir blockers: sincroniza la
        # traza con la misma función canónica que usan los motores, para que
        # ningún consumidor lea `trace.publishable=true` en un valor bloqueado.
        try:
            from app.valuation.engines.base import apply_publication_blockers

            valuation = apply_publication_blockers(valuation)
        except Exception as exc:  # noqa: BLE001 - si falla, el top-level manda
            logger.warning(
                "sincronización de blockers omitida para %s: %s",
                company.ticker,
                type(exc).__name__,
            )
        valuation["consensus_check"] = consensus_check
        valuation["value_drivers"] = value_drivers_check
        valuation["expert_inputs"] = expert_inputs
        news_items = ((evidence.get("sources") or {}).get("news") or {}).get("items") or []
        # Una tesis insufficient_data no usa el precio (no hay valoracion): el
        # precio no puede distinguir versiones, asi que queda fuera de la huella.
        fingerprint = self._input_fingerprint(
            db,
            company,
            valuation,
            long_term_model,
            news_items,
            include_price=valuation.get("status") not in _NON_VALUATION_STATUSES,
        )

        existing = self.latest(db, ticker)
        if existing and not force_new_version:
            if valuation.get("status") in _NON_VALUATION_STATUSES:
                # QA-6: la decision depende de la firma estructurada completa
                # (motivo, motor, metodo, entradas faltantes, evidencia sin
                # precio). El atajo por fingerprint NO aplica aqui: no incluye
                # motivo/metodo/inputs y resucitaria una version vieja o sin firma.
                insufficient_signature = self._insufficient_signature(
                    valuation,
                    self._input_fingerprint(
                        db, company, valuation, long_term_model, news_items, include_price=False
                    ),
                )
                if self._same_insufficient_signature(existing, insufficient_signature):
                    if savepoint is not None:
                        savepoint.rollback()
                    existing.updated_at = datetime.now(UTC)
                    self._stamp_research_cache(db, company, existing)
                    db.flush()
                    return existing
            elif getattr(existing, "input_fingerprint", None) == fingerprint:
                # Sin mutación previa: el fingerprint se calculó solo con
                # lecturas. Se estampa la huella material (tras revertir el
                # savepoint) para que la próxima generación use el atajo
                # incremental sin repetir este trabajo.
                if savepoint is not None:
                    savepoint.rollback()
                self._stamp_research_cache(db, company, existing)
                db.flush()
                return existing
            # Material evidence changed — fall through and create a new version.

        _phase("persist_valuation_snapshot")
        self.valuation_service.persist_output(db, company, valuation, commit=False)
        snapshot = FinancialSnapshotBuilder().build(db, company)
        facts = snapshot.facts

        _phase("source_audit")
        derived_map = getattr(snapshot, "derived", None) or {}
        derived_evidence: dict[int, dict] = {}
        if derived_map:
            component_ids = [cid for ids in derived_map.values() for cid in ids]
            if component_ids:
                rows = db.scalars(select(FinancialFact).where(FinancialFact.id.in_(component_ids))).all()
                by_id = {f.id: f for f in rows}
                for ids in derived_map.values():
                    for cid in ids:
                        component = by_id.get(cid)
                        # La evidencia es de ESTA empresa o no es evidencia:
                        # un id de otra compania no entra en el mapa y la
                        # claim derivada cae bloqueada (falla cerrado).
                        if component is None or component.company_id != company.id:
                            continue
                        derived_evidence[cid] = {
                            "source_id": component.source_id,
                            "is_reported": component.is_reported,
                            "subject": company.ticker,
                            "period": component.period,
                        }
        claims = self._build_claims(company, facts, valuation, derived_map, derived_evidence)
        audit = self.auditor.audit(
            claims=claims,
            calculation_trace=valuation.get("trace"),
            requires_sec_fmp_reconciliation=(valuation.get("trace") or {}).get("input_source")
            == "financial_facts",
            derived_evidence=derived_evidence,
        )

        previous = self.latest(db, ticker)
        version = (previous.version + 1) if previous else 1

        publishable = bool(valuation.get("publishable"))
        if valuation.get("status") in _NON_VALUATION_STATUSES:
            status = valuation.get("status")
        elif valuation.get("status") == "partial":
            # Rango indicativo con precio: parcial-publicable, nunca final.
            status = "draft_failed_audit" if not audit.passed else "draft"
        elif not audit.passed:
            status = "draft_failed_audit"
        elif publishable:
            status = "final"
        else:
            status = "draft"

        _phase("compose_thesis")
        hypothesis = self._hypothesis(company, valuation, excluded_present=snapshot.excluded_present)
        catalysts = self._catalysts(evidence, db=db, company=company)
        invalidation = self._invalidation_criteria(company, valuation)
        # Las reglas derivadas se guardan tambien en borrador: son el
        # criterio de invalidacion visible de la tesis (sin ellas toda
        # empresa bloqueada mostraba 0 reglas). Las ALERTAS siguen
        # gated por estado en el sync (syncable_thesis_rules solo deja
        # pasar final/published o reglas del usuario), asi que guardarlas
        # no activa ningun aviso desde un borrador.
        invalidation_rules, rules_origin = rules_for_valuation(
            valuation, previous,
            derive=status not in _NON_VALUATION_STATUSES,
        )
        scenario_probabilities = self._scenario_probabilities(valuation, long_term_model)

        summary = self._card_summary(company, valuation, hypothesis, news_items, long_term_model)
        # El resumen conserva los datos deterministas; el LLM redacta el
        # análisis de noticias debajo, sin otra llamada de selección de plantillas.
        # Narrativa libre INFERIDA desde noticias reales; fallo => "Sin datos".
        # Usa solo el modelo gratuito configurado, sin scheduler.
        filing_items = ((evidence.get("sources") or {}).get("filings") or {}).get("items") or []
        retrieval: dict = {}
        rag_context = retrieve_thesis_context(db, company, retrieval)
        # Una abstención por relevancia no es una caída. No guardar en una
        # tesis compartible las notas operativas ni las excepciones del índice.
        evidence_degraded = any(
            leg != "knowledge_rag_v2_abstained" for leg in retrieval.get("degraded", [])
        )
        narrative_sections = prepared_narrative or sin_datos()
        # Capa de narrativa extensa: el modelo configurado (OpenCode Go en
        # main, ruta deep_thesis) REDACTA la explicacion de cifras, supuestos
        # y fuentes anclada al paquete de hechos; fail-closed a la narrativa
        # de noticias/determinista. El modelo ejecutado queda en la traza de
        # la version para verificar que la tesis usa el modelo Go real.
        evidence_sources = evidence.get("sources") or {}
        ownership_evidence = {
            "insider": evidence_sources.get("insider") or {},
            "holders": evidence_sources.get("holders") or {},
        }
        from app.core.config import get_settings

        run_deep_narrative = include_deep_narrative or not bool(getattr(get_settings(), "thesis_v2_enabled", True))
        # Sin capa LLM (v2 o cuota degradada) la tesis lleva igualmente
        # narrativa estructurada determinista desde los datos ya ingeridos
        # de esta corrida: nunca «Sin datos» habiendo hechos anclados.
        narrative_kwargs = {
            "filing_items": filing_items,
            "rag_context": rag_context,
            "financial_facts": list(snapshot.facts.values()),
            "ownership_facts": ownership_fact_lines(
                {"ticker": company.ticker.upper(), **ownership_evidence}
            ),
        }
        try:
            deep_narrative = (
                maybe_deep_narrative(
                    db, company, valuation, long_term_model, hypothesis,
                    news_items, **narrative_kwargs,
                )
                if run_deep_narrative
                else deterministic_narrative(
                    db, company, valuation, long_term_model, hypothesis,
                    news_items, **narrative_kwargs,
                )
            )
        except Exception:  # noqa: BLE001 - la narrativa nunca rompe la tesis
            logger.warning("narrativa de tesis no disponible; se conserva la base", exc_info=True)
            deep_narrative = None
        narrative_model_trace = None
        if deep_narrative:
            mode = deep_narrative.get("mode") or "llm"
            # La sintesis factual ya incluye la evidencia (titulares con
            # cita/fecha): conservar ademas el compendio duplicaria ruido.
            base_sections = (
                [] if is_sin_datos(narrative_sections) or mode == "factual"
                else list(narrative_sections)
            )
            narrative_sections = [
                *base_sections,
                *({**section, "mode": mode} for section in deep_narrative["sections"]),
            ]
            narrative_model_trace = {
                "workflow": "thesis_deep_narrative",
                # Modelo EJECUTADO real (si el adaptador cayo a fallback, este
                # lo delata) frente al pedido por la ruta: nunca se declara
                # Go si ejecuto otro modelo. En factual, model es None.
                "model": deep_narrative["model"],
                "requested_model": deep_narrative.get("requested_model"),
                "fallback_trail": deep_narrative.get("fallback_trail") or [],
                "provider": deep_narrative["provider"],
                "mode": mode,
                "fallback_reason": deep_narrative.get("fallback_reason"),
            }
        thesis_markdown = self._render_markdown(
            company,
            valuation,
            audit.as_dict(),
            facts,
            long_term_model=long_term_model,
            excluded_present=snapshot.excluded_present,
            version=version,
            evidence=evidence,
            hypothesis=hypothesis,
            catalysts=catalysts,
            invalidation_criteria=invalidation,
            scenario_probabilities=scenario_probabilities,
            history_markdown=self._history_markdown(db, company),
            adjusted_multiple_line=self._adjusted_multiple_line(db, company, valuation),
            comparables_markdown=self._comparables_markdown(db, company),
            fact_sources=resolve_fact_sources(
                db,
                company.id,
                sorted(
                    {
                        fid
                        for it in build_inputs_provenance(long_term_model)
                        for fid in (it.get("source_fact_ids") or [])
                    }
                ),
            ),
        )

        # La salvedad fija cierra el memo (liston G): las secciones que se
        # anaden aqui (contexto, insiders, consenso...) van siempre antes.
        if not thesis_markdown.endswith(SALVEDAD_MEMO_ES + "\n"):
            # La salvedad fija es innegociable: si el render no la cierra,
            # fallar ruidosamente en vez de publicar un memo sin cierre.
            raise RuntimeError(
                "el memo renderizado no termina con la salvedad fija: "
                "no se genera una tesis sin cierre"
            )
        salvedad_tail = SALVEDAD_MEMO_ES + "\n"
        thesis_markdown = thesis_markdown[: -len(salvedad_tail)]
        thesis_markdown += "\n\n## 23. Contexto y citas documentales\n"
        if evidence_degraded:
            thesis_markdown += (
                "\nEvidencia parcial: no se pudo completar la búsqueda documental. "
                "Pueden faltar fuentes en esta versión.\n"
            )
        for section in evidence_sections(filing_items, rag_context).values():
            thesis_markdown += f"\n### {section['titulo']}\n"
            thesis_markdown += "\n\n".join(section["parrafos"]) + "\n"

        # Conexion 10b: insiders (Form 4) y fondos (13F) persistidos, como
        # seccion propia del memo con su fuente y sus limites.
        thesis_markdown += "\n\n## 24. Insiders (Form 4) y fondos (13F)\n\n"
        thesis_markdown += ownership_markdown(
            {"ticker": company.ticker.upper(), **ownership_evidence}
        ) + "\n"
        thesis_markdown += self._consensus_markdown(consensus_check)
        thesis_markdown += self._value_drivers_markdown(value_drivers_check)
        thesis_markdown += self._expert_inputs_markdown(expert_inputs)
        # Contexto macro oficial (fuentes registradas): sección determinista
        # y de solo lectura, con fuente y periodo por cifra; ningún número
        # del modelo la lee. Fail-closed (macro_section_markdown_safe): sin
        # fuentes disponibles la sección lo declara en una línea, no se omite
        # en silencio, y una excepción nunca rompe la tesis.
        from app.services.macro_evidence import macro_section_markdown_safe

        thesis_markdown += macro_section_markdown_safe()
        thesis_markdown += salvedad_tail

        def _dec(value) -> Decimal | None:
            return None if value is None else Decimal(str(value))

        # Estado de publicacion SIEMPRE estampado en la version: antes solo
        # si _valuation_basis devolvia dict, y una valoracion bloqueada sin
        # base por accion/convenio/fecha de precio perdia tambien la huella
        # del modelo. Esa version nacia «archivada» para la puerta de
        # lectura y «borrador» para la ficha, sin invalidacion visible y
        # con Aprobar bloqueado por retenida: tres verdades a la vez.
        trace = valuation.get("trace") or {}
        valuation_basis = {
            **(self._valuation_basis(valuation) or {}),
            "valuation_publishable": bool(publishable),
            "valuation_status": valuation.get("status"),
            "value_currency": valuation.get("value_currency"),
            "price_currency": trace.get("price_currency"),
        }
        # apply_consensus_control devuelve siempre un dict no vacío (con "status").
        if consensus_check:  # pragma: no branch
            valuation_basis = {**(valuation_basis or {}), "consensus_check": consensus_check}
        # value_driver_gate devuelve siempre un dict no vacío (con "status").
        if value_drivers_check:  # pragma: no branch
            valuation_basis = {**(valuation_basis or {}), "value_drivers": value_drivers_check}
        if expert_inputs:
            valuation_basis = {**(valuation_basis or {}), "expert_inputs": expert_inputs}
        if narrative_model_trace:
            # Trazabilidad del modelo que redacto la narrativa (Go real vs
            # fallback): se persiste con la version, fuera del fingerprint.
            valuation_basis = {**(valuation_basis or {}), "narrative_model": narrative_model_trace}
        if valuation.get("status") in _NON_VALUATION_STATUSES:
            valuation_basis = {
                **(valuation_basis or {}),
                "insufficient_signature": self._insufficient_signature(
                    valuation,
                    self._input_fingerprint(
                        db, company, valuation, long_term_model, news_items, include_price=False
                    ),
                ),
            }

        valuation_basis = {**(valuation_basis or {}), RULES_ORIGIN_KEY: rules_origin}
        # Huella material para la investigación incremental: se calcula con
        # la evidencia ya ingerida, para que la próxima generación pueda
        # reutilizar esta versión sin red ni LLM si nada cambió.
        try:
            from app.core.i18n import language_from_db
            from app.services.research_cache import (
                MATERIAL_FINGERPRINT_KEY,
                material_fingerprint,
            )

            valuation_basis[MATERIAL_FINGERPRINT_KEY] = material_fingerprint(
                db,
                company,
                prompt_version=PROMPT_VERSION,
                language=language_from_db(db),
            )
        except Exception:  # noqa: BLE001 - sin huella solo se pierde el atajo
            logger.warning(
                "huella material no estampada para %s", company.ticker, exc_info=True
            )
        if evidence_degraded:
            valuation_basis["evidence_degraded"] = True
        rating = self._rating(
            valuation.get("margin_of_safety"),
            audit.passed,
            valuation.get("status"),
            publishable,
        )
        # Puerta de contenido: sin force, una regeneración cuyo contenido
        # visible es idéntico a la última versión NO crea versión nueva
        # (ASTS v52-v75 con el mismo resumen y las mismas 5 afirmaciones).
        # La huella ya es por contenido; esta puerta cubre lo que la huella
        # no ve (precio que se mueve sin cambiar resumen/valores/rating,
        # re-ingestas con otra procedencia). El force explícito sí versiona:
        # es una decisión humana registrada, no ruido automático.
        # Excepción QA-6 (decisión declarada): en estados sin valoración
        # (insufficient_data, quema_de_caja) el dedupe lo gobierna la firma
        # estructurada (motivo/motor/método/entradas/evidencia). Reusar por
        # contenido idéntico escondería que el motor cambió su razón de
        # insuficiencia, y la firma ya evita el spam en re-ejecuciones
        # idénticas, así que esta puerta no aplica ahí.
        if (
            previous is not None
            and not force_new_version
            and valuation.get("status") not in _NON_VALUATION_STATUSES
        ):
            previous_claims = sorted(
                set(
                    db.scalars(
                        select(Claim.statement).where(
                            Claim.company_id == company.id,
                            Claim.thesis_version_id == previous.id,
                        )
                    ).all()
                )
            )
            new_claims = sorted(
                {
                    str(payload.get("claim") or "").strip()
                    for payload in claims
                    if payload.get("material", True)
                    and str(payload.get("claim") or "").strip()
                }
            )
            same_content = (
                previous.executive_summary == summary
                and previous.status == status
                and previous.rating == rating
                and previous.bear_value == _dec(valuation.get("bear_value"))
                and previous.base_value == _dec(valuation.get("base_value"))
                and previous.bull_value == _dec(valuation.get("bull_value"))
                and previous.expected_value == _dec(valuation.get("expected_value"))
                and previous.margin_of_safety == _dec(valuation.get("margin_of_safety"))
                and (previous.hypothesis or None) == (hypothesis or None)
                and (previous.catalysts or None) == (catalysts or None)
                and (previous.invalidation_criteria or None) == (invalidation or None)
                and (previous.scenario_probabilities or None)
                == (scenario_probabilities or None)
                and (previous.narrative_sections or None) == (narrative_sections or None)
                and previous_claims == new_claims
            )
            if same_content:
                if savepoint is not None and savepoint.is_active:
                    savepoint.rollback()
                # La huella nueva ya produjo este mismo contenido: se
                # estampa para que la próxima generación tome el atajo
                # por fingerprint en vez de repetir el trabajo completo.
                previous.input_fingerprint = fingerprint
                previous.updated_at = datetime.now(UTC)
                self._stamp_research_cache(db, company, previous)
                db.flush()
                return previous
        _phase("persist_thesis")
        thesis = ThesisVersion(
            company_id=company.id,
            version=version,
            status=status,
            thesis_markdown=thesis_markdown,
            executive_summary=summary,
            rating=rating,
            current_price=_dec(valuation.get("current_price")),
            bear_value=_dec(valuation.get("bear_value")),
            base_value=_dec(valuation.get("base_value")),
            bull_value=_dec(valuation.get("bull_value")),
            expected_value=_dec(valuation.get("expected_value")),
            margin_of_safety=_dec(valuation.get("margin_of_safety")),
            data_confidence_score=self._confidence_score(valuation, facts, claims),
            source_coverage_score=audit.source_coverage_score,
            red_team_score=0,
            valuation_risk_score=75 if "speculative" in (company.factor_tags or []) else 45,
            input_fingerprint=fingerprint,
            hypothesis=hypothesis,
            catalysts=catalysts,
            invalidation_criteria=invalidation,
            # Las reglas del usuario siempre ganan y sobreviven a cada
            # regeneracion de la tesis (si no, el aviso dejaria de
            # vigilarse). Las derivadas NO se conservan: se recalculan con
            # la valoracion nueva, para no vigilar un valor base obsoleto.
            invalidation_rules=invalidation_rules or None,
            scenario_probabilities=scenario_probabilities,
            narrative_sections=narrative_sections,
            valuation_basis=valuation_basis,
        )
        db.add(thesis)
        db.flush()
        # Espejo Redis de la caché por ticker (la BD ya lleva la huella).
        self._stamp_research_cache(db, company, thesis)
        log_narrative_modes(narrative_sections)
        # Close the claims of the version this one replaces. Without this the
        # previous version's claims stay indistinguishable from the new ones:
        # every consumer that read claims by company_id saw both, so
        # red_team_score fell with each regeneration and the graph accumulated
        # nodes from superseded versions.
        if previous is not None and previous.id != thesis.id:
            # El efecto importa (marca los claims del modelo previo como
            # superados); el conteo no se usa todavia.
            supersede_claims_of(db, company.id, previous.id)
        self._persist_claims(db, company, thesis, claims)
        # Foto de hechos oficiales que esta version uso: base de «que cambio
        # y por que» antes de regenerar. En la misma transaccion; un fallo
        # aqui no debe tumbar la tesis (sin foto, la vista previa declara
        # «no registrada» en vez de reconstruir la base).
        try:
            from app.services.thesis_version_pin import snapshot_official_facts

            with db.begin_nested():
                snapshot_official_facts(db, thesis)
        except Exception:
            logger.warning("official_fact_snapshot_failed", exc_info=True)
        db.add(
            SourceAudit(
                thesis_version_id=thesis.id,
                passed=audit.passed and publishable,
                source_coverage_score=audit.source_coverage_score,
                unsupported_claims=audit.unsupported_claims,
                weak_claims=audit.weak_claims,
                data_conflicts=audit.data_conflicts,
                required_fixes=audit.required_fixes
                + (
                    [f"Faltan entradas de valoración (variables del modelo): {', '.join(valuation.get('missing_inputs') or [])}"]
                    if valuation.get("missing_inputs")
                    else []
                ),
            )
        )
        db.flush()
        # Argumentos bull/bear de seguimiento: se siembran desde la
        # hipotesis/invalidacion de ESTA version si la empresa no tenia
        # ninguno (antes 0 para toda empresa hasta crearlos a mano).
        # Best-effort con savepoint: nunca tumba la generacion.
        try:
            from app.services.thesis_argument_service import (
                seed_arguments_from_thesis,
            )

            with db.begin_nested():
                seed_arguments_from_thesis(
                    db, company.id, getattr(thesis, "tenant_id", None),
                    hypothesis, invalidation,
                )
        except Exception:  # noqa: BLE001 - el seguimiento no rompe la tesis
            logger.warning("thesis_argument_seed_failed", exc_info=True)
        from app.services.red_team_service import RedTeamService
        from app.services.thesis_graph_service import ThesisGraphService

        ThesisGraphService().build(db, company, thesis, commit=False)
        RedTeamService().run(db, company, thesis, commit=False)
        db.commit()
        db.refresh(thesis)
        # Human-in-the-loop mínimo viable: si TELEGRAM_APPROVAL_ENABLED, envía
        # el mensaje con botones inline. Best-effort: nunca rompe la generación.
        try:
            from app.services.thesis_approval_service import (
                maybe_request_thesis_approval,
            )

            if not stored_evidence_only:
                maybe_request_thesis_approval(db, thesis, company.ticker)
        except Exception:
            logger.warning("thesis_approval_request_failed", exc_info=True)
        return thesis

    def _persist_claims(
        self,
        db: Session,
        company: Company,
        thesis: ThesisVersion,
        claims: list[dict],
    ) -> None:
        seen: set[tuple[str, str]] = set()
        documents: dict[int, Document | None] = {}
        for payload in claims:
            if not payload.get("material", True):
                continue
            statement = str(payload.get("claim") or "").strip()
            if not statement:
                continue
            # Dedup en origen: la misma afirmación (texto + tipo) entra una
            # vez por versión, aunque dos métricas la redacten igual.
            dedup_key = (statement, str(payload.get("predicate") or "generated_thesis"))
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            source_id = payload.get("source_id")
            source_type = str(payload.get("source_type") or "unknown")
            document = None
            if source_id:
                if int(source_id) not in documents:
                    documents[int(source_id)] = db.get(Document, int(source_id))
                document = documents[int(source_id)]
            # Evidencia núcleo solo con cita exacta + fecha del documento.
            # La automática no tiene cita literal del filing (no se fabrica):
            # se marca sin verificar y fuera del núcleo, con la fecha real
            # que sí consta (publicación del documento o filed del hecho).
            document_date = None
            if document is not None and document.published_at is not None:
                document_date = document.published_at.isoformat()
            elif payload.get("filed"):
                document_date = str(payload["filed"])
            evidence_missing = ["cita_exacta"]
            if not document_date:
                evidence_missing.append("fecha_documento")
            evidence_core = not evidence_missing
            claim = Claim(
                company_id=company.id,
                thesis_version_id=thesis.id,
                statement=statement,
                claim_type=str(payload.get("predicate") or "generated_thesis"),
                status="supported" if source_id else "unverified",
                confidence=Decimal(str(payload.get("confidence", 0.5))),
                materiality_score=8,
                source_quality=classify_source(source_type).key,
                created_by="thesis_generation",
                metadata_={
                    "generated_claim_id": payload.get("claim_id"),
                    "verification_state": payload.get(
                        "verification_state", "unverified"
                    ),
                    "prompt_version": PROMPT_VERSION,
                    # Cifra, metrica y periodo del claim: permiten avisar luego
                    # de que el hecho vivo cambio (claim_drift), sin tocar la tesis.
                    **claim_drift_metadata(payload),
                    "evidence_verification": "verificada" if evidence_core else "sin_verificar",
                    "evidence_core": evidence_core,
                    "evidence_missing": evidence_missing,
                },
            )
            conflict = _revenue_series_conflict(db, company.id, payload)
            if conflict:
                # La cifra no concilia con otro hecho revenue del mismo
                # periodo: no sale «respaldada» (avisar, nunca ocultar).
                claim.status = "unverified"
                claim.metadata_["series_conflict"] = conflict
            db.add(claim)
            db.flush()
            if source_id:
                unit = str(payload.get("unit") or "").strip().upper()
                db.add(
                    ClaimEvidence(
                        claim_id=claim.id,
                        document_id=int(source_id),
                        source_url=document.source_url if document else None,
                        evidence_type="supports",
                        summary=f"Generado desde la fuente {source_type}.",
                        # Sin cita literal registrada: quote queda a None y
                        # la pieza se declara sin verificar fuera del núcleo.
                        quote=None,
                        confidence=claim.confidence,
                        source_tier=classify_source(source_type).key,
                        metadata_={
                            "automatic": True,
                            "generator": PROMPT_VERSION,
                            "verification": "verificada" if evidence_core else "sin_verificar",
                            "core": evidence_core,
                            "missing": evidence_missing,
                            "document_title": document.title if document else None,
                            "document_published_at": document_date,
                            "period": payload.get("period"),
                            "currency": unit if len(unit) == 3 and unit.isalpha() else None,
                            "accession_number": payload.get("accession_number"),
                        },
                    )
                )

    def _confidence_score(
        self,
        valuation: dict,
        facts: dict,
        claims: list[dict] | None = None,
    ) -> int:
        """Confianza 0-100 derivada de la evidencia de ESTA generacion.

        Antes devolvia cuatro constantes (15/25/55/85) segun el estado: todas
        las versiones de una empresa pintaban la misma cifra aunque la
        evidencia cambiara entre generaciones (QA F7: «red-team/confianza
        identicos en las 12 versiones» de ASTS). Ahora la puntuacion se mueve
        con la cobertura real de afirmaciones materiales (fuente vinculada) y
        los inputs que faltan, manteniendo el orden fail-closed:
        insufficient_data < sin facts < valoracion no publicable < publicable.
        """
        material = [claim for claim in (claims or []) if claim.get("material", True)]
        backed = sum(1 for claim in material if claim.get("source_id"))
        coverage = backed / len(material) if material else 0.0
        missing = len(valuation.get("missing_inputs") or [])
        if valuation.get("status") in _NON_VALUATION_STATUSES:
            floor, ceiling = 5, 35
        elif not facts:
            floor, ceiling = 10, 40
        elif valuation.get("publishable"):
            floor, ceiling = 60, 100
        else:
            floor, ceiling = 35, 75
        score = floor + coverage * (ceiling - floor) - 2 * missing
        return max(0, min(100, round(score)))


    def _hypothesis(self, company: Company, valuation: dict, excluded_present: list | None = None) -> str:
        """Hipotesis comprobable derivada solo de datos del modelo (nunca inventada)."""
        price = valuation.get("current_price")
        base = valuation.get("base_value")
        mos = valuation.get("margin_of_safety")
        if price is None or base is None or mos is None:
            if price is not None:
                # El precio EXISTE: decir "faltan datos de mercado" seria falso.
                # Lo que falta es una valoracion calculable contra la que
                # contrastar ese precio, y por que.
                missing = (valuation.get("missing_inputs") or [])[:4]
                # Un input PRESENTE pero no utilizable (excluded_present, p. ej.
                # ingresos reportados 0) NO es un dato ausente: listarlo como
                # "(Ingresos)" contradice el compendio. Se separan ambos casos.
                if not excluded_present:
                    # Formato legado EXACTO (call-sites sin snapshot).
                    missing_txt = ", ".join(term_es(k) for k in missing) or "inputs del modelo"
                    return (
                        "Sin hipótesis comprobable todavía: hay precio de mercado, "
                        "pero la valoración no es calculable con los datos actuales "
                        f"({missing_txt}), así que no hay un valor justo contra el "
                        "que contrastarla. Se declara, no se inventa."
                    )
                excl = {str(e.get("metric")): e for e in excluded_present}
                ausentes = [k for k in missing if str(k) not in excl]
                partes = []
                if ausentes:
                    partes.append("faltan " + ", ".join(term_es(k) for k in ausentes))
                for k in missing:
                    e = excl.get(str(k))
                    if e is not None:
                        detalle = str(e.get("detail") or term_es(k))
                        partes.append(f"{detalle} (presente, no utilizable: no es un dato ausente)")
                motivo = "; ".join(partes) or "inputs del modelo"
                return (
                    "Sin hipótesis comprobable todavía: hay precio de mercado, "
                    "pero la valoración no es calculable con los datos actuales: "
                    f"{motivo}, así que no hay un valor justo contra el "
                    "que contrastarla. Se declara, no se inventa."
                )
            # Coherencia tesis/valoración (auditoría 2026-12-14, NVDA):
            # si la valoración SÍ produjo valor justo, decir «falta el
            # precio» a secas contradice la ficha. Lo que falta es un
            # precio comparable fechado contra el que contrastarlo.
            expected = valuation.get("expected_value")
            if isinstance(expected, (int, float)) and expected > 0:
                return (
                    "La valoración produce un valor justo, pero no hay un "
                    "precio comparable fechado en esta generación contra el "
                    "que contrastarlo: el potencial queda N/D hasta que "
                    "haya precio de mercado verificable. No es un fallo de "
                    "la valoración; es el contraste el que falta."
                )
            return (
                "Hipótesis en formación: esta generación no tiene un cierre comparable "
                "para contrastar la valoración. La cotización de la ficha puede ser posterior "
                "o pertenecer a otra sesión."
            )
        # The valuation wire carries reconciliation metadata in ``currency``;
        # it is not a display code. Values have already been converted to the
        # listed currency, so prefer that explicit output unit.
        currency_meta = valuation.get("currency")
        currency = valuation.get("value_currency") or (
            currency_meta.get("price_currency")
            if isinstance(currency_meta, dict)
            else currency_meta
        ) or company.currency
        price_text = _thesis_money(float(price), currency)
        base_text = _thesis_money(float(base), currency)
        if base <= 0:
            # Con un escenario base negativo o nulo el margen ((base - precio)/base)
            # no es interpretable: -249% sobre una base de -84.70 se leia como
            # un dato real. Se dice tal cual, sin porcentaje.
            return (
                f"A {price_text}, el escenario base de {company.name} es {base_text} "
                f"(no positivo): el margen de seguridad no es interpretable."
            )
        reverse = valuation.get("reverse_dcf") or {}
        required_growth = reverse.get("required_revenue_growth")
        reverse_margin = reverse.get("fcf_margin")
        margin_txt = (
            f" con un margen FCF del {_thesis_percent(reverse_margin)}" if isinstance(reverse_margin, (int, float)) else ""
        )
        growth_txt = (
            f" El reverse DCF exige un crecimiento de ingresos del {_thesis_percent(required_growth)} anual{margin_txt}."
            if required_growth is not None
            else ""
        )
        # MoS = (valor esperado - precio)/valor esperado (valuation/engines/base.py): se nombra
        # explicitamente su base. Describirlo como distancia precio/base ("un X% por
        # encima del escenario base") usaria el denominador equivocado: con
        # precio 336.56 y base 106.85 diria "68% por encima" cuando el precio
        # esta un ~215% por encima.
        ref_label, ref_value = margin_of_safety_reference(valuation) or ("escenario base", base)
        ref_text = _thesis_money(float(ref_value), currency)
        # B6: la cifra es la salida real del modelo y se mantiene, pero cuando
        # la valoracion no es publicable (status "partial" o publishable False)
        # la frase viaja sola a memo, tarjeta y chat: sin la etiqueta aqui, un
        # -95 % construido sobre supuestos se leia como conclusion firme.
        indicative = valuation.get("status") == "partial" or valuation.get("publishable") is False
        prefix = "Valoración indicativa sobre supuestos: " if indicative else ""
        if mos >= 0:
            return (
                f"{prefix}A {price_text}, {company.name} cotiza con un margen de seguridad "
                f"del {_thesis_percent(mos)} respecto al {ref_label} ({ref_text}). Hipótesis: "
                f"los fundamentales modelados son alcanzables y el mercado corrige "
                f"ese descuento.{growth_txt}"
            )
        return (
            f"{prefix}A {price_text}, {company.name} cotiza con un margen de seguridad "
            f"del {_thesis_percent(mos)} respecto al {ref_label} ({ref_text}). Hipótesis: "
            f"el precio descuenta más de lo que los fundamentales modelados "
            f"soportan.{growth_txt}"
        )

    @staticmethod
    def _cadence_next(dates: list[date], today: date) -> date | None:
        """Siguiente fecha por cadencia observada, solo si hay al menos dos."""
        unique = sorted({day for day in dates if day is not None})
        if len(unique) < 2:
            return None
        recent = unique[-5:]
        gaps = sorted((right - left).days for left, right in zip(recent, recent[1:]))
        gaps = [gap for gap in gaps if 20 <= gap <= 400]
        if not gaps:
            return None
        gap = gaps[len(gaps) // 2]
        following = recent[-1] + timedelta(days=gap)
        for _ in range(4):
            if following > today:
                return following
            following += timedelta(days=gap)
        return None

    @staticmethod
    def _filing_cadence_next(dates: list[date], today: date) -> date | None:
        """Siguiente 10-Q/10-K: la cadencia periódica es ~90 días.

        No se usa la mediana entre 10-Q y 10-K: un hueco anual (10-K -> 10-Q
        del año siguiente) producía fechas a 8 meses que no son el próximo
        informe. El siguiente informe periódico tras cualquier 10-Q/10-K está
        a ~90 días.
        """
        if not dates:
            return None
        latest = max(day for day in dates if day is not None)
        following = latest + timedelta(days=90)
        for _ in range(8):
            if following > today:
                break
            following += timedelta(days=90)
        # Con un ultimo informe muy antiguo el bucle no alcanza el futuro: nunca se
        # publica una fecha pasada como «proximo informe estimado».
        return following if today < following <= today + timedelta(days=180) else None

    @staticmethod
    def _announced_date(text: str | None) -> date | None:
        """Fecha explícita en un titular IR («... on Monday, August 10, 2026»)."""
        if not text:
            return None
        months = {
            "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
            "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
        }
        match = re.search(
            r"\b(" + "|".join(months) + r")\s+(\d{1,2}),\s+(20\d{2})\b",
            text,
            re.IGNORECASE,
        )
        if match:
            try:
                return date(int(match.group(3)), months[match.group(1).lower()], int(match.group(2)))
            except ValueError:
                return None
        iso = re.search(r"\b(20\d{2})-(\d{2})-(\d{2})\b", text)
        if iso:
            try:
                return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
            except ValueError:
                return None
        return None

    def _catalysts(
        self,
        evidence: dict,
        *,
        db: Session | None = None,
        company: Company | None = None,
    ) -> list[dict]:
        """Catalizadores reales y verificables (sin fechas inventadas).

        Combina, por orden de fiabilidad:
        1) Próximos resultados declarados en ``evidence["sources"]["earnings"]``
           o en ``earnings_dates``.
        2) Catalizadores oficiales persistidos (``official_catalysts.catalysts_for``).
        3) Próxima fecha ex-dividendo futura en ``dividend_records``.
        4) Si no hay ninguna fecha real: una fecha **inferida** por cadencia de
           informes SEC, earnings o dividendos, o anunciada en una nota IR. Se
           marca ``estimated: True`` y nunca se presenta como confirmada.
        """
        sources = (evidence or {}).get("sources") or {}
        earnings = sources.get("earnings") or {}
        catalysts: list[dict] = []
        seen_keys: set[tuple[str, str | None]] = set()

        def _append(item: dict) -> None:
            label = str(item.get("label") or "").strip()
            raw_date = item.get("date")
            key_date = str(raw_date).strip() if raw_date is not None else None
            # Defensivo: todos los llamadores construyen la etiqueta (nunca vacía).
            if not label:  # pragma: no cover
                return
            key = (label.casefold(), key_date)
            if key in seen_keys:
                return
            seen_keys.add(key)
            catalysts.append(item)

        if earnings.get("status") == "ok" and earnings.get("next_date"):
            item: dict = {
                "label": _earnings_label(earnings.get("confirmed")),
                "date": earnings.get("next_date"),
                "source": "earnings_calendar",
            }
            if earnings.get("confirmed") is not None:
                item["confirmed"] = bool(earnings["confirmed"])
            if earnings.get("time"):
                item["time"] = earnings["time"]
            if earnings.get("eps_forecast") is not None:
                item["eps_forecast"] = earnings["eps_forecast"]
            _append(item)

        if db is not None and company is not None:
            from datetime import date as _date

            from sqlalchemy import asc as _asc

            from app.models.entities import DividendRecord, EarningsDate
            from app.services.official_catalysts import TYPE_LABELS, catalysts_for

            today = _date.today()
            if not any(c.get("source") == "earnings_calendar" for c in catalysts):
                next_earnings = db.scalar(
                    select(EarningsDate)
                    .where(
                        EarningsDate.ticker == str(company.ticker or "").upper(),
                        EarningsDate.event_date >= today,
                    )
                    .order_by(_asc(EarningsDate.event_date), _asc(EarningsDate.id))
                )
                if next_earnings is not None:
                    e_item: dict = {
                        "label": _earnings_label(next_earnings.confirmed),
                        "date": next_earnings.event_date.isoformat(),
                        "source": "earnings_calendar",
                    }
                    if next_earnings.confirmed is not None:
                        e_item["confirmed"] = bool(next_earnings.confirmed)
                    if next_earnings.session:
                        e_item["time"] = next_earnings.session
                    if next_earnings.fiscal_label:
                        e_item["fiscal_label"] = next_earnings.fiscal_label
                    _append(e_item)

            for cat in catalysts_for(db, company)[:4]:
                title = str(cat.get("title") or "").strip()
                kind = str(cat.get("kind") or "").strip()
                kind_label = TYPE_LABELS.get(kind, "catalizador oficial")
                label = title[:140] if title else f"Catalizador oficial ({kind_label})"
                c_item: dict = {
                    "label": label,
                    "source": "official_catalyst",
                }
                if cat.get("date"):
                    c_item["date"] = str(cat["date"])
                if cat.get("url"):
                    c_item["url"] = str(cat["url"])
                if cat.get("amount_for_company"):
                    c_item["amount"] = str(cat["amount_for_company"])
                _append(c_item)

            next_div = db.scalar(
                select(DividendRecord)
                .where(
                    DividendRecord.company_id == company.id,
                    DividendRecord.ex_date >= today,
                )
                .order_by(_asc(DividendRecord.ex_date), _asc(DividendRecord.id))
            )
            if next_div is not None:
                _append(
                    {
                        "label": "Próxima fecha ex-dividendo",
                        "date": next_div.ex_date.isoformat(),
                        "source": "dividend_calendar",
                    }
                )

            # Fallback explícitamente inferido: solo cuando no hay ninguna
            # fecha real. Se etiqueta para que la UI no lo venda como confirmado.
            if not catalysts:
                ir_docs = db.scalars(
                    select(Document)
                    .where(
                        Document.company_id == company.id,
                        Document.source_type == "IR",
                        Document.title.is_not(None),
                        or_(
                            Document.title.ilike("%announce%"),
                            Document.title.ilike("%resultados%"),
                            Document.title.ilike("%results%"),
                            Document.title.ilike("%earnings%"),
                        ),
                    )
                    .order_by(desc(Document.published_at), desc(Document.id))
                    .limit(40)
                    .execution_options(include_all_tenants=True)
                ).all()
                announced = sorted(
                    (
                        (event_date, doc.title or "", doc.source_url)
                        for doc in ir_docs
                        if (event_date := self._announced_date(doc.title)) is not None
                        and today < event_date <= today + timedelta(days=400)
                    ),
                    key=lambda item: item[0],
                )
                if announced:
                    event_date, title, source_url = announced[0]
                    ir_item: dict = {
                        "label": "Resultados con fecha anunciada en nota IR",
                        "date": event_date.isoformat(),
                        "source": "ir_announcement",
                    }
                    # La fecha anunciada se extrae del propio título: aquí nunca es "".
                    if title:  # pragma: no branch
                        ir_item["basis"] = title[:200]
                    if source_url:
                        ir_item["url"] = source_url
                    _append(ir_item)

            if not catalysts:
                sec_rows = db.execute(
                    select(Document.title, Document.published_at)
                    .where(
                        Document.company_id == company.id,
                        Document.source_type == "SEC",
                        Document.published_at.is_not(None),
                        or_(Document.title.ilike("10-Q%"), Document.title.ilike("10-K%")),
                    )
                    .order_by(desc(Document.published_at), desc(Document.id))
                    .limit(80)
                    .execution_options(include_all_tenants=True)
                ).all()
                sec_dates = [
                    published.date()
                    for _title, published in sec_rows
                    if published is not None
                ]
                inferred = self._filing_cadence_next(sec_dates, today)
                if inferred is not None:
                    _append(
                        {
                            "label": "Próximo informe periódico (estimado)",
                            "date": inferred.isoformat(),
                            "source": "sec_filing_cadence",
                            "estimated": True,
                            "basis": "intervalo entre los últimos 10-Q/10-K",
                        }
                    )

            if not catalysts:
                # Empresas cuyos documentos SEC no se titulan «10-Q/10-K» (solo «8-K» y
                # «SEC XBRL facts»): la fecha en que se PUBLICO cada informe periódico
                # queda en ``FinancialFact.filed`` (campo ``filed`` de SEC companyfacts).
                # Fecha real de filing, no inventada; el próximo informe sigue siendo una
                # estimación a ~90 días y se marca ``estimated``.
                filed_rows = db.scalars(
                    select(FinancialFact.filed)
                    .where(
                        FinancialFact.company_id == company.id,
                        # Solo hechos SEC (publicos), como la consulta hermana de Documents:
                        # un hecho manual/seed de otro tenant no decide fechas de este.
                        FinancialFact.source_type == "SEC",
                        FinancialFact.is_reported.is_(True),
                        FinancialFact.filed.is_not(None),
                        FinancialFact.filed <= today,
                        FinancialFact.filed >= today - timedelta(days=400),
                    )
                    .distinct()
                    .order_by(desc(FinancialFact.filed))
                    .limit(12)
                    .execution_options(include_all_tenants=True)
                ).all()
                inferred = self._filing_cadence_next([day for day in filed_rows if day is not None], today)
                if inferred is not None:
                    _append(
                        {
                            "label": "Próximo informe periódico (estimado)",
                            "date": inferred.isoformat(),
                            "source": "financial_facts_filing_cadence",
                            "estimated": True,
                            "basis": "fecha de publicación del último informe periódico en la SEC",
                        }
                    )

            if not catalysts:
                earnings_dates = db.scalars(
                    select(EarningsDate.event_date)
                    .where(
                        EarningsDate.ticker == str(company.ticker or "").upper(),
                        EarningsDate.event_date < today,
                    )
                    .order_by(desc(EarningsDate.event_date))
                    .limit(12)
                ).all()
                inferred = self._cadence_next(list(earnings_dates), today)
                if inferred is not None:
                    _append(
                        {
                            "label": "Próximos resultados (estimado)",
                            "date": inferred.isoformat(),
                            "source": "earnings_cadence",
                            "estimated": True,
                            "basis": "intervalo entre resultados anteriores",
                        }
                    )

            if not catalysts:
                dividend_dates = db.scalars(
                    select(DividendRecord.ex_date)
                    .where(
                        DividendRecord.company_id == company.id,
                        DividendRecord.ex_date < today,
                    )
                    .order_by(desc(DividendRecord.ex_date))
                    .limit(12)
                ).all()
                inferred = self._cadence_next(list(dividend_dates), today)
                if inferred is not None:
                    _append(
                        {
                            "label": "Próxima fecha ex-dividendo (estimada)",
                            "date": inferred.isoformat(),
                            "source": "dividend_cadence",
                            "estimated": True,
                            "basis": "intervalo entre dividendos anteriores",
                        }
                    )

        return catalysts[:5]

    def _invalidation_criteria(self, company: Company, valuation: dict) -> list[str]:
        """Condiciones observables que invalidarian la tesis, derivadas del modelo."""
        criteria: list[str] = []
        mos = valuation.get("margin_of_safety")
        base = valuation.get("base_value")
        price = valuation.get("current_price")
        # Criterio grounded en la relación precio/base ACTUAL con benchmark
        # EXPLÍCITO: margin_of_safety es respecto al valor ESPERADO y con la
        # convención única del producto (V - P) / V
        # (observado 2026-10-26: precio 642.62, base 565.21, esperado 656.45,
        # mos = (656.45 - 642.62) / 656.45 = +2,1 %), no respecto al escenario
        # base. Cada margen se declara con SU benchmark; ninguno se usa para
        # re-etiquetar el intento del modelo.
        if base is not None and price is not None:
            if price < base:
                criteria.append(
                    f"El precio supera de forma sostenida el valor base "
                    f"({base:.2f}): el margen de seguridad respecto al "
                    "escenario base desaparece."
                )
            else:
                criteria.append(
                    f"El precio actual ({price:.2f}) ya supera el valor del "
                    f"escenario base ({base:.2f}): sin margen respecto al "
                    "escenario base a este precio."
                )
                expected = valuation.get("expected_value")
                if mos is not None and expected is not None:
                    criteria.append(
                        f"Margen respecto al valor esperado ({expected:.2f}): "
                        f"{percent_es(mos)}; benchmark distinto del escenario "
                        "base: no son el mismo margen."
                    )
        elif mos is not None and base is not None and mos >= 0:
            criteria.append(
                f"El precio supera de forma sostenida el valor base ({base:.2f}): "
                "el margen de seguridad desaparece."
            )
        reverse = valuation.get("reverse_dcf") or {}
        required_growth = reverse.get("required_revenue_growth")
        if required_growth is not None:
            criteria.append(
                f"Los ingresos reales se desvian de forma persistente del "
                f"{percent_es(required_growth)} anual que exige el reverse DCF."
            )
        moat = valuation.get("moat") or {}
        declining = [
            str(item.get("type"))
            for item in (moat.get("moats") or [])
            if item.get("trend") == "declining" and item.get("type")
        ]
        if declining:
            criteria.append(f"Deterioro confirmado del moat: {', '.join(declining)}.")
        if not criteria:
            criteria.append(
                "Tesis en formación: sin criterios automáticos hasta completar la valoración."
            )
        return criteria

    def _scenario_probabilities(
        self, valuation: dict, long_term_model: dict | None = None
    ) -> dict | None:
        """Probabilidades DEL MOTOR que produjo bear/base/bull/esperado.

        Antes salían del modelo a largo plazo, que reparte con otra
        fórmula (base 0,38+0,30·confianza frente a 0,40+0,24·confianza
        del DCF): la tabla de la tesis mezclaba valores de un modelo con
        probabilidades de otro y el esperado no cuadraba con su propia
        tabla (UBER 2026-12-15: 40,08/132,25/330,73 al 28/53/19 % dan
        144,16, pero el esperado publicado era 160,54). Ahora se leen de
        la traza de la valoración y solo se persisten si Σ p·valor
        reproduce el esperado; el modelo a largo plazo solo entra si
        también cuadra (p. ej. valoración derivada de él). Sin cuadre,
        None honesto («pendiente»), nunca una mezcla.
        """
        from app.valuation.scenario_model import probabilities_foot_to_expected

        valuation = valuation or {}
        trace = valuation.get("trace") or {}
        candidates: list[dict] = []

        def _add(raw: object) -> None:
            if isinstance(raw, dict):
                probabilities = {
                    name: raw.get(name) for name in ("bear", "base", "bull")
                }
                if all(isinstance(p, (int, float)) and not isinstance(p, bool)
                       for p in probabilities.values()):
                    candidates.append(probabilities)

        _add(valuation.get("scenario_probabilities"))
        _add(trace.get("scenario_probabilities"))
        _add(trace.get("probabilities"))
        _add((trace.get("reconciliation") or {}).get("scenario_probabilities"))
        trace_scenarios = trace.get("scenarios") or {}
        if isinstance(trace_scenarios, dict):
            _add({
                name: ((trace_scenarios.get(name) or {}).get("definition") or {}).get("probability")
                if isinstance(trace_scenarios.get(name), dict) else None
                for name in ("bear", "base", "bull")
            })
            _add({
                name: (trace_scenarios.get(name) or {}).get("probability")
                if isinstance(trace_scenarios.get(name), dict) else None
                for name in ("bear", "base", "bull")
            })
        model_scenarios = (long_term_model or {}).get("scenarios") or {}
        if isinstance(model_scenarios, dict):
            _add({
                name: (model_scenarios.get(name) or {}).get("probability")
                if isinstance(model_scenarios.get(name), dict) else None
                for name in ("bear", "base", "bull")
            })
        values = {name: valuation.get(f"{name}_value") for name in ("bear", "base", "bull")}
        for probabilities in candidates:
            total = sum(probabilities.values())
            if total <= 0 or not 0.98 <= total <= 1.02:
                continue
            normalized = {name: p / total for name, p in probabilities.items()}
            if probabilities_foot_to_expected(
                normalized, values, valuation.get("expected_value")
            ):
                return normalized
        return None

    @staticmethod
    def _valuation_basis(valuation: dict) -> dict | None:
        """Base por accion de los escenarios tal como los dio el motor (F394).

        None si el motor no informo base: una tesis sin evidencia nunca se
        reescala a otra base.
        """
        basis = valuation.get("value_per_share_basis")
        # Inputs INFERIDO que la valoracion REALMENTE consumio (trace del motor),
        # con la version (id) del input: la procedencia se liga a esto, nunca al
        # ultimo input guardado.
        used = [
            {
                "inferred_input_id": item.get("inferred_input_id"),
                "input_key": item.get("input_key"),
                "value": item.get("value"),
                "base_inferencia": item.get("base_inferencia"),
                "urls_inferencia": list(item.get("urls_inferencia") or []),
            }
            for item in ((valuation.get("trace") or {}).get("inferred_inputs") or [])
            if isinstance(item, dict)
        ]
        convention = (valuation.get("trace") or {}).get("margin_of_safety_convention")
        # Fecha de la cotización que usó el modelo (snapshot de posición o
        # último cierre, NUNCA el precio en vivo): se persiste con la versión
        # para que la ficha, la página de tesis y el memo rotulen el precio
        # como "precio del modelo al <fecha>". None honesto si el motor no la
        # informó: la fecha no se inventa (auditoría v1.0, 2026-10-27).
        price_as_of = (valuation.get("trace") or {}).get("price_as_of")
        price_currency = (valuation.get("trace") or {}).get("price_currency")
        price_backfilled = (valuation.get("trace") or {}).get("price_backfilled_for_thesis")
        engine_version = (valuation.get("trace") or {}).get("model_version")
        model_fp_early = (
            (valuation.get("long_term_model") or {}).get("persistence") or {}
        ).get("input_fingerprint")
        if (
            not basis and not used and not convention and price_as_of is None
            and not model_fp_early and not engine_version
        ):
            return None
        listed = valuation.get("listed_share_values")
        extra = {"inferred_inputs_used": used} if used else {}
        if convention:
            extra["margin_of_safety_convention"] = convention
        # Liga verificable modelo<->tesis: el forecast solo usa horizonte y
        # probabilidades del modelo cuando ESTE fingerprint coincide. Se omite
        # la clave cuando no hay modelo ligado (contrato sin ruido).
        model_fp = (
            (valuation.get("long_term_model") or {}).get("persistence") or {}
        ).get("input_fingerprint")
        return {
            **extra,
            **({"model_input_fingerprint": model_fp} if model_fp else {}),
            # Version del motor de valoracion con la que se genero ESTA tesis
            # (trace["model_version"] la estampa cada motor desde
            # engines/base.MODEL_VERSION): permite avisar cuando el motor
            # cambia aunque no haya datos nuevos (engine_stale). Solo cuando el
            # motor la informo: la clave ausente es «desconocido», no None.
            **({"engine_version": engine_version} if engine_version else {}),
            "price_as_of": price_as_of,
            # Divisa y procedencia de la cotizacion citada: la doctrina es
            # cierre fechado con divisa declarada, no una cifra suelta.
            **({"price_currency": price_currency} if price_currency else {}),
            **({"price_backfilled_for_thesis": price_backfilled} if price_backfilled else {}),
            "value_per_share_basis": str(basis) if basis else None,
            "adr_ratio": valuation.get("adr_ratio"),
            "listed_share_values": (
                {key: float(value) for key, value in listed.items() if value is not None}
                if isinstance(listed, dict)
                else None
            ),
        }

    def _rating(
        self,
        margin_of_safety: float | None,
        audit_passed: bool,
        status: str | None,
        publishable: bool = True,
    ) -> str:
        if status in _NON_VALUATION_STATUSES:
            return status
        if not audit_passed or not publishable:
            return "blocked"
        if margin_of_safety is None:
            return "incomplete_price"
        # Umbrales en margen estándar (V - P)/V, equivalentes EXACTOS a los de
        # antes en potencial V/P - 1 (+30 % y -20 %): 1 - 1/1,3 = 23,08 % y
        # 1 - 1/0,8 = -25 %. El veredicto de cada valoración no cambia.
        if margin_of_safety > margin_of_safety_from_upside(0.30):
            return "attractive"
        if margin_of_safety < margin_of_safety_from_upside(-0.20):
            return "expensive"
        return "watch"

    def _card_summary(
        self,
        company: Company,
        valuation: dict,
        hypothesis: str,
        news_items: list[dict] | None = None,
        long_term_model: dict | None = None,
    ) -> str:
        """Resumen de la tarjeta "Ultima tesis": legible y en el idioma de la UI.

        La hipotesis ya se deriva solo de datos del modelo (nunca inventada);
        los estados incompletos anaden su salvedad honesta en castellano.
        El detalle de motor (bucket/engine) vive en el memo completo, no en
        la tarjeta.

        Las noticias entran como TITULARES citados VERBATIM solo cuando la
        ingesta guardo el titular original del medio (source_headline); sin
        el, el resumen compuesto por la app se presenta SIN comillas y sin
        atribuirselo al medio. La fecha solo se imprime etiquetada segun su
        procedencia (publicacion del medio, primer avistamiento GDELT o fecha
        de ingesta) y "recientes" solo se afirma cuando hay una fecha de
        publicacion real dentro de la ventana de recencia. Sin noticias
        ingeridas no se anade nada.
        """
        base: str
        # Presente-excluido (tenemos el dato, fuera de periodo del ancla) NO se
        # lista como ausente en la tarjeta: pedirlo al usuario seria falso.
        # Sigue bloqueando la valoracion (gating intacto en missing_inputs);
        # aqui solo se explica aparte, igual que en la seccion 21 del memo.
        excluded_items = [
            item
            for item in (valuation.get("excluded_inputs") or [])
            if isinstance(item, dict) and item.get("metric")
        ]
        excluded_note = ""
        if excluded_items:
            excluded_note = (
                " Otros datos ya los tenemos: "
                + "; ".join(
                    _excluded_reason_es(item)
                    for item in sorted(excluded_items, key=lambda i: str(i.get("metric")))
                )
                + "."
            )
        # Los datos que faltan de verdad son la union de la valoracion y el
        # modelo de largo plazo (mismo criterio que la seccion 21): la tarjeta
        # no puede decir «faltan datos basicos» cuando los pendings concretos
        # (margen FCF, WACC) vienen del modelo y se listan al lado.
        missing_all = list(valuation.get("missing_inputs") or [])
        if long_term_model:
            for key in (long_term_model.get("missing_inputs") or []):
                if key not in missing_all:
                    missing_all.append(key)
        ask, _pres = _split_missing_ask(missing_all, excluded_items)
        if valuation.get("status") == "quema_de_caja":
            # Veredicto del motor (dato reportado, fuente y motivo): no es un
            # hueco de datos, no decimos "faltan".
            base = (valuation.get("trace") or {}).get("reason") or (
                "Quema de caja: el margen FCF reportado es negativo; no "
                "publicamos rango de valoración."
            )
        elif valuation.get("status") == "insufficient_data":
            if ask:
                missing = ", ".join(term_es(k) for k in ask)
                faltan = f"faltan {missing}. "
            elif excluded_items:
                # Todo lo que falta esta presente-excluido: no se pide nada
                # como ausente (seria falso) y los excluidos se explican en
                # la nota. No decimos «ya tenemos los datos que faltan»: un
                # dato fuera de periodo o no utilizable no alimenta el calculo.
                faltan = "la valoración no es calculable con los datos utilizables en el periodo ancla. "
            else:
                faltan = "faltan datos financieros basicos. "
            base = (
                f"Tesis de {company.ticker} no publicable todavía: {faltan}"
                "Ningún valor justo debe considerarse fiable hasta completar las fuentes."
                f"{excluded_note}"
            )
        elif valuation.get("status") == "partial":
            missing = ", ".join(term_es(k) for k in ask) or "algunos inputs"
            base = f"{hypothesis} Faltan {missing} (ver sección 13 del memo).{excluded_note}"
        else:
            base = hypothesis

        quotes: list[str] = []
        summaries: list[str] = []
        all_recent_publications = True
        for item in (news_items or [])[:2]:
            headline = item.get("source_headline")
            headline = str(headline).strip() if isinstance(headline, str) else ""
            title = str(item.get("title") or "").strip()
            text = headline or title
            if not text:
                continue
            text = clip_words(text, 140, ellipsis="...")
            source = str(item.get("source") or "").strip()
            date_label = self._news_date_label(item)
            attribution = ", ".join(part for part in (source, date_label) if part)
            if headline:
                # Cita verbatim: solo el titular que el medio publico.
                quotes.append(f'"{text}" ({attribution})' if attribution else f'"{text}"')
                if not (
                    item.get("date_source") == "source" and self._news_is_recent(item)
                ):
                    all_recent_publications = False
            else:
                # Resumen compuesto por la app: nunca entrecomillado ni
                # atribuido como titular del medio.
                summaries.append(f"{text} ({attribution})" if attribution else text)
        if quotes:
            # "Recientes" solo si TODOS los citados son publicaciones reales
            # dentro de la ventana (0..30 dias); un solo titular viejo o de
            # procedencia no-publicacion rebaja la etiqueta del grupo.
            label = (
                "Titulares recientes"
                if all_recent_publications
                else "Titulares materiales destacados"
            )
            base = f"{base} {label}: {'; '.join(quotes)}."
        if summaries:
            base = f"{base} Noticias relevantes: {'; '.join(summaries)}."
        return base

    @staticmethod
    def _news_date_label(item: dict) -> str | None:
        """Etiqueta la fecha segun su procedencia; sin procedencia no se imprime."""
        raw = str(item.get("date") or "").strip()
        if not raw:
            return None
        # Fecha en es-ES dentro de la frase («17 de octubre de 2026»), nunca
        # en formato ISO: date_es devuelve el valor intacto si no lo reconoce.
        day = date_es(raw[:10])
        date_source = item.get("date_source")
        if date_source == "source":
            return f"publicado el {day}"
        if date_source == "gdelt_first_seen":
            return f"visto en GDELT el {day}"
        if date_source == "ingested_at_fallback":
            return f"fecha de ingesta {day}"
        return None

    @staticmethod
    def _news_is_recent(item: dict, window_days: int = 30) -> bool:
        """Recencia real: fecha de publicacion dentro de la ventana."""
        raw = str(item.get("date") or "").strip()
        if not raw:
            return False
        try:
            published = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return False
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        delta_days = (datetime.now(UTC) - published).days
        # Una fecha FUTURA no es una publicacion reciente: se rechaza igual
        # que una demasiado vieja.
        return 0 <= delta_days <= window_days

    def _build_claims(
        self,
        company: Company,
        facts: dict[str, FinancialFact],
        valuation: dict,
        derived: dict[str, list[int]] | None = None,
        derived_evidence: dict[int, dict] | None = None,
    ) -> list[dict]:
        """Build structured claims. Metadata is non-material; facts are material."""
        claims: list[dict] = []

        # Non-material metadata — must not gate the audit as unsupported "financial" claims.
        claims.append(
            {
                "claim_id": f"{company.ticker}:company_type",
                "subject": company.ticker,
                "predicate": "company_type",
                "object": company.company_type,
                "claim": f"{company.ticker} se sigue como {_code_es(company.company_type)}.",
                "source_id": None,
                "source_type": "company_master",
                "confidence": 1.0,
                "material": False,
                "materiality": "metadata",
                "verification_state": "internal",
            }
        )
        claims.append(
            {
                "claim_id": f"{company.ticker}:valuation_model",
                "subject": company.ticker,
                "predicate": "valuation_model",
                "object": company.valuation_model,
                "claim": f"Método de valoración elegido: {_code_es(company.valuation_model)}.",
                "source_id": None,
                "source_type": "company_master",
                "confidence": 1.0,
                "material": False,
                "materiality": "metadata",
                "verification_state": "internal",
            }
        )

        for metric, fact in facts.items():
            claim_text = _metric_claim_statement(company.ticker, metric, fact)
            if metric == "net_debt" and not fact.is_reported and _no_financial_debt_note(fact):
                # Matiz visible del criterio EXEL: la cifra es -caja por
                # ausencia de concepto de deuda, no un cero reportado.
                claim_text = f"{claim_text} Calculada; sin deuda financiera reportada."
            claims.append(
                {
                    "claim_id": f"{company.ticker}:{metric}:{fact.period}",
                    "subject": company.ticker,
                    "predicate": metric,
                    "object": float(fact.value),
                    "unit": fact.unit,
                    "period": fact.period,
                    "claim": claim_text,
                    "source_id": fact.source_id,
                    "source_type": fact.source_type,
                    "source_document_id": fact.source_id,
                    "confidence": float(fact.confidence),
                    "material": metric
                    in {"revenue", "free_cash_flow", "net_debt", "shares_diluted", "fcf_margin"},
                    "materiality": "high"
                    if metric in {"revenue", "free_cash_flow", "shares_diluted"}
                    else "medium",
                    "verification_state": "reported" if fact.is_reported else "derived",
                    # Fecha de publicación del filing y accession: la fecha
                    # real de la evidencia, no la de ingesta/generación.
                    "filed": fact.filed.isoformat() if getattr(fact, "filed", None) else None,
                    "accession_number": getattr(fact, "accession_number", None),
                }
            )
            if not fact.is_reported:
                # Trazabilidad del derivado: ids de los hechos reportados
                # (con fuente) de los que sale la cifra (p. ej. deuda neta =
                # deuda total - caja). Solo se emite si CADA componente esta
                # verificado (existe, reportado, con fuente, misma empresa y
                # periodo); si no, la claim se queda sin derived_from y el
                # auditor la bloquea: avisar en vez de ocultar.
                components = (derived or {}).get(metric)
                if components and derived_evidence and all(
                    SourceAuditor._component_ok(
                        derived_evidence.get(cid), company.ticker, fact.period
                    )
                    for cid in components
                ):
                    claims[-1]["derived_from"] = list(components)

        if valuation.get("status") in _NON_VALUATION_STATUSES:
            status = valuation.get("status")
            if status == "quema_de_caja":
                claim_text = (
                    f"El valor razonable de {company.ticker} no se publica: "
                    f"{(valuation.get('trace') or {}).get('reason') or 'quema de caja (margen FCF reportado negativo)'}."
                )
            else:
                claim_text = (
                    f"El valor razonable de {company.ticker} está bloqueado a la espera de: "
                    f"{', '.join(_code_es(m) for m in (valuation.get('missing_inputs') or []))}."
                )
            claims.append(
                {
                    "claim_id": f"{company.ticker}:valuation_blocked",
                    "subject": company.ticker,
                    "predicate": "valuation_status",
                    "object": status,
                    "claim": claim_text,
                    "source_id": None,
                    "source_type": "valuation_engine",
                    "confidence": 1.0,
                    "material": False,
                    "materiality": "process",
                    "verification_state": "system",
                }
            )

        assumed = (valuation.get("trace") or {}).get("assumed")
        if (valuation.get("trace") or {}).get("valuation_basis") == "indicative_assumptions" and assumed:
            claims.append(
                {
                    "claim_id": f"{company.ticker}:indicative_assumptions",
                    "subject": company.ticker,
                    "predicate": "valuation_assumptions",
                    "object": "indicative",
                    "claim": (
                        f"El rango indicativo de {company.ticker} supone "
                        f"un margen FCF base de {_pct_es(assumed.get('fcf_margin_base'))} "
                        f"(banda {_band_es(assumed.get('fcf_margin_band'))})"
                        + (
                            " y un suelo de ingresos de $1"
                            if assumed.get("revenue_floor_used")
                            else ""
                        )
                        + "; no son datos reportados."
                    ),
                    "source_id": None,
                    "source_type": "valuation_engine",
                    "confidence": 1.0,
                    "material": False,
                    "materiality": "process",
                    "verification_state": "assumption",
                }
            )

        return claims

    def _facts_markdown(self, facts: dict[str, FinancialFact]) -> str:
        if not facts:
            return (
                "No hay un snapshot financiero coherente disponible. "
                "Ingiere hechos SEC/FMP antes de cualquier valoración publicable."
            )
        rows = [
            "| Métrica | Valor | Unidad | Periodo | Fuente |",
            "| --- | ---: | --- | --- | --- |",
        ]
        for metric, fact in facts.items():
            rows.append(
                f"| {term_es(metric)} | {format_compact_es(fact.value) or number_es(fact.value)} | {unit_es(fact.unit)} | {fact.period} | "
                f"{term_es(fact.source_type)} #{fact.source_id or 's/d'} |"
            )
        return "\n".join(rows)

    @staticmethod
    def _missing_split(valuation: dict, excluded_present: list | None) -> tuple[str, str]:
        """Ausentes reales vs presentes-no-utilizables (p. ej. ingresos
        reportados 0): listar los segundos como «Faltan» contradice el
        compendio. Devuelve (bloque_faltan, bloque_presentes)."""
        ausentes, presentes_items = _split_missing_ask(
            list(valuation.get("missing_inputs") or []), excluded_present
        )
        faltan = "\n".join(f"- {term_es(item)}" for item in ausentes)
        presentes = "\n".join(
            f"- {e.get('detail') or term_es(e.get('metric'))} (presente, no utilizable: no es un dato ausente)"
            for e in presentes_items
        )
        return faltan, presentes

    def _valuation_markdown(self, valuation: dict, excluded_present: list | None = None) -> str:
        if valuation.get("status") == "quema_de_caja":
            reason = (valuation.get("trace") or {}).get("reason") or (
                "La empresa quema caja (margen FCF reportado negativo)."
            )
            return (
                "**SIN VALORACIÓN — quema de caja**\n\n"
                f"Motor: {term_es((valuation.get('trace') or {}).get('engine', 'unknown'))}\n\n"
                f"{reason}\n\n"
                "GerarAI no publica un valor justo a partir de supuestos de arranque."
            )

        if valuation.get("status") == "insufficient_data":
            faltan, presentes = self._missing_split(valuation, excluded_present)
            presentes_block = (
                f"\n\nPresentes pero no utilizables:\n{presentes}" if presentes else ""
            )
            return (
                "**SIN VALORACIÓN — datos insuficientes**\n\n"
                f"Motor: {term_es((valuation.get('trace') or {}).get('engine', 'unknown'))}\n\n"
                f"Faltan:\n{faltan or '- inputs requeridos'}{presentes_block}\n\n"
                "GerarAI no publica un valor justo a partir de supuestos de arranque."
            )

        if valuation.get("status") == "partial":
            trace = valuation.get("trace") or {}
            assumed = trace.get("assumed") or {}
            faltan_p, presentes_p = self._missing_split(valuation, excluded_present)
            missing = faltan_p + ("\n" + presentes_p if presentes_p else "")
            supuestos = (
                f"margen FCF base {_pct_es(assumed.get('fcf_margin_base'))} "
                f"(banda {_band_es(assumed.get('fcf_margin_band'))})"
                + ("; suelo de ingresos de 1 $ (sin ingresos coherentes)" if assumed.get("revenue_floor_used") else "")
                + f"; crecimiento de ingresos {_pct_es(assumed.get('revenue_growth'))}"
                + f"; WACC {_pct_es(assumed.get('wacc'))}"
                + f"; terminal {_pct_es(assumed.get('terminal_growth'))}"
            )
            return (
                "**RANGO INDICATIVO PARCIAL — no es un valor justo final**\n\n"
                f"Motor: {term_es(trace.get('engine', 'unknown'))} "
                f"(base: {_code_es(trace.get('valuation_basis', 'indicative_assumptions'))}).\n\n"
                f"{self._range_lines(valuation)}\n\n"
                f"Supuestos del motor de valoración (NO son datos reportados): {supuestos}. "
                "N/D significa que este motor no los pudo fijar; el modelo a largo plazo "
                "usa otros supuestos, con su procedencia en la sección 22.\n\n"
                f"DCF inverso frente a precio de mercado: ver sección 14.\n\n"
                "Aún falta antes de publicar:\n"
                f"{missing or '- este motor no lista inputs faltantes; revisa los datos pendientes de la sección 21'}\n\n"
                f"{_notice_es(trace)}"
            )

        return "\n".join(
            [
                f"- Estado: `{valuation.get('status')}` publicable={valuation.get('publishable')}",
                *self._range_lines(valuation).split("\n"),
                f"- Fuente de inputs: {term_es((valuation.get('trace') or {}).get('input_source', 'unknown'))}",
                f"- Motor: {term_es((valuation.get('trace') or {}).get('engine', 'unknown'))}",
                *valuation_method_lines(valuation),
            ]
        )

    def _range_lines(self, valuation: dict) -> str:
        price = valuation.get("current_price")
        mos = valuation.get("margin_of_safety")
        price_txt = f"{price:.2f}" if price is not None else "N/D (sin precio de mercado)"
        mos_txt = percent_es(mos) if mos is not None else "N/D (requiere precio de mercado)"

        def fmt(v):
            return f"{v:.2f}" if v is not None else "N/D"

        return "\n".join(
            [
                f"- Precio actual: {price_txt}",
                f"- Valor bear: {fmt(valuation.get('bear_value'))}",
                f"- Valor base: {fmt(valuation.get('base_value'))}",
                f"- Valor bull: {fmt(valuation.get('bull_value'))}",
                f"- Valor esperado: {fmt(valuation.get('expected_value'))}",
                f"- Margen de seguridad: {mos_txt}",
            ]
        )

    @staticmethod
    def _moat_score(value) -> str:
        """Puntuacion de moat legible: ausente = N/D, nunca 0 inventado."""
        return "N/D" if value is None else f"{value:.2f}"

    def _moat_markdown(self, company: Company, valuation: dict) -> str:
        moat = valuation.get("moat") or empty_moat_framework(
            company.company_type, company.factor_tags or [], company.special_risks or []
        )
        lines = [
            moat.get("note", "Se requiere evidencia con fuente antes de afirmaciones cualitativas finales."),
            "",
            "| Tipo | Fuerza | Tendencia | Confianza | Estado |",
            "| --- | ---: | --- | ---: | --- |",
        ]
        for item in moat.get("moats") or []:
            # Ausente = N/D, nunca 0: un 0.00 seria un dato inventado y un
            # None romperia el formato.
            lines.append(
                f"| {item.get('type')} | {self._moat_score(item.get('strength'))} | {item.get('trend')} | "
                f"{self._moat_score(item.get('confidence'))} | {item.get('status')} |"
            )
        return "\n".join(lines)

    def _earnings_markdown(self, sources: dict) -> str:
        earnings = sources.get("earnings") or {}
        transcript = sources.get("transcript") or {}
        lines = [
            "Las afirmaciones de las calls se guardan aparte y se verifican después contra lo reportado."
        ]
        if earnings.get("status") == "ok":
            extra = f" {_hora_es(earnings['time'])}" if earnings.get("time") else ""
            eps = earnings.get("eps_forecast")
            eps_txt = f", EPS estimado {eps}" if eps is not None else ""
            # Firme solo con fecha confirmada; False/None (desconocido) = estimado,
            # igual que la etiqueta del catalizador en la ficha.
            label = _earnings_label(earnings.get("confirmed"))
            lines.append(f"{label}: {earnings.get('next_date')}{extra}{eps_txt}.")
        else:
            lines.append(
                f"Próximos resultados: pendiente ({earnings.get('detail', 'sin fecha de resultados')})."
            )
            if earnings.get("action"):
                lines.append(f"Acción: {earnings['action']}")
        if transcript.get("status") == "ok":
            lines.append(
                f"Última transcripción: {transcript.get('title')} ({transcript.get('period')})."
            )
        else:
            lines.append(
                f"Transcripción: {str(transcript.get('detail', 'pendiente transcripción')).rstrip('. ')}."
            )
            if transcript.get("action"):
                lines.append(f"Acción: {transcript['action']}")
        return "\n".join(lines)

    def _news_markdown(self, sources: dict) -> str:
        news = sources.get("news") or {}
        base = (
            "Las noticias materiales requieren auditoría de fuentes y aprobación "
            "humana antes de versionar la tesis."
        )
        recent = sources.get("recent_events") or {}
        if recent.get("sources_checked") is not None:
            # Hechos recientes con fecha y fuente (SEC, comunicados, IR,
            # noticias), de más nuevo a más antiguo: sustituyen a la lista
            # «por materialidad», que dejaba fuera lo último.
            from app.services.recent_material_events import recent_events_markdown

            return f"{base}\n\n{recent_events_markdown(recent)}"
        items = news.get("items") or []
        if not items:
            pending = news.get("detail", "sin noticias ingeridas")
            action = f" Acción: {news['action']}" if news.get("action") else ""
            return f"{base}\nÚltimas noticias materiales: pendiente ({pending}).{action}"
        rows = [base, "", "Últimas noticias materiales:"]
        for item in items:
            rows.append(
                f"- {item.get('date', '?')} [{item.get('source', '?')}] "
                f"{item.get('title', '')} (materialidad {item.get('materiality', '?')})"
            )
        return "\n".join(rows)

    def _sources_markdown(self, sources: dict) -> str:
        ok: list[str] = ["- Semilla maestra de la empresa"]
        pending: list[str] = []
        labels = {
            "fundamentals": "Fundamentales",
            "market": "Precio/perfil de mercado",
            "filings": "Filings 10-K/10-Q/8-K",
            "news": "Noticias",
            "earnings": "Fecha de resultados",
            "transcript": "Transcripción",
            "ir": "Relación con inversores",
            "external_theses": "Tesis externas",
            "insider": "Insiders (Form 4)",
            "holders": "Fondos (13F)",
        }
        for key, label in labels.items():
            block = sources.get(key) or {}
            if block.get("status") == "ok":
                detail = self._source_ok_detail(key, block)
                ok.append(f"- {label}: conseguido ({detail})")
            else:
                reason = block.get("detail", "pendiente") if block else "no intentado"
                action = f" | Acción: {block['action']}" if block.get("action") else ""
                pending.append(f"- {label}: pendiente ({reason}){action}")
        lines = ["Conseguido:"] + ok
        if pending:
            lines += ["", "Pendiente:"] + pending
        return "\n".join(lines)

    def _source_ok_detail(self, key: str, block: dict) -> str:
        if key == "fundamentals":
            metrics = ", ".join(block.get("metrics") or [])
            if block.get("detail"):
                timestamp = block.get("last_refreshed_at")
                return f"{block['source']}: {block['detail']}" + (f" Fecha: {timestamp}." if timestamp else "")
            imported = block.get("facts_imported") or 0
            already = block.get("already_present") or 0
            if imported == 0 and already:
                # Refresco sin novedades: los hechos ya estaban importados.
                # El copy anterior («0 hechos: <metricas>») se contradecia:
                # decia 0 hechos y a la vez listaba metricas cubiertas.
                base = f"{block.get('source')}: {already} hechos ya importados, sin novedades"
            else:
                base = f"{block.get('source')}, {imported} hechos importados"
                if already:
                    base += f" ({already} ya presentes)"
            return base + (f". Métricas cubiertas: {metrics}" if metrics else "")
        if key == "market":
            parts = []
            if block.get("price") is not None:
                parts.append(f"precio {block['price']}")
            if block.get("market_cap") is not None:
                parts.append(f"capitalización {block['market_cap']:.0f}")
            if block.get("name"):
                parts.append(f"nombre '{block['name']}'")
            return f"{block.get('source')}" + (f": {', '.join(parts)}" if parts else "")
        if key == "filings":
            forms = ", ".join(
                f"{i.get('form')} {i.get('filing_date')}" for i in (block.get("items") or [])
            )
            return f"{block.get('source')}: {forms}"
        if key == "news":
            return f"{len(block.get('items') or [])} eventos materiales"
        if key == "earnings":
            return f"próximos {block.get('next_date')}"
        if key == "transcript":
            return f"{block.get('title')} ({block.get('period')})"
        if key == "ir":
            titles = "; ".join(
                str(i.get("title") or "") for i in (block.get("items") or [])[:3]
            )
            return f"{block.get('source')}: {len(block.get('items') or [])} comunicados ({titles})"
        if key == "external_theses":
            return f"{len(block.get('items') or [])} tesis pegadas"
        if key == "insider":
            buys, sells = block.get("buys") or {}, block.get("sells") or {}
            return (
                f"{block.get('source')}: {buys.get('trades', 0)} compras y "
                f"{sells.get('trades', 0)} ventas en {block.get('window_days')} días. "
                f"{block.get('reading')}"
            )
        if key == "holders":
            return (
                f"{block.get('source')}: {block.get('holders_count', 0)} de "
                f"{block.get('managers_with_data', 0)} gestores revisados lo declaran "
                f"(periodo {block.get('report_date') or 'sin fecha'})"
            )
        return str(block.get("source") or "ok")

    @staticmethod
    def _provenance_markdown(items: list[dict]) -> str:
        if not items:
            return "Sin inputs etiquetables: el modelo no tiene aún datos con procedencia."
        lines = [
            "Cada input del modelo lleva su etiqueta: **dato** (línea reportada "
            "con cita), **derivado** (fórmula documentada + inputs), "
            "**estimacion_llm** (método + confianza) o **supuesto** (justificación).",
            "",
            "| input | etiqueta | valor | método | cita |",
            "|---|---|---|---|---|",
        ]
        for item in items:
            value = item.get("value")
            value_txt = "s/d" if value is None else number_es(f"{float(value):.4g}")
            facts = item.get("source_fact_ids") or []
            ids = ", ".join(str(f) for f in facts)
            citation = (f"{len(facts)} hecho citado ({ids})" if len(facts) == 1 else f"{len(facts)} hechos citados ({ids})") if facts else "-"
            method = (item.get("method") or "-").replace("|", "/")
            label = str(item.get("label"))
            if item.get("validez") == "consumido_hoy_no_valido":
                # La valoracion lo consumio siendo valido; las reglas actuales
                # ya no lo aceptarian. Se declara, no se oculta.
                label = f"{label} (consumido, hoy no válido)"
            lines.append(
                f"| {term_es(item.get('key'))} | {label} | {value_txt} | {method} | {citation} |"
            )
        return "\n".join(lines)

    # Human-in-the-loop (spec 2026-09-30): la tesis sale SIEMPRE con lo que
    # hay; lo que falta se declara pendiente y se pide, nunca se inventa.
    _PENDING_INPUT_HINTS = {
        "revenue_history_two_periods": (
            "faltan al menos dos períodos de ingresos reportados; llegan con el "
            "10-K/10-Q más reciente (SEC) o la presentación de resultados."
        ),
        "normalized_fcf_margin": (
            "falta el margen FCF normalizado; se deriva de cash-flows reportados "
            "o se aporta como supuesto etiquetado (método + fecha)."
        ),
        "normalized_fcf_or_fcf_margin": (
            "falta un FCF o margen FCF reportado; si hay un margen estimado con base "
            "y fuentes https, se usa solo como valor indicativo no publicable."
        ),
        "net_debt": (
            "falta la deuda neta; se deriva de deuda total menos efectivo (mismo "
            "período) cuando ambos constan en un filing."
        ),
        "shares_diluted": (
            "faltan las acciones diluidas; constan en el último 10-K/10-Q o en "
            "la presentación de resultados."
        ),
        "traceable_wacc": (
            "el WACC no es trazable a una métrica calculada; se aporta como "
            "supuesto documentado (método + fecha + inputs)."
        ),
        "fiscal_year": (
            "falta el ejercicio fiscal de anclaje; llega con los filings anuales."
        ),
    }

    @classmethod
    def _pending_input_hint(cls, key: str) -> str:
        if key in cls._PENDING_INPUT_HINTS:
            return cls._PENDING_INPUT_HINTS[key]
        return (
            "dato pendiente: se aporta con fuente verificable (filing, KPI "
            "aprobado o supuesto etiquetado) y la tesis se regenera al "
            "incorporarlo."
        )

    def _pendings_markdown(
        self,
        valuation: dict,
        long_term_model: dict,
        sources: dict,
        fact_sources: dict[int, dict] | None = None,
    ) -> str:
        excluded_items = [
            item
            for item in (valuation.get("excluded_inputs") or [])
            if isinstance(item, dict) and item.get("metric")
        ]
        # Presente-excluido (tenemos el dato, fuera de periodo del ancla) NO
        # se lista como ausente: pedirlo al usuario seria falso. Sigue
        # bloqueando la valoracion internamente; aqui solo se explica aparte.
        missing = sorted(
            str(k)
            for k in _split_missing_ask(
                sorted(
                    set(
                        (valuation.get("missing_inputs") or [])
                        + (long_term_model.get("missing_inputs") or [])
                    )
                ),
                list(excluded_items),
            )[0]
        )
        lines: list[str] = []
        if missing:
            lines.append(
                "Inputs que faltan para completar la tesis. La tesis se publica "
                "con lo que hay; estos datos se piden al usuario y nunca se "
                "inventan:"
            )
            for key in missing:
                lines.append(f"- `{key}`: {self._pending_input_hint(key)}")
        # Politica del producto: un supuesto sin base documentada no se muestra como
        # INFERIDO; se declara N/D (sin datos), igual que cualquier input pendiente.
        nd_keys = sorted(
            {
                str(item.get("key"))
                for item in classify_origin(build_inputs_provenance(long_term_model), fact_sources or {})
                if item.get("origen") == "INFERIDO" and item.get("base_documentada") is False
            }
        )
        if nd_keys:
            if lines:
                lines.append("")
            lines.append(
                "Supuestos sin base documentada (N/D, no se muestran como inferidos):"
            )
            for key in nd_keys:
                lines.append(f"- `{key}`: N/D (supuesto sin base documentada).")
        excluded = [
            item
            for item in (valuation.get("excluded_inputs") or [])
            if isinstance(item, dict) and item.get("metric")
        ]
        if excluded:
            if lines:
                lines.append("")
            lines.append(
                "Datos que ya tenemos aunque no alimentan la valoración:"
            )
            for item in sorted(excluded, key=lambda i: str(i.get("metric"))):
                lines.append(
                    f"- `{item['metric']}` ({term_es(str(item['metric']))}): "
                    f"{_excluded_reason_es(item)}."
                )
        pending_sources = [
            (name, block.get("source"), block.get("detail"))
            for name, block in sorted((sources or {}).items())
            if isinstance(block, dict) and block.get("status") == "pending"
        ]
        if pending_sources:
            if lines:
                lines.append("")
            lines.append("Fuentes de evidencia pendientes de captura:")
            for name, source, detail in pending_sources:
                suffix = f" ({detail})" if detail else ""
                lines.append(f"- {name}: {source or 'fuente no disponible'}{suffix}")
        if not lines:
            return "Sin datos pendientes: la tesis se apoya en la evidencia disponible."
        return "\n".join(lines)

    def _history_markdown(self, db: Session, company: Company) -> str:
        """Serie anual reportada de ingresos y beneficio operativo (liston C).

        Solo hechos reales, reportados y anuales del tenant: se excluyen
        trimestres, no-reportados y fuentes no reales (seed, manual, test,
        dummy, placeholder; mismo criterio que claim_drift). Duplicados por
        (ejercicio, metrica): gana la fila mas reciente (id mas alto), que
        recoge la ultima reexpresion reportada. Lo que la ingesta no cubre se
        declara como hueco, nunca se inventa una cifra.
        """
        rows = db.scalars(
            select(FinancialFact).where(
                *tenant_filters(db, FinancialFact),
                FinancialFact.company_id == company.id,
                FinancialFact.metric.in_(("revenue", "operating_income")),
                FinancialFact.is_reported.is_(True),
                FinancialFact.source_type.notin_(NOT_SOURCE_TYPES),
                FinancialFact.fiscal_year.isnot(None),
                or_(
                    FinancialFact.fiscal_quarter.is_(None),
                    func.upper(FinancialFact.fiscal_quarter).in_(("", "FY", "ANNUAL")),
                ),
            )
        ).all()
        # Orden ascendente resuelto en Python: el plan de SQLite puede
        # devolver orden de indice y enmascarar una regresion; la serie debe
        # salir ordenada por ejercicio en cualquier motor.
        rows = sorted(rows, key=lambda fact: (fact.fiscal_year, fact.id))
        by_year: dict[int, dict[str, FinancialFact]] = {}
        for fact in rows:
            # Duplicado (ejercicio, metrica): el id mas alto (mas reciente)
            # pisa al anterior: la ultima reexpresion es la vigente.
            by_year.setdefault(fact.fiscal_year, {})[fact.metric] = fact
        revenue_years = sorted(year for year, metrics in by_year.items() if "revenue" in metrics)
        if not revenue_years:
            return (
                "Sin datos anuales de ingresos reportados en la ingesta: la "
                "serie historica esta pendiente (hueco declarado, no estimado)."
            )

        def _source_label(fact: FinancialFact) -> str:
            if fact.source_id is not None:
                return f"{fact.source_type} #{fact.source_id}"
            return fact.source_type

        lines = [
            "| Ejercicio | Ingresos | Beneficio operativo | Margen operativo | Moneda | Fuente |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for year in revenue_years[-10:]:
            metrics = by_year[year]
            revenue = metrics["revenue"]
            ebit = metrics.get("operating_income")
            same_unit = ebit is None or ebit.unit == revenue.unit
            if ebit is not None and revenue.value and same_unit:
                ebit_text = format_compact_es(ebit.value) or number_es(ebit.value)
                margin_text = percent_es(float(ebit.value / revenue.value))
            else:
                ebit_text = "s/d"
                margin_text = "s/d"
            unit_text = revenue.unit
            if ebit is not None and not same_unit:
                unit_text = f"{revenue.unit}/{ebit.unit} (unidades distintas)"
            source_labels = [_source_label(revenue)]
            if ebit is not None:
                ebit_label = _source_label(ebit)
                if ebit_label != source_labels[0]:
                    source_labels.append(ebit_label)
            source_text = " / ".join(source_labels)
            if len(source_labels) > 1:
                source_text += " (fuentes distintas)"
            revenue_text = format_compact_es(revenue.value) or number_es(revenue.value)
            lines.append(
                f"| FY{year} | {revenue_text} | {ebit_text} | {margin_text} | {unit_text} | {source_text} |"
            )
        if len(revenue_years) < 5:
            lines.append(
                f"\nSerie corta: {len(revenue_years)} ejercicios reportados en la "
                "ingesta; el liston pide 5. Se muestran todos, sin rellenar huecos."
            )
        if not any("operating_income" in metrics for metrics in by_year.values()):
            lines.append(
                "\nSin beneficio operativo reportado: el margen operativo queda "
                "pendiente (hueco declarado, no estimado)."
            )
        return "\n".join(lines)

    def _contratesis_markdown(self, company: Company) -> str:
        """Contratesis (liston F): los riesgos registrados y el caso de salir
        mal sin que la empresa empeore (de-rating). Si la ingesta registra
        menos de 3 riesgos especificos, el hueco se declara: nunca se
        inventan riesgos para cubrir el liston.
        """
        # Limpieza antes de contar: blancos/None no son riesgos, todo se
        # normaliza a str y se recorta (un "alpha risk " con espacio final es
        # duplicado de "alpha risk"), y la deduplicacion va tras term_es
        # (dos codigos pueden traducir igual).
        raw_risks = [
            str(risk).strip() for risk in (company.special_risks or []) if risk and str(risk).strip()
        ]
        risks = list(dict.fromkeys(term_es(risk) for risk in raw_risks))
        lines = ["Contratesis:"]
        if risks:
            lines.extend(f"- Riesgo {i}: {risk}" for i, risk in enumerate(risks, start=1))
        else:
            lines.append("Sin riesgos específicos registrados en la ingesta.")
        if len(risks) < 3:
            lines.append(
                f"La ingesta registra {len(risks)} riesgos específicos; el "
                "listón pide al menos 3: hueco declarado, pendiente de la "
                "lectura de la sección Risk Factors del último 10-K."
            )
        lines.append(
            "La tesis sale mal sin que la empresa empeore si el "
            "mercado deja de pagar el múltiplo que paga hoy (de-rating): "
            "el precio cae aunque los resultados mejoren. Este riesgo no "
            "depende de la ejecución de la compañía."
        )
        return "\n".join(lines)

    def _adjusted_multiple_line(self, db: Session, company: Company, valuation: dict) -> str:
        """Múltiplo ajustado con motivo (listón D).

        Precio/FCF actual y valor-base/FCF por acción, solo con hechos
        reportados y anuales del tenant (mismo criterio que la serie del
        listón C: sin trimestres, sin fuentes seed/manual/test/dummy/
        placeholder; duplicados por métrica: gana la fila más reciente).
        El motivo del ajuste es el crecimiento que descuenta el precio
        (DCF inverso). FCF no positivo o inputs ausentes se declaran como
        hueco: nunca se publica un múltiplo sin sentido económico.
        """
        import math

        base_value = valuation.get("base_value")
        price = valuation.get("current_price")
        if (
            isinstance(base_value, bool)
            or not isinstance(base_value, (int, float))
            or not math.isfinite(base_value)
            or base_value <= 0
        ):
            return "Múltiplo ajustado no disponible: falta el valor base de la valoración (hueco declarado)."
        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not math.isfinite(price)
            or price <= 0
        ):
            return (
                "Múltiplo ajustado no disponible: falta el precio de mercado "
                "en la valoración (hueco declarado)."
            )
        rows = db.scalars(
            select(FinancialFact).where(
                *tenant_filters(db, FinancialFact),
                FinancialFact.company_id == company.id,
                FinancialFact.metric.in_(("free_cash_flow", "shares_diluted")),
                FinancialFact.is_reported.is_(True),
                FinancialFact.source_type.notin_(NOT_SOURCE_TYPES),
                FinancialFact.fiscal_year.isnot(None),
                or_(
                    FinancialFact.fiscal_quarter.is_(None),
                    func.upper(FinancialFact.fiscal_quarter).in_(("", "FY", "ANNUAL")),
                ),
            )
        ).all()
        by_metric: dict[str, FinancialFact] = {}
        # Duplicados por métrica: el id más alto (última reexpresión) pisa al
        # anterior, mismo criterio declarado que en la serie histórica.
        for fact in sorted(rows, key=lambda item: (item.fiscal_year, item.id)):
            by_metric[fact.metric] = fact
        fcf_fact = by_metric.get("free_cash_flow")
        shares_fact = by_metric.get("shares_diluted")
        if fcf_fact is None or shares_fact is None:
            missing = []
            if fcf_fact is None:
                missing.append("el FCF reportado")
            if shares_fact is None:
                missing.append("las acciones diluidas")
            return (
                "Múltiplo ajustado no disponible: falta "
                + " y ".join(missing)
                + " en la ingesta (hueco declarado, no estimado)."
            )
        if fcf_fact.fiscal_year != shares_fact.fiscal_year:
            return (
                f"Múltiplo ajustado no disponible: el FCF reportado es de "
                f"{fcf_fact.fiscal_year} y las acciones diluidas de "
                f"{shares_fact.fiscal_year}; mezclar ejercicios distintos "
                "distorsiona el múltiplo (hueco declarado)."
            )
        price_currency = valuation.get("value_currency")
        if not price_currency:
            return (
                "Múltiplo ajustado no disponible: la valoración no declara "
                "la moneda del precio; no se puede homologar con la del FCF "
                "(hueco declarado)."
            )
        if str(fcf_fact.unit or "").upper() != str(price_currency).upper():
            return (
                f"Múltiplo ajustado no disponible: el FCF está en "
                f"{fcf_fact.unit} y el precio en {price_currency}; mezclar "
                "divisas invalida el múltiplo (hueco declarado)."
            )
        fcf = float(fcf_fact.value)
        shares = float(shares_fact.value)
        if not (math.isfinite(fcf) and math.isfinite(shares)) or fcf <= 0 or shares <= 0:
            return (
                f"Múltiplo ajustado no disponible: el FCF reportado de "
                f"{fcf_fact.fiscal_year} no es positivo y finito o las "
                "acciones diluidas no lo son; el múltiplo carece de sentido "
                "económico (hueco declarado)."
            )
        fcf_per_share = fcf / shares

        def _multiple_es(value: float) -> str:
            return f"{value:.1f}x".replace(".", ",")

        fcf_ps_es = f"{fcf_per_share:.2f}".replace(".", ",")
        reverse = valuation.get("reverse_dcf") or {}
        required = reverse.get("required_revenue_growth")
        growth_ok = (
            reverse.get("status") == "ok"
            and not isinstance(required, bool)
            and isinstance(required, (int, float))
            and math.isfinite(required)
        )
        if growth_ok:
            motivo = (
                f"Motivo del ajuste: el precio descuenta un crecimiento de "
                f"ingresos del {percent_es(required)} anual (DCF inverso); "
                "el múltiplo ajustado expresa el valor base del modelo en "
                "múltiplos del mismo FCF reportado para comparar precio y "
                "valor en la misma unidad."
            )
        else:
            motivo = (
                "Motivo del ajuste: el múltiplo ajustado expresa el valor "
                "base del modelo en múltiplos del FCF reportado de hoy."
            )
        return (
            f"Con el FCF reportado y las acciones diluidas de "
            f"{fcf_fact.fiscal_year}, el FCF por acción es {fcf_ps_es}: el "
            f"precio actual paga {_multiple_es(price / fcf_per_share)} y el "
            f"valor base equivale a {_multiple_es(base_value / fcf_per_share)} "
            f"(múltiplo ajustado). {motivo}"
        )

    def _comparables_markdown(self, db: Session, company: Company) -> str:
        """Comparables con cifra y fuente (listón B).

        El selector de pares (misma industria, o sector con factor de
        negocio común) y el motor de métricas trazadas deciden la muestra;
        aquí solo se publican los comparables cuyo margen operativo llega
        con status ok, su periodo y los hechos origen. Con menos de 2
        comparables con dato no se publica contraste: el hueco se declara
        con los conteos reales, nunca se completa con cifras inventadas.
        La fuente se resuelve por id de hecho (los ids ya vienen vetados
        por el servicio de comparables, que aplica tenant y fundamental
        público compartido); sin fuente registrada se declara.
        """
        from app.models import Document
        from app.services.peer_comparison_service import PeerComparisonService

        comparison = PeerComparisonService().compare(db, company, limit=6, metrics=["operating_margin"])
        # Misma vara de medir que la serie del listón C: solo hechos
        # reportados y de fuentes reales (nunca seed/manual/test/dummy/
        # placeholder). Un par cuya cifra descansa solo en hechos no
        # reportados o no reales no es muestra.
        rows: list[tuple[str, dict, list[str]]] = []
        for row in comparison["companies"]:
            if row["is_target"]:
                continue
            payload = row["metrics"]["operating_margin"]
            if payload["status"] != "ok" or payload["value"] is None:
                continue
            fact_ids = sorted(payload["source_fact_ids"] or [])
            facts = (
                list(db.scalars(select(FinancialFact).where(FinancialFact.id.in_(fact_ids))).all())
                if fact_ids
                else []
            )
            facts_by_id = {fact.id: fact for fact in facts}
            valid_facts = [
                facts_by_id[fact_id]
                for fact_id in fact_ids
                if fact_id in facts_by_id
                and facts_by_id[fact_id].is_reported
                and facts_by_id[fact_id].source_type not in NOT_SOURCE_TYPES
            ]
            # La cifra es mezcla de sus hechos: todos tienen que ser
            # reportados y de fuente real; con un solo hecho seed o no
            # reportado el par no es muestra, aunque algun hecho sea SEC.
            if len(valid_facts) != len(set(fact_ids)) or not fact_ids:
                continue
            doc_ids = sorted({fact.source_id for fact in valid_facts if fact.source_id is not None})
            docs = (
                set(db.scalars(select(Document.id).where(Document.id.in_(doc_ids))).all())
                if doc_ids
                else set()
            )
            sources: list[str] = []
            for fact in valid_facts:
                if fact.source_id is None:
                    label = fact.source_type
                elif fact.source_id in docs:
                    label = f"{fact.source_type} #{fact.source_id}"
                else:
                    # El hecho apunta a un documento que no esta registrado:
                    # se dice tal cual, nunca se presenta como fuente cerrada.
                    label = f"{fact.source_type} (documento #{fact.source_id} no registrado)"
                if label not in sources:
                    sources.append(label)
            rows.append((row["ticker"], payload, sources))
        valid_count = len(rows)
        rows = rows[:3]
        if len(rows) < 2:
            return (
                f"La ingesta ofrece {len(rows)} comparables con margen "
                f"operativo trazado (el listón pide al menos 2; "
                f"seleccionados {comparison['peer_count_selected']} por "
                "misma industria o sector con factor común): hueco "
                "declarado, no se publica contraste con menos de 2 cifras."
            )
        lines = [
            f"Comparables por misma industria o sector con factor común: "
            f"{valid_count} con margen operativo trazado de "
            f"{comparison['peer_count_selected']} seleccionados; se muestran "
            f"{len(rows)}.",
            "| Comparable | Margen operativo | Periodo | Fuente |",
            "| --- | --- | --- | --- |",
        ]
        # Orden por ticker: salida determinista para una misma corrida. Un
        # margen atipico se etiqueta con su motivo, nunca se presenta como
        # lectura normal ni se oculta.
        for ticker, payload, sources in sorted(rows):
            margin = percent_es(float(payload["value"]))
            if payload.get("atypical"):
                margin = f"{margin} (atípico: {payload['atypical']})"
            fuente = ", ".join(sources)
            lines.append(f"| {ticker} | {margin} | {payload['period']} | {fuente} |")
        return "\n".join(lines)

    def _render_markdown(
        self,
        company: Company,
        valuation: dict,
        audit: dict,
        facts: dict[str, FinancialFact],
        *,
        long_term_model: dict,
        version: int,
        evidence: dict | None = None,
        hypothesis: str | None = None,
        catalysts: list | None = None,
        invalidation_criteria: list | None = None,
        scenario_probabilities: dict | None = None,
        fact_sources: dict[int, dict] | None = None,
        excluded_present: list | None = None,
        history_markdown: str | None = None,
        adjusted_multiple_line: str | None = None,
        comparables_markdown: str | None = None,
    ) -> str:
        reverse = valuation.get("reverse_dcf") or {}
        required_growth = reverse.get("required_revenue_growth")
        reverse_line = (
            f"Crecimiento de ingresos requerido: {percent_es(required_growth)}"
            if required_growth is not None
            else "DCF inverso no disponible (falta el precio de mercado o inputs de valoración)."
        )
        scenario_style = (valuation.get("trace") or {}).get("scenario_style", "n/a")
        framework = long_term_model.get("framework") or {}
        market_opportunity = long_term_model.get("market_opportunity") or {}
        evidence = evidence or {}
        sources = evidence.get("sources") or {}
        hypothesis = hypothesis or self._hypothesis(company, valuation)
        catalysts = catalysts if catalysts is not None else self._catalysts(evidence)
        invalidation_criteria = (
            invalidation_criteria
            if invalidation_criteria is not None
            else self._invalidation_criteria(company, valuation)
        )
        scenario_probabilities = (
            scenario_probabilities
            if scenario_probabilities is not None
            else self._scenario_probabilities(valuation, long_term_model)
        )
        probabilities_line = (
            "Probabilidades (motor de valoración): "
            + " · ".join(f"{name} {percent_es(prob, 0)}" for name, prob in scenario_probabilities.items())
            if scenario_probabilities
            else "Probabilidades: pendiente (el motor no las ha persistido o no cuadran con el valor esperado)."
        )
        pendings_section = self._pendings_markdown(valuation, long_term_model, sources, fact_sources)
        provenance_section = self._provenance_markdown(build_inputs_provenance(long_term_model))
        catalysts_lines = (
            "\n".join(
                f"- {item.get('label')}: {item.get('date')}"
                + (f" {_hora_es(item.get('time'))}" if item.get("time") else "")
                + (
                    f" (EPS estimado {item.get('eps_forecast')})"
                    if item.get("eps_forecast") is not None
                    else ""
                )
                for item in catalysts
            )
            or "- Sin catalizadores con fecha conocida; pendiente del calendario de resultados."
        )
        invalidation_lines = "\n".join(f"- {criterion}" for criterion in invalidation_criteria)
        history_section = history_markdown or (
            "Serie anual no disponible en esta corrida (pendiente); los "
            "últimos resultados con su fuente y periodo están en la sección 4."
        )
        adjusted_section = adjusted_multiple_line or (
            "Múltiplo ajustado no disponible en esta corrida (pendiente)."
        )
        comparables_section = comparables_markdown or (
            "Comparables no disponibles en esta corrida (pendiente)."
        )
        contratesis_section = self._contratesis_markdown(company)

        return f"""# Tesis de {company.ticker} — v{version}

## 1. Resumen ejecutivo
{company.name} se sigue como {term_es(company.company_type)} con el modelo {term_es(company.valuation_model)}.
Fuente de los inputs de valoración: {term_es((valuation.get("trace") or {}).get("input_source", "unknown"))}.
Motor: {term_es((valuation.get("trace") or {}).get("engine", "unknown"))}.{estimated_inputs_markdown(valuation)}

## 2. Hipótesis
{hypothesis}
La pregunta invertible es si la evidencia respalda los supuestos detrás del modelo elegido, no si la salida de un modelo parece atractiva de forma aislada.

## 3. Modelo de negocio
Sector: {sector_es(company.sector)}. Industria: {industry_es(company.industry)}.
Marco específico de la empresa: {term_es(framework.get("key", "unknown"))}. Pregunta primaria: {_question_sentence_es(primary_question_es(framework.get("primary_question")))}
Datos operativos del marco: {_driver_gaps_es(long_term_model)}.
Desglose de ventas por segmento o geografía: sin datos en la ingesta (hueco declarado, no estimado).

## 4. Últimos resultados
{self._facts_markdown(facts)}

## 5. Histórico financiero
{history_section}

## 6. Flujo de caja libre
El flujo de caja libre de la sección 4 solo se muestra si procede de hechos reportados del mismo ejercicio. Sin ese dato la valoración no se presenta como definitiva.

## 7. Balance
Caja, deuda total y deuda neta de la sección 4 corresponden al mismo ejercicio que la cuenta de resultados cuando están disponibles; si falta alguno, aparece como pendiente en la sección 21.

## 8. Asignación de capital
Recompras, dilución y dividendos se consultan en las pestañas «Dilución y recompras» y «Financieros» de la ficha.

## 9. Equipo directivo y calls
{self._earnings_markdown(sources)}

## 10. Noticias y catalizadores
{catalysts_lines}
{self._news_markdown(sources)}

## 11. Riesgos
{", ".join(term_es(risk) for risk in company.special_risks) or "Sin riesgos específicos registrados para esta empresa."}

## 12. Competencia y foso
{self._moat_markdown(company, valuation)}

{comparables_section}

## 13. Valoración
{self._valuation_markdown(valuation, excluded_present=excluded_present)}

### Motor fundamental de largo plazo
Versión del modelo fundamental usada en esta corrida: {_ltm_version_es((long_term_model.get("persistence") or {}).get("version"))} (versionado propio del motor, independiente del número de versión de esta tesis; que esta corrida lo muestre NO acredita persistencia duradera: en una corrida aislada con rollback el objeto existe solo en transacción, y la persistencia real la acredita el registro del motor).
Estado del análisis del modelo fundamental (no es el estado de esta tesis): {_ltm_status_es(long_term_model.get("status"))}. Veredicto de oportunidad de mercado: `{(market_opportunity.get("verdict") or {}).get("label", "unknown")}`.

## 14. DCF inverso
{reverse_line}
{adjusted_section}
El crecimiento no se descompone en volumen y precio: sin datos en la ingesta (hueco declarado, no estimado).

## 15. Bear / Base / Bull
Estilo de escenarios: `{scenario_style}`. {probabilities_line}

{contratesis_section}

## 16. Red team
Pregunta primaria del red team: ¿qué supuesto se rompería primero si el próximo filing contradice el modelo actual?

## 17. Qué invalidaría la tesis
{invalidation_lines}
Invalidadores estructurales: afirmaciones sin respaldo, trazas de cálculo ausentes, filings primarios adversos, snapshots incoherentes o deriva material de supuestos.

## 18. Qué vigilar
{", ".join(company.special_sources) or "Sin fuentes específicas registradas para esta empresa; ver la sección 20."}

## 19. Auditoría de fuentes
Trazabilidad de los claims y cálculos de ESTA corrida (cada afirmación material con su fuente registrada; no verifica la veracidad de las fuentes): {"superada" if audit["passed"] else "no superada"}.
Elegibilidad técnica para publicación (trazabilidad superada y valoración publicable; NO es la aprobación humana ni la publicación): {"sí" if audit["passed"] and valuation.get("publishable") else "no"}.
Cobertura de fuentes: {audit["source_coverage_score"]} %
Afirmaciones sin respaldo: {len(audit["unsupported_claims"] or [])}

## 20. Fuentes
{self._sources_markdown(sources)}

## 21. Datos pendientes
{pendings_section}

## 22. Procedencia de los inputs
{provenance_section}
Fingerprint: el hash del conjunto de evidencia gobierna el versionado.
{SALVEDAD_MEMO_ES}
"""

    @staticmethod
    def _md_cell(value) -> str:
        text = "" if value is None else str(value)
        return text.replace("|", "\\|").replace("\n", " ").strip()

    def _consensus_markdown(self, data: dict | None) -> str:
        """Sección determinista del control vs consenso (dato a dato)."""
        if not data or data.get("status") in {"disabled"}:
            return ""
        lines = ["", "## 25. Contraste con el consenso de analistas", ""]
        status = str(data.get("status") or "sin_datos")
        if status in {"sin_consenso", "no_comparable"} or status.startswith("error:"):
            reason = data.get("reason") or "sin datos suficientes"
            lines.append(f"Estado: `{status}`. {reason}.")
            return "\n".join(lines) + "\n"
        consensus = data.get("consensus") or {}
        our = data.get("our_value")
        mean = consensus.get("mean") or data.get("consensus")
        gap = data.get("gap_pct")
        threshold = data.get("threshold") or 0.35
        lines.append(
            f"Umbral de revisión: {percent_es(threshold, 0)}. "
            f"Valor de GerarAI: {number_es(our) if our is not None else 'N/D'}. "
            f"Consenso (media): {number_es(mean) if mean is not None else 'N/D'}. "
            f"Desviación: {percent_es(gap) if gap is not None else 'N/D'}."
        )
        if consensus.get("low") is not None or consensus.get("high") is not None:
            lines.append(
                "Rango de objetivos: "
                f"{number_es(consensus.get('low')) if consensus.get('low') is not None else 'N/D'} – "
                f"{number_es(consensus.get('high')) if consensus.get('high') is not None else 'N/D'} "
                f"({consensus.get('currency') or 'divisa no declarada'})."
            )
        lines.append(
            f"Fuente del consenso: {consensus.get('source') or 'no declarada'}"
            + (f" — {consensus.get('source_url')}" if consensus.get("source_url") else "")
            + f". Estado del control: `{status}`."
        )
        if data.get("reason"):
            lines.append(f"Lectura: {data['reason']}.")
        steps = data.get("steps") or []
        if steps:
            lines.extend(
                [
                    "",
                    "| Dato | GerarAI | Consenso | Efecto $/acción | Etiqueta | Fuente |",
                    "|---|---:|---:|---:|---|---|",
                ]
            )
            for step in steps:
                effect = step.get("effect_per_share")
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            self._md_cell(step.get("name") or step.get("input")),
                            self._md_cell(number_es(step.get("ours")) if step.get("ours") is not None else "N/D"),
                            self._md_cell(number_es(step.get("theirs")) if step.get("theirs") is not None else "N/D"),
                            self._md_cell(number_es(effect) if effect is not None else "N/D"),
                            self._md_cell(step.get("label") or "abierta"),
                            self._md_cell(step.get("source") or "sin fuente"),
                        ]
                    )
                    + " |"
                )
        rows = data.get("data_rows") or []
        analyst_rows = [
            row
            for row in rows
            if isinstance(row, dict) and row.get("method") == "analyst"
        ]
        if analyst_rows:
            lines.extend(
                [
                    "",
                    "Supuestos de analista usados en el modelo (estimados, con fuente):",
                ]
            )
            for row in analyst_rows:
                lines.append(
                    f"- {self._md_cell(row.get('name') or row.get('input'))}: "
                    f"{row.get('value')} {row.get('unit') or ''} "
                    f"({row.get('analyst_firm') or 'firma no declarada'}, "
                    f"{row.get('as_of') or 'fecha no declarada'}) — "
                    f"{row.get('source_url') or 'sin URL'}"
                    + (
                        f". Cita: «{self._md_cell(row.get('source_quote'))}»"
                        if row.get("source_quote")
                        else ""
                    )
                )
        warning = data.get("warning")
        if isinstance(warning, dict):
            lines.insert(
                3,
                "**Aviso (no bloquea la publicación):** el valor de GerarAI "
                f"({number_es(warning.get('our_value')) if warning.get('our_value') is not None else 'N/D'}) "
                "está fuera del rango de objetivos de los analistas "
                f"({number_es(warning.get('target_low')) if warning.get('target_low') is not None else 'N/D'} – "
                f"{number_es(warning.get('target_high')) if warning.get('target_high') is not None else 'N/D'}) "
                f"y el consenso (media {number_es(warning.get('consensus')) if warning.get('consensus') is not None else 'N/D'}) "
                f"difiere {percent_es(warning.get('gap_pct')) if warning.get('gap_pct') is not None else 'N/D'}; "
                f"la conciliación deja sin explicar el {percent_es(warning.get('residual_share'), 0)} de la diferencia.",
            )
            lines.insert(4, "")
        if data.get("status") == "revisar":
            lines.append(
                "Aviso: revisar la diferencia dato a dato; "
                "este contraste no bloquea la publicación ni cambia el valor."
            )
        return "\n".join(lines) + "\n"

    def _value_drivers_markdown(self, data: dict | None) -> str:
        """Inventario de impulsores de valor con su fuente y tratamiento."""
        if not data or data.get("status") == "no_tenant":
            return ""
        lines = ["", "## 26. Inventario de impulsores de valor", ""]
        if not data.get("publishable", True):
            lines.append(
                f"**Aviso (sin veto de publicación):** {data.get('reason') or 'impulsor material sin tratamiento'}."
            )
            for block in data.get("blocking") or []:
                lines.append(
                    f"- {block.get('name') or block.get('driver_key')}: {block.get('why')}."
                )
            lines.append("")
        drivers = data.get("drivers") or []
        if not drivers:
            lines.append(
                "Sin impulsores registrados para esta empresa en esta corrida. "
                "El Recopilador solo guarda lo que tiene fuente y cita."
            )
            return "\n".join(lines) + "\n"
        for driver in drivers:
            head = (
                f"- **{driver.get('name') or driver.get('driver_key')}** "
                f"({driver.get('category')}, {driver.get('status')}, "
                f"tratamiento: {driver.get('treatment')})"
            )
            lines.append(head)
            if driver.get("source_url"):
                lines.append(f"  - Fuente: {driver['source_url']}")
            if driver.get("source_quote"):
                lines.append(f"  - Cita: «{self._md_cell(driver['source_quote'])}»")
            if driver.get("as_of"):
                lines.append(f"  - Fecha: {driver['as_of']}")
            if driver.get("value_per_share_marginal") is not None:
                lines.append(
                    f"  - Valor marginal por acción: {number_es(driver['value_per_share_marginal'])}"
                )
            if driver.get("model_link"):
                lines.append(f"  - Recogido en el modelo: {driver['model_link']}")
            if driver.get("reason_if_not_valued"):
                lines.append(f"  - No valorado: {driver['reason_if_not_valued']}")
        return "\n".join(lines) + "\n"

    def _expert_inputs_markdown(self, data: dict | None) -> str:
        """Trazabilidad del pipeline de expertos (Recopilador + mezcla)."""
        if not data or data.get("status") in {None, "", "disabled"}:
            return ""
        lines = ["", "## 27. Pipeline de expertos", ""]
        lines.append(f"Estado: `{data.get('status')}`.")
        for label, key in (("Recopilador", "recopilador"), ("Mezcla de analistas", "analista")):
            stage = data.get(key) or {}
            if not stage:
                continue
            detail = stage.get("status") or "sin estado"
            lines.append(f"- {label}: `{detail}`.")
            stored = stage.get("stored")
            if stored:
                lines.append(f"  - Entradas guardadas: {stored}.")
            firms = stage.get("firms") or []
            if firms:
                lines.append(f"  - Firmas que cumplen el ranking: {', '.join(str(f) for f in firms)}.")
        errors = data.get("errors") or []
        if errors:
            lines.append("- Incidencias: " + ", ".join(str(e) for e in errors) + ".")
        return "\n".join(lines) + "\n"

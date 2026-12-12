"""Cerebro: marco de calidad/foso (MOAT V2) leído en el chat y por expertos.

El score ``quality_moat_score_v2`` y sus 8 checks trazables vivían solo en
la ficha (``MoatPanel``): el chat no los leía y los expertos tampoco. Aquí
se expone la lectura PERSISTIDA (``calculated_metrics``, por tenant), sin
recalcular ni escribir en el camino de lectura: score, checks evaluables y
no evaluables con valor/umbral, y ``source_fact_ids`` como cita.

Abstención declarada: sin métrica guardada, sin checks evaluables o con
perfil no comparable no se da ningún score; se dice por qué. El marco es un
diagnóstico de calidad financiera, no demuestra un foso competitivo.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.models.entities import CalculatedMetric, Company
from app.schemas import ChatResponse

METRIC = "quality_moat_score_v2"

_ASKS_MOAT_RE = re.compile(
    r"(?i)\bmoat\b|\bfoso\b|ventaja\s+competitiva|competitive\s+advantage"
    r"|marco\s+de\s+calidad|quality\s+(?:moat\s+)?score"
)
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa)\s+(?:un\s+|el\s+|una\s+)?(?:moat|foso)\b"
    r"|\bwhat(?:'s|\s+is)\s+a\s+moat\b"
)

_CHECK_LABELS_ES = {
    "fcf_margin_5y_gt_5pct": "Margen FCF 5 años",
    "net_margin_5y_gt_15pct": "Margen neto 5 años",
    "roe_5y_gt_15pct": "ROE 5 años",
    "roa_5y_gt_7pct": "ROA 5 años",
    "roic_gt_wacc": "ROIC > WACC",
    "cfroi_approx_gt_wacc": "CFROI (aprox.) > WACC",
    "owner_earnings_5y_positive": "Owner earnings 5 años > 0",
    "capex_to_da_5y_le_150pct": "Capex / D&A 5 años ≤ 1,5",
}
_PERCENT_CHECKS = {
    "fcf_margin_5y_gt_5pct",
    "net_margin_5y_gt_15pct",
    "roe_5y_gt_15pct",
    "roa_5y_gt_7pct",
    "roic_gt_wacc",
    "cfroi_approx_gt_wacc",
}


def _fact_ids(value: Any) -> list[int]:
    if not isinstance(value, list):
        return []
    return [fact_id for fact_id in value if isinstance(fact_id, int) and fact_id > 0]


def moat_context(db: Session, tenant: int, company: Company) -> dict[str, Any]:
    """Contexto estructurado del marco MOAT V2 guardado (solo lectura)."""
    row = db.scalars(
        select(CalculatedMetric)
        .where(
            CalculatedMetric.tenant_id == tenant,
            CalculatedMetric.company_id == company.id,
            CalculatedMetric.metric == METRIC,
        )
        .order_by(CalculatedMetric.updated_at.desc(), CalculatedMetric.id.desc())
    ).first()
    if row is None:
        return {
            "status": "sin_datos",
            "ticker": company.ticker,
            "score": None,
            "checks": [],
            "checks_total": 0,
            "checks_evaluable": 0,
            "checks_passed": 0,
            "source_fact_ids": [],
            "note": "Sin marco de calidad MOAT V2 guardado para esta empresa: "
            "no se da ningún score.",
        }
    trace = row.calculation_trace if isinstance(row.calculation_trace, dict) else {}
    checks_value = trace.get("checks")
    raw_checks: list[Any] = checks_value if isinstance(checks_value, list) else []
    checks: list[dict[str, Any]] = []
    for raw in raw_checks:
        if not isinstance(raw, dict) or not raw.get("check"):
            continue
        checks.append(
            {
                "check": raw["check"],
                "metric": raw.get("metric"),
                "value": raw.get("value"),
                "threshold": raw.get("threshold"),
                "passed": raw.get("passed") if isinstance(raw.get("passed"), bool) else None,
                "reason": raw.get("reason"),
                "source_fact_ids": _fact_ids(raw.get("source_fact_ids")),
            }
        )
    evaluable = [c for c in checks if c["passed"] is not None]
    comparable = trace.get("score_comparable") is not False
    score = float(row.value) if row.value is not None else None
    if not comparable or score is None or not evaluable:
        status = "not_evaluable"
    elif len(evaluable) < len(checks):
        status = "partial"
    else:
        status = "ok"
    return {
        "status": status,
        "ticker": company.ticker,
        "score": score if status in ("ok", "partial") else None,
        "checks": checks,
        "checks_total": len(checks),
        "checks_evaluable": len(evaluable),
        "checks_passed": sum(1 for c in evaluable if c["passed"]),
        "period": row.period,
        "definition_version": row.definition_version,
        "metric_status": row.status,
        "profile": trace.get("profile"),
        "interpretation": trace.get("interpretation"),
        "source_fact_ids": _fact_ids(row.source_fact_ids),
        "calculated_metric_id": row.id,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "note": (
            "Diagnóstico de calidad financiera (8 umbrales); no demuestra un "
            "foso competitivo ni es una recomendación."
        ),
    }


def asks_moat(question: str) -> bool:
    text = (question or "").strip()
    return bool(text and _ASKS_MOAT_RE.search(text) and not _CONCEPT_RE.search(text))


def _fmt_value(check: dict[str, Any]) -> str:
    value, threshold = check.get("value"), check.get("threshold")
    if value is None:
        return "sin datos"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if check["check"] in _PERCENT_CHECKS:
        text = f"{number * 100:.1f}".replace(".", ",") + " %"
        if threshold is not None:
            try:
                text += f" (umbral {float(threshold) * 100:.1f} %)".replace(".", ",")
            except (TypeError, ValueError):
                pass
        return text
    return f"{number:,.2f}".replace(",", "\0").replace(".", ",").replace("\0", ".")


def answer_moat_question(
    db: Session, question: str, tenant: int, company: Company | None
) -> ChatResponse | None:
    """Respuesta determinista del marco MOAT V2, o None si no es su pregunta.

    Sin empresa resuelta no se roba la pregunta (doctrina general y
    «qué empresas tienen moat» siguen su ruta). Con empresa y sin dato
    evaluable, abstención declarada en vez de silencio.
    """
    text = (question or "").strip()
    if not text or not _ASKS_MOAT_RE.search(text) or _CONCEPT_RE.search(text):
        return None
    if company is None:
        return None
    ctx = moat_context(db, tenant, company)
    english = _english()
    sources = [
        {
            "type": "calculated_metric",
            "id": ctx.get("calculated_metric_id"),
            "title": f"{company.ticker}: marco de calidad MOAT V2",
            "url": f"/research/{company.ticker}?view=thesis",
        }
    ] if ctx.get("calculated_metric_id") else []
    if ctx["status"] in ("sin_datos", "not_evaluable"):
        if english:
            line = (
                f"{company.ticker}: the MOAT V2 quality framework is not evaluable "
                "with the saved data, so no score is given."
            )
        else:
            line = (
                f"{company.ticker}: el marco de calidad MOAT V2 no es evaluable "
                "con los datos guardados, así que no doy ningún score."
            )
        if ctx.get("interpretation"):
            line += f" {ctx['interpretation']}"
        return ChatResponse(
            answer=line,
            sources=sources,
            model="deterministic",
            prompt_version="brain-moat-v1",
            confidence=0,
            llm_trace={"path": "moat_not_evaluable", "provider_calls": 0, "generated": False},
        )
    score = ctx["score"]
    score_text = f"{score:g}" if isinstance(score, float) else str(score)
    lines = [
        f"{company.ticker}: marco de calidad MOAT V2 {score_text} "
        f"({ctx['checks_passed']} de {ctx['checks_evaluable']} checks evaluables superados; "
        f"{ctx['checks_total'] - ctx['checks_evaluable']} no evaluables, periodo {ctx.get('period')})."
    ]
    for check in ctx["checks"]:
        label = _CHECK_LABELS_ES.get(check["check"], check["check"])
        if check["passed"] is None:
            lines.append(f"- {label}: no evaluable ({_fmt_value(check)}).")
        else:
            verdict = "superado" if check["passed"] else "no superado"
            cite = ""
            if check["source_fact_ids"]:
                cite = " [financial_fact:" + ",".join(str(i) for i in check["source_fact_ids"][:6]) + "]"
            lines.append(f"- {label}: {_fmt_value(check)}, {verdict}.{cite}")
    if ctx["source_fact_ids"]:
        lines.append(
            "Hechos fuente del score: [financial_fact:"
            + ",".join(str(i) for i in ctx["source_fact_ids"][:12])
            + "]."
        )
    lines.append(ctx["note"])
    return ChatResponse(
        answer="\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-moat-v1",
        confidence=0,
        llm_trace={"path": "moat_quality", "provider_calls": 0, "generated": False},
    )

"""Chat con el equipo de expertos para preguntas complejas (detrás de EXPERT_TEAM_ENABLED).

Solo entra una pregunta sobre UNA empresa que el coordinador reparte entre
≥2 expertos («riesgo y valoración de X»). Todo lo demás, y cualquier fallo
del equipo, sigue por la síntesis de siempre: con el flag apagado el chat no
cambia. Cada afirmación que se muestra ya pasó el validador de citas; las
fuentes son datos que una herramienta devolvió en ESTA corrida.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.i18n import current_language
from app.schemas.api import ChatResponse, SynthesisSection
from app.services.expert_team.coordinator import ExpertTeam
from app.services.expert_team.models import RunContext, TeamResult, ToolSpec
from app.services.expert_team.roster import default_experts
from app.services.expert_team.service import run_team

logger = logging.getLogger(__name__)

MIN_EXPERTS = 2
# Los análisis dirigidos tienen sentido con un solo especialista. Las
# consultas factuales de siempre no deben ganar una llamada LLM por esto.
_SINGLE_SPECIALISTS = frozenset({"portfolio", "library_rag", "red_team"})
#: Tope propio del equipo en el chat; nunca más que lo que le queda a la petición.
CHAT_TEAM_TIMEOUT_S = 45.0
#: Margen para el juez y para pintar la respuesta dentro del tope del chat.
_TEAM_MARGIN_S = 8.0
PROMPT_VERSION = "expert-team-chat-v1"

_LABELS = {
    "es": {
        "fundamental": "Fundamental", "valuation": "Valoración", "risk": "Riesgo",
        "news": "Noticias", "tax": "Fiscal", "portfolio": "Cartera",
        "library_rag": "Biblioteca", "red_team": "Red team",
        "no_data": "sin datos suficientes", "timeout": "no respondió a tiempo", "error": "no disponible",
        "conflicts": "Choques entre expertos", "verdict": "Veredicto del juez",
        "judge_timeout": "El juez no llegó a tiempo: sin veredicto, quedan las posturas de cada experto",
        "judge_no_rationale": "No se pudo contrastar la justificación con las afirmaciones citadas.",
        "stance": "{pos} lo ven a favor y {neg} en contra",
        "metric": "{metric}: cifras distintas según el experto",
        # El juez guarda «positive»/«negative» (como la postura de los expertos);
        # «bullish»/«bearish» se mantienen por si llegan en crudo.
        "labels": {"positive": "a favor", "negative": "en contra", "bullish": "a favor", "bearish": "en contra",
                   "neutral": "neutral"},
    },
    "en": {
        "fundamental": "Fundamentals", "valuation": "Valuation", "risk": "Risk",
        "news": "News", "tax": "Tax", "portfolio": "Portfolio",
        "library_rag": "Library", "red_team": "Red team",
        "no_data": "not enough data", "timeout": "did not answer in time", "error": "unavailable",
        "conflicts": "Disagreements between experts", "verdict": "Judge's verdict",
        "judge_timeout": "The judge did not answer in time: no verdict, each expert's view stands above",
        "judge_no_rationale": "The rationale could not be verified against the cited claims.",
        "stance": "{pos} lean positive and {neg} negative",
        "metric": "{metric}: different figures depending on the expert",
        "labels": {"positive": "positive", "negative": "negative", "bullish": "positive", "bearish": "negative",
                   "neutral": "neutral"},
    },
}


def _enabled() -> bool:
    from app.core.config import get_settings

    return bool(get_settings().expert_team_enabled)


def plan_for(question: str, ticker: str | None) -> list[str]:
    """Plan determinista del coordinador para el chat (sin herramientas ni LLM)."""
    ctx = RunContext(tenant_id=None, user_id=None, ticker=ticker, question=question, mode="chat")
    experts = default_experts()
    # plan() no ejecuta herramientas: basta con declararlas para el roster.
    tools = {name: ToolSpec(name, _no_tool) for spec in experts for name in spec.tools}
    return ExpertTeam(experts, tools, _never).plan(ctx)


async def _never(*_args: Any) -> str:  # pragma: no cover - plan() no razona
    raise AssertionError("plan() no llama al LLM")


def _no_tool(_ctx: RunContext) -> list[Any]:  # pragma: no cover - plan() no lee datos
    raise AssertionError("plan() no ejecuta herramientas")


def team_routing_status(question: str, ticker: str | None) -> str | None:
    """None = no corresponde al equipo; los demás estados son aptos para la traza."""
    if not ticker:
        return None
    plan = plan_for(question, ticker)
    if len(plan) < MIN_EXPERTS and not (len(plan) == 1 and plan[0] in _SINGLE_SPECIALISTS):
        return None
    return "eligible" if _enabled() else "disabled"


def wants_team(question: str, ticker: str | None) -> bool:
    return team_routing_status(question, ticker) == "eligible"


_TABLES = {
    "es": {
        "financial_facts": "Estados financieros", "valuation_engine": "Motor de valoración",
        "thesis_versions": "Tesis guardada", "risk_events": "Aviso de riesgo", "positions": "Tu cartera",
        "news_events": "Noticia", "knowledge_chunks": "Biblioteca", "code:tax_irpf_filing.savings_bands": "Tramos del IRPF del ahorro",
        "code:tax_irpf_filing.calculate_savings_tax": "IRPF estimado si vendes hoy",
    },
    "en": {
        "financial_facts": "Financial statements", "valuation_engine": "Valuation engine",
        "thesis_versions": "Saved thesis", "risk_events": "Risk alert", "positions": "Your portfolio",
        "news_events": "News", "knowledge_chunks": "Library", "code:tax_irpf_filing.savings_bands": "IRPF (Spanish income tax) savings bands",
        "code:tax_irpf_filing.calculate_savings_tax": "Estimated IRPF if you sell today",
    },
}


def _source_label(src: dict[str, Any], lang: str = "es") -> str:
    """Etiqueta legible: qué dato, de dónde y de qué fecha (sin ids internos)."""
    tables = _TABLES.get(lang, _TABLES["es"])
    table = str(src.get("table") or src.get("tool") or "")
    parts = [tables.get(table, table)]
    for key in ("source", "period", "date", "law"):
        value = str(src.get(key) or "").strip()
        if value and value != "-" and value not in parts:
            parts.append(value)
    return " · ".join(p for p in parts if p)


def expert_confidence(cited: int, dropped: int) -> str | None:
    """Confianza de un experto SOLO a partir de sus cuentas (no la dice el modelo):
    alta = ≥3 afirmaciones con fuente y ≥80 % de lo que dijo; media = alguna con
    fuente y ≥50 %; baja = el resto con alguna; None = ninguna con fuente."""
    if cited <= 0:
        return None
    share = cited / (cited + max(0, dropped))
    if cited >= 3 and share >= 0.8:
        return "high"
    return "medium" if share >= 0.5 else "low"


def _expert_summary(report: Any) -> dict[str, Any]:
    cited = sum(1 for c in report.claims if not c.reason)
    dropped = len(report.dropped) + sum(1 for c in report.claims if c.reason)
    return {
        "expert": report.expert,
        "status": report.status,
        "stance": report.stance if cited else "neutral",
        "cited": cited,
        "dropped": dropped,
        "confidence": expert_confidence(cited, dropped),
    }


def render(result: TeamResult, lang: str) -> ChatResponse | None:
    """Secciones por experto + fuentes numeradas. None si no queda ninguna afirmación válida."""
    t = _LABELS.get(lang, _LABELS["es"])
    numbers = {src["id"]: n for n, src in enumerate(result.sources, start=1)}
    sections: list[SynthesisSection] = []
    lines: list[str] = []
    for report in result.reports:
        name = t.get(report.expert, report.expert)
        valid = [c for c in report.claims if not c.reason]
        if not valid:
            reason = t.get(report.status if report.status != "ok" else "no_data", t["no_data"])
            sections.append(SynthesisSection(key="insufficient_data", body=f"{name}: {reason}"))
            lines.append(f"**{name}**: {reason}.")
            continue
        bullets = []
        cites: list[str] = []
        for claim in valid:
            refs = [f"[{numbers[c]}]" for c in claim.citations if c in numbers]
            bullets.append(f"- {claim.text} {' '.join(refs)}".rstrip())
            cites.extend(c for c in claim.citations if c in numbers and c not in cites)
        summary = f": {report.summary}" if report.summary else ""
        sections.append(SynthesisSection(key="facts", body="\n".join([name + summary, *bullets]), citations=cites))
        lines.append("\n".join([f"**{name}**{summary}", *bullets]))
    if not any(s.key == "facts" for s in sections):
        return None
    if result.conflicts:
        notes = []
        for conflict in result.conflicts:
            if conflict.get("type") == "stance":
                pos = ", ".join(t.get(e, e) for e in conflict.get("positive", []))
                neg = ", ".join(t.get(e, e) for e in conflict.get("negative", []))
                notes.append(t["stance"].format(pos=pos, neg=neg))
            else:
                notes.append(t["metric"].format(metric=conflict.get("metric", "")))
        body = f"{t['conflicts']}: " + "; ".join(notes)
        sections.append(SynthesisSection(key="contradictions", body=body))
        lines.append(body)
    if result.verdict and result.verdict.get("source") == "judge":
        label = t["labels"].get(result.verdict.get("label", ""), result.verdict.get("label", ""))
        rationale = (result.verdict.get("rationale") or "").strip() or t["judge_no_rationale"]
        body = f"{t['verdict']}: {label}. {rationale}"
        sections.append(SynthesisSection(key="conclusion", body=body))
        lines.append(body)
    elif result.verdict and result.verdict.get("source") == "timeout":
        sections.append(SynthesisSection(key="conclusion", body=t["judge_timeout"]))
        lines.append(f"{t['judge_timeout']}.")
    # Las fuentes viajan en «sources» (el chat las pinta en su lista «Fuentes»
    # con el mismo número [n] que lleva cada afirmación).
    answer = "\n\n".join(lines)
    # «title» es lo que el chat del frontend muestra en «Fuentes».
    sources = [
        {**src, "type": "expert_evidence", "n": numbers[src["id"]], "title": f"[{numbers[src['id']]}] {_source_label(src, lang)}"}
        for src in result.sources
    ]
    return ChatResponse(
        answer=answer,
        sections=sections,
        sources=sources,
        prompt_version=PROMPT_VERSION,
        model="expert_team",
        # El porcentaje global no está calibrado. 0 significa no calculado
        # (el frontend omite el porcentaje); las carencias y fuentes sí se muestran.
        confidence=0,
        llm_trace={"expert_team": {
            "plan": list(result.plan),
            "status": {r.expert: r.status for r in result.reports},
            "answered": [r.expert for r in result.reports if any(not c.reason for c in r.claims)],
            "timed_out": [r.expert for r in result.reports if r.status == "timeout"],
            "dropped": sum(len(r.dropped) for r in result.reports),
            "conflicts": len(result.conflicts),
            "judge": (result.verdict or {}).get("source"),
            # Resumen compacto por experto (postura, afirmaciones con fuente, confianza) para el Cerebro.
            "experts": [_expert_summary(r) for r in result.reports],
        }},
    )


def team_budget_s(timeout: float) -> float:
    """Tiempo para los expertos, por debajo del tope del chat: un experto lento
    sale como «no respondió a tiempo» y se contesta con lo que sí llegó, en vez
    de perder la respuesta entera al vencer el tope."""
    return timeout - _TEAM_MARGIN_S if timeout > 2 * _TEAM_MARGIN_S else timeout * 0.5


def judge_budget_s(timeout: float) -> float:
    """Tope del juez: cabe en el margen que dejan los expertos y deja un poco
    para pintar la respuesta; si no llega, se contesta sin veredicto."""
    return (timeout - team_budget_s(timeout)) * 0.75


async def answer_with_team(
    db: Session, question: str, ticker: str, provider: Any, *, deadline_s: float | None = None,
    routing: dict[str, str] | None = None,
) -> ChatResponse | None:
    """Respuesta del equipo o None (el chat sigue por la síntesis de siempre)."""
    timeout = CHAT_TEAM_TIMEOUT_S if deadline_s is None else max(0.0, min(CHAT_TEAM_TIMEOUT_S, deadline_s))
    if timeout <= 0:
        if routing is not None:
            routing["status"] = "no_budget"
        return None
    try:
        result = await asyncio.wait_for(
            run_team(
                db, ticker=ticker, mode="chat", question=question, provider=provider,
                total_timeout_s=team_budget_s(timeout), judge_timeout_s=judge_budget_s(timeout),
            ),
            timeout=timeout,
        )
        response = render(result, current_language())
        if response is None and routing is not None:
            statuses = {report.status for report in result.reports}
            routing["status"] = (
                "timeout" if "timeout" in statuses
                else "error" if "error" in statuses
                else "no_cited_evidence"
            )
        return response
    except TimeoutError:
        if routing is not None:
            routing["status"] = "timeout"
        return None
    except Exception as exc:  # noqa: BLE001 — el equipo nunca rompe el chat
        if routing is not None:
            routing["status"] = "error"
        logger.warning("expert_team.chat_fallback", extra={"error": type(exc).__name__})
        return None

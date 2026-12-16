"""Un experto: recoge evidencia con su lista blanca y razona con 1 llamada LLM."""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.llm.json import parse_json_response
from app.services.expert_team.ledger import EvidenceLedger
from app.services.expert_team.models import Claim, ExpertReport, RunContext, ToolOutput, ToolSpec

#: ``(system, user, max_tokens, task) -> texto``. Inyectable: los tests usan uno falso.
Reasoner = Callable[[str, str, int, str], Awaitable[str]]
#: Devuelve "" si la afirmación es válida o el motivo del descarte.
Validator = Callable[[Claim, EvidenceLedger, "ExpertSpec"], str]

MAX_FORMAT_ATTEMPTS = 2
MAX_EVIDENCE_CHARS = 4000
_STANCES = {"positive", "negative", "neutral"}

OUTPUT_CONTRACT = {
    "es": (
        "Responde SOLO con JSON: {\"summary\": str, \"stance\": \"positive|negative|neutral\", "
        "\"claims\": [{\"text\": str, \"numbers\": [numero], \"metric\": str|null, "
        "\"citations\": [\"ev-N\"]}]}. Cada afirmación cita los ids de la evidencia de "
        "la que sale y cada número debe estar en esa evidencia. Sin evidencia, no hay afirmación. "
        "En datos contables, usa una métrica y un periodo explícito por afirmación y cita la fila correspondiente. "
        "No confundas el nivel de una cifra con su variación ni cambies su divisa, escala o signo. "
        "Escribe las cifras para una persona: importes grandes en millones o miles de millones con su "
        "moneda (51.200 millones de USD, nunca 51200000000 ni 51,200,000,000), punto para los miles, coma "
        "decimal y cada precio con su moneda (69,00 USD). No escribas nombres de campos internos "
        "(publishable, net_debt, materiality_score…): di con palabras qué falta («falta la deuda neta»)."
    ),
    "en": (
        "Answer ONLY with JSON: {\"summary\": str, \"stance\": \"positive|negative|neutral\", "
        "\"claims\": [{\"text\": str, \"numbers\": [number], \"metric\": str|null, "
        "\"citations\": [\"ev-N\"]}]}. Every claim cites the evidence ids it comes from and "
        "every number must appear in that evidence. No evidence, no claim. "
        "For reported financial data, use one metric and one explicit period per claim and cite its row. "
        "Do not replace a change with a level or change a value’s currency, scale or sign. "
        "Write figures for a person: large amounts in millions or billions with their currency "
        "($51.2 billion or $51,200 million, never 51200000000), and every price with its currency "
        "($69.00). Do not write internal field names (publishable, net_debt, materiality_score…): "
        "say in plain words what is missing (\"net debt is missing\")."
    ),
}


@dataclass(frozen=True)
class ExpertSpec:
    name: str
    prompt_name: str
    tools: tuple[str, ...]
    timeout_s: float = 45.0
    #: Tope de salida con sitio para el razonamiento: con 900 (2.600 en el chat)
    #: deepseek-v4.1-flash se cortaba o devolvía vacío (prueba real 2026-11-03).
    #: Solo se paga lo que se genera; una respuesta cortada se paga y se tira.
    max_tokens: int = 4000
    modes: frozenset[str] = field(default_factory=lambda: frozenset({"thesis", "chat"}))
    #: Palabras (sin tildes, minúsculas) que activan al experto en el chat.
    keywords: tuple[str, ...] = ()
    #: Condición extra del plan (p. ej. fiscal solo con posición).
    applies: Callable[[RunContext], bool] | None = None
    #: Entra también en preguntas amplias del chat («¿merece la pena X?»).
    broad: bool = False
    #: Segundos típicos de su llamada al modelo (mediana medida). Solo ordena el
    #: arranque: con más expertos que huecos, los más lentos empiezan primero.
    typical_s: float = 0.0


def basic_citation_check(claim: Claim, ledger: EvidenceLedger, spec: ExpertSpec) -> str:
    """Una cita vale si apunta a evidencia de ESTA corrida recogida por ESTE experto."""
    if not claim.citations:
        return "uncited"
    for cid in claim.citations:
        evidence = ledger.get(cid)
        if evidence is None:
            return "unknown_citation"
        if evidence.expert != spec.name or evidence.tool not in spec.tools:
            return "foreign_citation"
    return ""


async def gather_evidence(
    spec: ExpertSpec, ctx: RunContext, tools: Mapping[str, ToolSpec], ledger: EvidenceLedger
) -> tuple[list[dict[str, Any]], list[str]]:
    evidence: list[dict[str, Any]] = []
    errors: list[str] = []
    for name in spec.tools:
        try:
            out = tools[name].fn(ctx)
            if inspect.isawaitable(out):
                out = await out
        except Exception as exc:  # una herramienta rota no tumba al experto
            errors.append(f"{name}:{type(exc).__name__}")
            continue
        for one in out if isinstance(out, list) else [out]:
            if not isinstance(one, ToolOutput):
                continue
            item = ledger.add(expert=spec.name, tool=name, source=one.source, data=one.data)
            data: Any = item.data
            raw = json.dumps(data, ensure_ascii=False, default=str)
            if len(raw) > MAX_EVIDENCE_CHARS:
                data = raw[:MAX_EVIDENCE_CHARS] + "…"
            evidence.append({"id": item.id, "tool": name, "source": dict(item.source), "data": data})
    return evidence, errors


def _parse_claims(raw: Any) -> list[Claim]:
    claims: list[Claim] = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or not str(entry.get("text") or "").strip():
            continue
        numbers = tuple(
            float(n) for n in entry.get("numbers") or () if isinstance(n, int | float) and not isinstance(n, bool)
        )
        citations = tuple(str(c) for c in entry.get("citations") or () if isinstance(c, str))
        metric = entry.get("metric")
        claims.append(
            Claim(
                text=str(entry["text"]).strip(),
                numbers=numbers,
                citations=citations,
                metric=str(metric) if isinstance(metric, str) and metric else None,
            )
        )
    return claims


def _checked_summary(
    summary: str, evidence: list[dict[str, Any]], ledger: EvidenceLedger, spec: ExpertSpec, validator: Validator
) -> str:
    """El resumen se pinta junto a las afirmaciones: sus cifras deben salir de la
    evidencia de ESTE experto, igual que las de una afirmación. Si alguna no
    sale, el resumen se quita (las afirmaciones validadas siguen)."""
    if not summary or not evidence:
        return summary
    probe = Claim(text=summary, citations=tuple(ev["id"] for ev in evidence))
    reason = validator(probe, ledger, spec)
    return "" if reason else summary


async def run_expert(
    spec: ExpertSpec,
    ctx: RunContext,
    *,
    tools: Mapping[str, ToolSpec],
    ledger: EvidenceLedger,
    reasoner: Reasoner,
    validator: Validator,
    gathered: tuple[list[dict[str, Any]], list[str]] | None = None,
) -> ExpertReport:
    from app.services.prompt_registry import get_prompt

    if gathered is None:
        evidence, tool_errors = await gather_evidence(spec, ctx, tools, ledger)
    else:
        evidence, tool_errors = gathered
    prompt = get_prompt(spec.prompt_name, lang=ctx.lang)
    report = ExpertReport(
        expert=spec.name, status="no_data", prompt_version=prompt.version, tool_errors=tool_errors
    )
    # En el chat, «no hay MOAT guardado» por sí solo no justifica una consulta al modelo.
    if not evidence or (ctx.mode == "chat" and all(
        item["tool"] == "moat_quality" and isinstance(item["data"], dict)
        and item["data"].get("status") == "sin_datos" for item in evidence
    )):
        return report
    lang = "en" if prompt.lang == "en" else "es"
    system = f"{prompt.text}\n\n{OUTPUT_CONTRACT[lang]}"
    user = json.dumps(
        {"ticker": ctx.ticker, "question": ctx.question, "mode": ctx.mode, "evidence": evidence},
        ensure_ascii=False,
        default=str,
    )
    parsed: Any = None
    for _ in range(MAX_FORMAT_ATTEMPTS):
        report.llm_calls += 1
        text = await reasoner(system, user, spec.max_tokens, f"expert_team.{spec.name}")
        try:
            parsed = parse_json_response(text)
        except Exception:
            parsed = None
        if isinstance(parsed, dict):
            break
    if not isinstance(parsed, dict):
        report.status = "error"
        report.error = "invalid_json"
        return report
    stance = str(parsed.get("stance") or "neutral").lower()
    report.stance = stance if stance in _STANCES else "neutral"  # type: ignore[assignment]
    for claim in _parse_claims(parsed.get("claims")):
        claim.reason = validator(claim, ledger, spec)
        # Motivo con prefijo «mark:» = se conserva marcada como «sin fuente».
        kept = not claim.reason or claim.reason.startswith("mark:")
        (report.claims if kept else report.dropped).append(claim)
    # Solo las fuentes de las afirmaciones aceptadas se exponen al lector del chat.
    # No atribuir el resumen de 2024 a una única cita de 2025, aunque el valor coincida.
    if ctx.mode == "chat":
        visible = {cid for claim in report.claims if not claim.reason for cid in claim.citations}
        evidence = [ev for ev in evidence if ev["id"] in visible]
    if evidence:
        report.summary = _checked_summary(str(parsed.get("summary") or "").strip(), evidence, ledger, spec, validator)
    report.status = "ok"
    return report

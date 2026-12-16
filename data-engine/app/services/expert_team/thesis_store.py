"""Prepara el informe privado en el sobre durable del workflow.

El informe nunca sustituye a la tesis principal, no consume una versión de
empresa y no pasa por la aprobación de tesis. Su id estable es la corrida
del panel: GET /thesis/{ticker}/experts?run=N.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

#: Aviso visible en el borrador: el equipo no da consejo financiero.
DISCLAIMER_ES = (
    "No es consejo financiero (Not financial advice). Borrador generado por el "
    "equipo de expertos: recoge solo afirmaciones con cita verificada en esta "
    "corrida; no es una valoración ni sustituye a la tesis generada."
)


def _reports(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    # TeamResult.to_dict() conserva las tuplas de Claim.citations; después de
    # JSON son listas. Resolverlas igual sin mutar el resultado ni su huella.
    sources: dict[str, dict[str, Any] | None] = {}
    for source in _sources(result):
        cid = source["id"]
        if isinstance(cid, str) and cid.strip():
            # Un id repetido no identifica una fuente de forma inequívoca.
            sources[cid] = source if cid not in sources else None
    reports = []
    for report in result.get("reports") or []:
        if not isinstance(report, dict):
            continue
        claims = []
        for claim in report.get("claims") or []:
            if not isinstance(claim, dict):
                continue
            if not claim.get("reason") and not _has_citations(claim, report.get("expert"), sources):
                claim = {**claim, "reason": "uncited"}
            claims.append(claim)
        reports.append({**report, "claims": claims})
    return reports


def _has_citations(
    claim: Mapping[str, Any], expert: str | None, sources: Mapping[str, dict[str, Any] | None]
) -> bool:
    refs = claim.get("citations")
    if not isinstance(refs, (list, tuple)) or not refs:
        return False
    for cid in refs:
        source = sources.get(cid) if isinstance(cid, str) else None
        # Informes antiguos sin dueño en la fuente: basta su id en esta corrida.
        if source is None or source.get("expert") not in (None, expert):
            return False
    return True


def _valid_claims(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        c
        for c in report.get("claims") or []
        if isinstance(c, dict)
        and not c.get("reason")
        and str(c.get("text") or "").strip()
    ]


def _dropped_claims(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        c
        for c in report.get("claims") or []
        if isinstance(c, dict)
        and c.get("reason")
        and str(c.get("text") or "").strip()
    ]


def _sources(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [s for s in result.get("sources") or [] if isinstance(s, dict) and s.get("id")]


def _verdict(result: Mapping[str, Any]) -> dict[str, Any] | None:
    verdict = result.get("verdict")
    return verdict if isinstance(verdict, dict) else None


def team_result_fingerprint(result: Mapping[str, Any]) -> str:
    """Huella estable del resultado del equipo (plan, informes, fuentes, conflictos, veredicto)."""
    canonical = json.dumps(result, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _labels() -> dict[str, Any]:
    from app.services.expert_team.chat import _LABELS

    return _LABELS["es"]


def _source_title(source: Mapping[str, Any]) -> str:
    from app.services.expert_team.chat import _source_label

    return _source_label(dict(source), "es")


def _verdict_sentence(result: Mapping[str, Any]) -> str:
    """El veredicto en una frase, o por qué no lo hay."""
    verdict = _verdict(result)
    if verdict is None:
        return "Sin veredicto del juez: los expertos no discreparon en postura."
    source = str(verdict.get("source") or "")
    if source == "timeout":
        return "El juez no llegó a tiempo: sin veredicto, quedan las posturas de cada experto."
    if source != "judge":
        return "Sin veredicto del juez: el conflicto quedó sin resolver."
    labels = _labels().get("labels", {})
    label = labels.get(str(verdict.get("label") or ""), str(verdict.get("label") or ""))
    rationale = str(verdict.get("rationale") or "").strip()
    sentence = f"Veredicto del juez: {label}."
    if rationale:
        sentence += f" {rationale}"
    return sentence


def render_expert_team_markdown(
    result: Mapping[str, Any], ticker: str, *, workflow_run_id: int | None = None
) -> str:
    """Borrador legible del veredicto: veredicto, expertos, fuentes y conflictos."""
    labels = _labels()
    symbol = ticker.strip().upper()
    sources = _sources(result)
    numbers = {str(src["id"]): n for n, src in enumerate(sources, start=1)}
    reports = _reports(result)
    validated = sum(len(_valid_claims(r)) for r in reports)
    dropped = sum(len(_dropped_claims(r)) for r in reports)

    lines = [
        f"# Equipo de expertos — {symbol}",
        "",
        f"> {DISCLAIMER_ES}",
        "",
        "## Veredicto del juez",
        "",
        _verdict_sentence(result),
        "",
        "## Expertos",
        "",
    ]
    for report in reports:
        expert = str(report.get("expert") or "")
        name = labels.get(expert, expert)
        stance = labels.get("labels", {}).get(
            str(report.get("stance") or ""), str(report.get("stance") or "")
        )
        status = str(report.get("status") or "")
        status_text = labels.get(status, status) if status in ("no_data", "timeout", "error") else status
        claims = _valid_claims(report)
        lines.append(f"### {name} — {stance} ({status_text})")
        lines.append("")
        summary = str(report.get("summary") or "").strip()
        if summary and claims:
            lines.append(summary)
            lines.append("")
        if not claims:
            lines.append("Sin afirmaciones validadas.")
            lines.append("")
            continue
        for claim in claims:
            refs = "".join(
                f"[{numbers[str(cid)]}]" for cid in claim.get("citations") or [] if str(cid) in numbers
            )
            lines.append(f"- {claim.get('text')}{(' ' + refs) if refs else ''}")
        lines.append("")
    lines += ["## Fuentes", ""]
    if not sources:
        lines.append("Sin fuentes citadas.")
        lines.append("")
    for src in sources:
        url = str(src.get("url") or "").strip()
        title = _source_title(src)
        lines.append(
            f"{numbers[str(src['id'])]}. {title}"
            + (f" — {url}" if url.startswith(("https://", "http://")) else "")
        )
    lines += ["", "## Conflictos", ""]
    conflicts = [c for c in result.get("conflicts") or [] if isinstance(c, dict)]
    if not conflicts:
        lines.append("Sin conflictos entre expertos.")
        lines.append("")
    for conflict in conflicts:
        if conflict.get("type") == "stance":
            pos = ", ".join(labels.get(e, e) for e in conflict.get("positive", []))
            neg = ", ".join(labels.get(e, e) for e in conflict.get("negative", []))
            lines.append(
                f"- {labels.get('stance', '{pos} a favor y {neg} en contra').format(pos=pos, neg=neg)}"
            )
        else:
            lines.append(
                f"- {labels.get('metric', '{metric}: cifras distintas según el experto').format(metric=conflict.get('metric', ''))}"
            )
    lines += [
        "",
        "## Trazabilidad",
        "",
        f"- Expertos en el plan: {', '.join(str(p) for p in result.get('plan') or []) or 'ninguno'}.",
        f"- Afirmaciones validadas: {validated}; descartadas por falta de cita: {dropped}.",
    ]
    if workflow_run_id is not None:
        lines.append(f"- Corrida del workflow: {workflow_run_id}.")
    lines.append("- Estado: informe del panel; no publicado.")
    return "\n".join(lines).strip() + "\n"


def render_expert_team_summary(result: Mapping[str, Any], ticker: str) -> str:
    """Resumen ejecutivo: veredicto y cobertura del equipo."""
    reports = _reports(result)
    validated = sum(len(_valid_claims(r)) for r in reports)
    answered = [str(r.get("expert") or "") for r in reports if _valid_claims(r)]
    symbol = ticker.strip().upper()
    summary = (
        f"Equipo de expertos sobre {symbol}: {len(answered)} de {len(reports)} expertos "
        f"con afirmaciones validadas ({validated} en total). {_verdict_sentence(result)} "
        "Informe no publicado; no es consejo financiero."
    )
    return summary


def _trace_metadata(
    result: Mapping[str, Any], *, workflow_run_id: int | None, fingerprint: str
) -> dict[str, Any]:
    """Traza estructurada: qué expertos, qué afirmaciones, qué juez."""
    reports = _reports(result)
    verdict = _verdict(result)
    return {
        "source": "expert_team",
        "workflow_run_id": workflow_run_id,
        "fingerprint": fingerprint,
        "plan": [str(p) for p in result.get("plan") or []],
        "verdict": dict(verdict) if verdict is not None else None,
        "judge_timed_out": isinstance(verdict, dict) and verdict.get("source") == "timeout",
        "validated_claims": sum(len(_valid_claims(r)) for r in reports),
        "dropped_claims": sum(len(_dropped_claims(r)) for r in reports),
        "experts": [
            {
                "name": str(r.get("expert") or ""),
                "status": str(r.get("status") or ""),
                "stance": str(r.get("stance") or ""),
                "prompt_version": r.get("prompt_version"),
                "summary": str(r.get("summary") or ""),
                "claims": [
                    {
                        "text": str(c.get("text") or ""),
                        "citations": [str(cid) for cid in c.get("citations") or []],
                        "numbers": list(c.get("numbers") or []),
                        "metric": c.get("metric"),
                    }
                    for c in _valid_claims(r)
                ],
                "dropped": [
                    {"text": str(c.get("text") or ""), "reason": str(c.get("reason") or "uncited")}
                    for c in _dropped_claims(r)
                ],
                "error": r.get("error"),
            }
            for r in reports
        ],
        "sources": [
            {str(k): v for k, v in src.items() if not str(k).startswith("_")} for src in _sources(result)
        ],
        "conflicts": [dict(c) for c in result.get("conflicts") or [] if isinstance(c, dict)],
    }


def prepare_team_report(
    result: dict[str, Any], ticker: str, *, workflow_run_id: int,
) -> dict[str, Any]:
    """Normaliza citas y prepara el único artefacto guardado en workflow_runs."""
    reports = _reports(result)
    normalized = {**result, "reports": reports}
    if not any(_valid_claims(report) for report in reports):
        return {"result": normalized, "expert_report": None}

    fingerprint = team_result_fingerprint(normalized)
    return {
        "result": normalized,
        "expert_report": {
            "status": "draft",
            "markdown": render_expert_team_markdown(normalized, ticker, workflow_run_id=workflow_run_id),
            "summary": render_expert_team_summary(normalized, ticker),
            "trace": _trace_metadata(normalized, workflow_run_id=workflow_run_id, fingerprint=fingerprint),
        },
    }

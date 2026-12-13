"""Memoria de decisiones verificable: hipótesis, riesgos, invalidación, resultado.

La entrada del diario ya guardaba motivo (``rationale``), hipótesis
(``what_must_be_true``), precio, fecha y versión de tesis/modelo contra la que
se decidió. Faltaban los riesgos asumidos, las condiciones que invalidarían
la decisión y el resultado al revisarla, así que una decisión no se podía
contrastar después sin reescribir la historia.

Todo vive en ``metadata_["decision_memory"]`` (sin migración): las entradas
antiguas se leen con listas vacías y sin resultado, nunca con datos
inventados. El resultado se registra con historial: revisar dos veces no
borra la primera revisión.
"""

from __future__ import annotations

from typing import Any

OUTCOME_VERDICTS = ("confirmed", "refuted", "mixed", "inconclusive")
# Confirmada/refutada cierra la decisión; mixta/no concluyente la deja
# revisada pero reabrible a una revisión posterior con evidencia nueva.
_CLOSING_VERDICTS = frozenset({"confirmed", "refuted"})

MAX_ITEMS = 30
MAX_ITEM_CHARS = 1000


def clean_items(items: list[str] | None) -> list[str]:
    """Lista acotada de frases no vacías, sin duplicados exactos."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in items or []:
        item = " ".join(str(raw).split())[:MAX_ITEM_CHARS].strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
        if len(out) >= MAX_ITEMS:
            break
    return out


def decision_memory(entry: Any) -> dict[str, Any]:
    """Foto normalizada de la memoria de una entrada (legado incluido)."""
    meta = entry.metadata_ if isinstance(getattr(entry, "metadata_", None), dict) else {}
    stored = meta.get("decision_memory") if isinstance(meta.get("decision_memory"), dict) else {}
    hypothesis = clean_items(
        stored.get("hypothesis") if isinstance(stored.get("hypothesis"), list)
        else list(getattr(entry, "what_must_be_true", None) or [])
    )
    outcome = stored.get("outcome") if isinstance(stored.get("outcome"), dict) else None
    raw_history = stored.get("outcome_history")
    history: list[Any] = raw_history if isinstance(raw_history, list) else []
    return {
        "hypothesis": hypothesis,
        "risks": clean_items(stored.get("risks") if isinstance(stored.get("risks"), list) else []),
        "invalidation_conditions": clean_items(
            stored.get("invalidation_conditions")
            if isinstance(stored.get("invalidation_conditions"), list) else []
        ),
        "outcome": outcome,
        "outcome_history": [item for item in history if isinstance(item, dict)],
    }


def build_decision_memory(
    *,
    hypothesis: list[str],
    risks: list[str] | None,
    invalidation_conditions: list[str] | None,
) -> dict[str, Any]:
    return {
        "version": 1,
        "hypothesis": clean_items(hypothesis),
        "risks": clean_items(risks),
        "invalidation_conditions": clean_items(invalidation_conditions),
        "outcome": None,
        "outcome_history": [],
    }


def status_for_verdict(verdict: str) -> str:
    if verdict not in OUTCOME_VERDICTS:
        raise ValueError(f"Resultado no válido: {verdict}")
    return "closed" if verdict in _CLOSING_VERDICTS else "reviewed"

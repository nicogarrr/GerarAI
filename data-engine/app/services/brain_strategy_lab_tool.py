"""Cerebro: veredictos guardados del Strategy Lab (DSR, overfitting).

La tabla ``strategy_lab_verdicts`` (migración 0164) guarda el veredicto de
cada run del Laboratorio (PR-A), pero el Cerebro no la leía: «¿qué tal mi
estrategia de momentum?» o «¿hay overfitting en mi estrategia?» caían en el
flujo general.

Reglas:
- Determinista sobre lo guardado, sin LLM: veredicto traducido, DSR con
  fecha del run, n_trials y los avisos del motor VERBATIM (umbrales sin
  calibrar, independencia de pruebas, «no prueba que vaya a funcionar»).
- DSR ausente se declara N/D; nunca se materializa un 0. Un veredicto
  «no_calculable» se dice tal cual, con su estado (muestra_insuficiente,
  pruebas_insuficientes...).
- Top 1 por estrategia nombrada (el más reciente); sin filas, hueco
  declarado; nada se inventa.
- Routing acotado: «estrategia» + laboratorio/overfitting/DSR/backtest con
  estrategia nombrada o única guardada; preguntas de concepto («qué es el
  DSR / el overfitting») -> ``None``.
"""

from __future__ import annotations

import re

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.schemas import ChatResponse
from app.services.brain_candles_tool import _english

_ASKS_LAB_RE = re.compile(
    r"(?i)\boverfitting\b|\bsobreajuste\b|\bdsr\b|\bdeflated\s+sharpe\b"
    r"|\bbacktest(?:ing)?\b|\bestrategia\b.*\b(?:laboratorio|lab|validaci[oó]n|walk[- ]forward)\b"
    r"|\b(?:laboratorio|lab)\b.*\bestrategia\b"
)
# Pregunta de concepto: «qué es el DSR / el overfitting / un backtest».
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa)\s+(?:el|la|un[ao]?)?\s*(?:dsr|overfitting|sobreajuste|backtest|deflated\s+sharpe)\b"
    r"|\bwhat(?:'s|\s+is)\s+(?:a\s+|the\s+)?(?:dsr|overfitting|backtest|deflated\s+sharpe)\b"
)

_VERDICT_ES = {
    "sin_senal_de_overfitting_detectada": "sin señal de overfitting detectada",
    "dudoso": "dudoso",
    "probablemente_ajustado_al_pasado": "probablemente ajustado al pasado",
    "no_calculable": "no calculable",
    "referencia": "referencia (benchmark, sin veredicto propio)",
}
_VERDICT_EN = {
    "sin_senal_de_overfitting_detectada": "no overfitting signal detected",
    "dudoso": "doubtful",
    "probablemente_ajustado_al_pasado": "probably fitted to the past",
    "no_calculable": "not computable",
    "referencia": "reference (benchmark, no verdict of its own)",
}


def _fmt_day(value, en: bool) -> str:
    if value is None:
        return "N/D"
    return value.date().isoformat() if en else value.strftime("%d/%m/%Y")


def _fmt_num(value) -> str:
    if value is None:
        return "N/D"
    return f"{float(value):.4f}".rstrip("0").rstrip(".")


def _find_verdict(db: Session, question: str) -> StrategyLabVerdict | None:
    """El veredicto de la estrategia nombrada; sin nombre, el más reciente
    solo si hay exactamente una estrategia guardada (no se adivina)."""
    rows = db.scalars(
        select(StrategyLabVerdict)
        .where(*tenant_filters(db, StrategyLabVerdict))
        .order_by(StrategyLabVerdict.as_of.desc().nulls_last(), StrategyLabVerdict.id.desc())
    ).all()
    if not rows:
        return None
    q = (question or "").lower()
    named = [r for r in rows if r.strategy_key.lower() in q]
    if named:
        # Varias corridas de la misma estrategia: la más reciente. Varias estrategias nombradas: no se adivina.
        return named[0] if len({r.strategy_key for r in named}) == 1 else None
    keys = {r.strategy_key for r in rows}
    if len(keys) == 1:
        return rows[0]
    return None


def _holdout_lines(db: Session, en: bool) -> list[str]:
    """Estado del libro del holdout del tenant (todas las estrategias, no solo la preguntada).

    Solo cuentan como evaluaciones finales las filas con estado ``ok``; el resto (en curso, fallidas o
    sin muestra) se cuenta aparte como intentos, porque también gastan el holdout. Sin la tabla
    (migración 0166 sin aplicar) degrada a «no disponible» en vez de fallar.
    """
    if not inspect(db.get_bind()).has_table(StrategyLabHoldoutEntry.__tablename__):
        return ["Holdout ledger: unavailable (migration pending)." if en else
                "Libro del holdout: no disponible (migración pendiente)."]
    estados = db.scalars(
        select(StrategyLabHoldoutEntry.estado).where(*tenant_filters(db, StrategyLabHoldoutEntry))
    ).all()
    if not estados:
        return ["Holdout not evaluated yet (any strategy)." if en else "Holdout sin evaluar todavía (ninguna estrategia)."]
    finales = sum(1 for e in estados if e == "ok")
    otros = len(estados) - finales
    if en:
        txt = f"Holdout ledger (all strategies, not only this one): {finales} final evaluation(s) with result"
        if otros:
            txt += f", {otros} other attempt(s) (in progress, failed or short sample) that also spent holdout"
        if len(estados) > 1:
            txt += "; contaminated from the second attempt"
    else:
        txt = f"Libro del holdout (todas las estrategias, no solo esta): {finales} evaluación(es) final(es) con resultado"
        if otros:
            txt += f", {otros} otro(s) intento(s) (en curso, fallidos o sin muestra) que también gastan holdout"
        if len(estados) > 1:
            txt += "; contaminado desde el segundo intento"
    return [txt + "."]


def _cost_and_holdout_lines(db: Session, row: StrategyLabVerdict, en: bool) -> list[str]:
    """Coste por lado y de equilibrio guardados, y cuántas evaluaciones de holdout lleva el libro."""
    out: list[str] = []
    lote = (row.raw or {}).get("lote") or {}
    coste = lote.get("coste_lado_bp")
    equilibrio = lote.get("coste_equilibrio_bp_lado")
    if coste is not None:
        if equilibrio is None:
            eq = "not computable" if en else "no calculable"
        else:
            eq = f"{_fmt_num(equilibrio)} bp"
        if en:
            out.append(f"Cost per side: {_fmt_num(coste)} bp (editable assumption); break-even cost: {eq}.")
        else:
            out.append(f"Coste por lado: {_fmt_num(coste)} bp (supuesto editable); coste de equilibrio: {eq}.")
    out.extend(_holdout_lines(db, en))
    out.append("Survivorship bias: NOT MEASURED." if en else "Sesgo de supervivencia: NO_MEDIDO.")
    return out


def answer_strategy_lab_question(db: Session, question: str) -> ChatResponse | None:
    """Veredicto guardado del Laboratorio, o ``None`` si no es su pregunta."""
    text = (question or "").strip()
    if not text:
        return None
    if not _ASKS_LAB_RE.search(text):
        return None
    if _CONCEPT_RE.search(text):
        return None
    en = _english()

    row = _find_verdict(db, text)
    if row is None:
        count = db.scalars(
            select(StrategyLabVerdict.strategy_key)
            .where(*tenant_filters(db, StrategyLabVerdict))
            .group_by(StrategyLabVerdict.strategy_key)
        ).all()
        if not count:
            msg = (
                "I have no saved Strategy Lab verdict yet (gap declared; verdicts are saved when a run closes)."
                if en
                else "No tengo ningún veredicto del Laboratorio guardado todavía (hueco declarado; se guardan al cerrar un run)."
            )
        else:
            msg = (
                f"You name no strategy and I have several saved ({', '.join(sorted(count))}); name one."
                if en
                else f"No nombras estrategia y tengo varias guardadas ({', '.join(sorted(count))}); nómbrala."
            )
        return ChatResponse(
            answer=msg,
            confidence=0,
            insufficient_data=True,
            llm_trace={"path": "strategy_lab", "provider_calls": 0, "generated": False},
            sources=[],
        )

    verdict = (_VERDICT_EN if en else _VERDICT_ES).get(row.veredicto or "")
    lines = []
    head = f"**{row.strategy_key}**"
    lines.append(head)
    if verdict is None:
        lines.append(
            f"Saved verdict: the engine returned an unrecognized state ({row.estado}); I don't translate it."
            if en
            else f"Veredicto guardado: el motor devolvió un estado no reconocido ({row.estado}); no lo traduzco."
        )
    else:
        day = _fmt_day(row.as_of, en)
        if row.n_trials is None:
            trials = ""
        elif en:
            trials = f", {row.n_trials} trials"
        else:
            trials = f", {row.n_trials} pruebas"
        if en:
            lines.append(f"Saved verdict ({day}): {verdict}, DSR {_fmt_num(row.dsr)}{trials}.")
        else:
            lines.append(f"Veredicto guardado ({day}): {verdict}, DSR {_fmt_num(row.dsr)}{trials}.")
    lines.extend(_cost_and_holdout_lines(db, row, en))
    if row.avisos:
        lines.append("Engine warnings (verbatim):" if en else "Avisos del motor (verbatim):")
        lines.extend(f"- {a}" for a in row.avisos)
    return ChatResponse(
        answer="\n".join(lines),
        confidence=0,
        insufficient_data=False,
        llm_trace={"path": "strategy_lab", "provider_calls": 0, "generated": False},
        sources=[
            {
                "type": "strategy_lab_verdict",
                "id": row.id,
                "title": f"Lab verdict {row.strategy_key}" if en else f"Veredicto Lab {row.strategy_key}",
                "url": "/propicks/estrategias",
            }
        ],
    )

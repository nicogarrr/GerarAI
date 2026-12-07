"""Mide el guard de anclaje del Cerebro con la semilla ANONIMIZADA y un tope duro de llamadas.

Por defecto usa el proveedor simulado (sin red, 0 llamadas externas). No existe aquí ningún
camino que construya un proveedor real: ``run`` acepta cualquier proveedor inyectado, pero la
CLI solo lanza el simulado y rechaza ``--external``. Cablear un proveedor externo exige que
Nico lo decida (coste, clave, privacidad) y se hace en otra PR.

Métrica: de las 6 preguntas que llegan al LLM, cuántas tuvieron ``grounding`` distinto de ok
(cifras o tickers no anclados) o ``fallback_reason`` ungrounded/empty. Se lee de ``llm_trace``.

Ejecutar DENTRO de pytest (necesita el entorno de conftest para sembrar la BD):
    PYTHONPATH=.:tests pytest tests/test_eval_grounding_anonymized.py -q
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

MAX_CALLS = 30

QUESTIONS = [
    ("riesgo", "¿qué riesgos tiene mi cartera?"),
    ("recorte", "¿dónde debería recortar posición?"),
    ("aportacion", "¿dónde conviene aportar este mes?"),
    ("invalidacion", "¿cuándo se invalidan mis tesis?"),
    ("watchlist", "¿qué está barato de mi watchlist?"),
    ("perfil", "¿qué sabes de mí?"),
]
BAD_REASONS = {"ungrounded", "empty"}


class BudgetExceeded(RuntimeError):
    pass


class CappedProvider:
    """Cuenta cada llamada ANTES de enviarla y corta al llegar al tope."""

    def __init__(self, inner, max_calls: int = MAX_CALLS) -> None:
        if not 0 < max_calls <= MAX_CALLS:
            raise ValueError(f"max_calls debe estar entre 1 y {MAX_CALLS}")
        self._inner = inner
        self.max_calls = max_calls
        self.count = 0
        self.name = getattr(inner, "name", "capped")

    def __getattr__(self, item):
        return getattr(self._inner, item)

    async def complete(self, request):
        if self.count >= self.max_calls:
            raise BudgetExceeded(f"tope de {self.max_calls} llamadas alcanzado")
        self.count += 1
        return await self._inner.complete(request)


def anchoring_guard(questions: list[tuple[str, str]], leaks_found: list[str]) -> None:
    """Para antes de cualquier llamada: la semilla debe estar limpia y las preguntas sin entidades reales."""
    from tests.cerebro_seed_anon import mapping

    if leaks_found:
        raise SystemExit(f"Semilla con datos reales, no se envía nada: {leaks_found[:3]}")
    for _id, q in questions:
        for real in mapping():
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(real)}(?![A-Za-z0-9])", q):
                raise SystemExit(f"La pregunta {_id} contiene una entidad real: {real}")


def summarize(rows: list[dict]) -> dict:
    bad = [r for r in rows if r["grounding"] not in (None, "ok") or r["fallback_reason"] in BAD_REASONS
           or r["ungrounded_numbers"] or r["ungrounded_tickers"]]
    n = len(rows)
    return {"preguntas": n, "no_ancladas": len(bad), "tasa_no_anclada": round(len(bad) / n, 3) if n else None,
            "casos": [r["id"] for r in bad]}


async def run(provider, max_calls: int = MAX_CALLS, questions=QUESTIONS) -> dict:
    from app.services import user_context
    from app.services.chat_service import ChatService
    from scripts.eval_cerebro_harness import StubProvider
    from tests.cerebro_seed import seeded_session
    from tests.cerebro_seed_anon import anon_dca_reader, anonymized_session, leaks, surviving_amounts

    # Solo el simulado: cualquier otro proveedor se cablea en otra PR, tras decidirlo Nico.
    if not isinstance(provider, StubProvider):
        raise SystemExit("Solo se admite StubProvider: un proveedor real exige decisión de Nico.")
    db = anonymized_session()
    survivors = surviving_amounts(seeded_session(), db)
    if survivors:
        raise SystemExit(f"Importes originales sin anonimizar: {survivors[:3]}")
    anchoring_guard(questions, leaks(db))
    capped = CappedProvider(provider, max_calls)
    user_context.default_dca_reader = anon_dca_reader
    service = ChatService(provider=capped)
    rows = []
    for qid, q in questions:
        try:
            response = await service.answer(db, q, "portfolio", None)
            trace = response.llm_trace or {}
        except BudgetExceeded:
            trace = {"fallback_reason": "budget"}
        rows.append({
            "id": qid, "grounding": trace.get("grounding"),
            "ungrounded_numbers": trace.get("ungrounded_numbers") or [],
            "ungrounded_tickers": trace.get("ungrounded_tickers") or [],
            "fallback_reason": trace.get("fallback_reason"),
        })
    return {"llamadas": capped.count, "tope": capped.max_calls, "proveedor": capped.name,
            "resumen": summarize(rows), "filas": rows}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--external" in argv:
        raise SystemExit("Proveedor externo no habilitado: requiere decisión de Nico (clave, coste, privacidad).")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.eval_cerebro_harness import StubProvider

    print(asyncio.run(run(StubProvider())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

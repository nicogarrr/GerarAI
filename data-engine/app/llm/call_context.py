"""Contexto de una corrida para atribuir segundos a llamadas LLM concretas.

``llm.call`` (adapters.py) ya registra la duracion de cada llamada, pero sin
saber a que run, tenant o ticker pertenecia: los segundos de una fase larga
(p. ej. compose_thesis) no se podian atribuir. Aqui la corrida activa un
contexto (ContextVar, se propaga a los hilos puente) y cada llamada anade su
registro. Solo metadatos: tarea, modelo, estado, duracion y tokens; nunca
prompts ni respuestas. Sin contexto activo todo es no-op.
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from threading import Lock

MAX_CALLS = 200


@dataclass
class CallContext:
    run_id: int | None
    tenant_id: int | None
    ticker: str | None
    calls: list[dict] = field(default_factory=list)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def add(self, entry: dict) -> None:
        with self._lock:
            if len(self.calls) < MAX_CALLS:
                self.calls.append(entry)

    def summary(self) -> dict:
        with self._lock:
            calls = list(self.calls)
        by_task: dict[str, dict] = {}
        for c in calls:
            bucket = by_task.setdefault(str(c["task"]), {"calls": 0, "duration_ms": 0, "models": set()})
            bucket["calls"] += 1
            bucket["duration_ms"] += int(c["duration_ms"])
            bucket["models"].add(str(c["model"]))
        return {
            "calls": len(calls),
            "duration_ms": sum(int(c["duration_ms"]) for c in calls),
            "by_task": {
                task: {"calls": b["calls"], "duration_ms": b["duration_ms"], "models": sorted(b["models"])}
                for task, b in by_task.items()
            },
        }


_current: contextvars.ContextVar[CallContext | None] = contextvars.ContextVar("llm_call_context", default=None)


def current() -> CallContext | None:
    return _current.get()


@contextlib.contextmanager
def activate(run_id: int | None, tenant_id: int | None, ticker: str | None) -> Iterator[CallContext]:
    ctx = CallContext(run_id=run_id, tenant_id=tenant_id, ticker=ticker)
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)


def record_call(*, task: str | None, model: str, status: str, duration_ms: int, output_tokens: int | None) -> None:
    ctx = _current.get()
    if ctx is None:
        return
    ctx.add(
        {
            "task": task or "-",
            "model": model,
            "status": status,
            "duration_ms": int(duration_ms),
            "output_tokens": output_tokens,
        }
    )


def safe_ticker(ticker: object) -> str:
    """Ticker apto para una linea de log: sin espacios ni saltos de linea, max 20."""
    return re.sub(r"[^A-Za-z0-9.\-^=]", "_", str(ticker or "-"))[:20]


def log_fields() -> str:
    """Sufijo para la linea llm.call: run, tenant y ticker de la corrida activa."""
    ctx = _current.get()
    if ctx is None:
        return ""
    return f" run={ctx.run_id} tenant={ctx.tenant_id} ticker={safe_ticker(ctx.ticker)}"

"""Traza de herramientas del Cerebro: que se llamo, con que y que salio.

Estilo ROIC: cada respuesta del chat lleva `tool_trace`, una lista corta y
legible de las herramientas/rutas que la produjeron. Dos fuentes, sin
inventar ninguna:

1. Llamadas registradas explicitamente por una herramienta determinista con
   `record_tool_call` (nombre, argumentos resumidos, resultado resumido).
2. Si nadie registro nada, la ruta real que declara `llm_trace.path` y las
   fuentes citadas, rotuladas como ruta y fuentes, no como herramientas
   imaginadas.

Los argumentos se resumen y se acotan: nunca salen secretos, tokens ni
textos largos por la traza.
"""

from __future__ import annotations

import contextvars
import re

_MAX_ENTRIES = 12
_MAX_TEXT = 240
_SECRET_KEY_RE = re.compile(
    r"(token|secret|password|api[_-]?key|authorization|cookie|credential)",
    re.IGNORECASE,
)

_RECORDED: contextvars.ContextVar[list[dict] | None] = contextvars.ContextVar(
    "brain_tool_trace_recorded", default=None
)


def start_recording() -> contextvars.Token:
    return _RECORDED.set([])


def stop_recording(token: contextvars.Token) -> list[dict]:
    recorded = _RECORDED.get() or []
    _RECORDED.reset(token)
    return list(recorded)


def _clean(value: object, *, depth: int = 0) -> object:
    if depth > 2:
        return "…"
    if isinstance(value, dict):
        return {
            str(key)[:60]: ("[oculto]" if _SECRET_KEY_RE.search(str(key)) else _clean(item, depth=depth + 1))
            for key, item in list(value.items())[:12]
        }
    if isinstance(value, (list, tuple)):
        return [_clean(item, depth=depth + 1) for item in list(value)[:8]]
    if isinstance(value, str):
        return value[:_MAX_TEXT]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:_MAX_TEXT]


def record_tool_call(
    tool: str,
    arguments: dict | None = None,
    result_summary: str | None = None,
    *,
    status: str = "ok",
) -> None:
    """Registra una llamada real. Sin grabacion activa no hace nada."""
    recorded = _RECORDED.get()
    if recorded is None or len(recorded) >= _MAX_ENTRIES:
        return
    recorded.append({
        "tool": str(tool)[:80],
        "arguments": _clean(arguments or {}),
        "result": (result_summary or "")[:_MAX_TEXT],
        "status": status if status in ("ok", "sin_datos", "error") else "ok",
    })


def build_tool_trace(response, recorded: list[dict] | None = None) -> list[dict]:
    """Traza final para una ChatResponse ya construida."""
    entries: list[dict] = list(recorded or [])
    llm_trace = getattr(response, "llm_trace", None) or {}
    if not entries:
        path = llm_trace.get("path") if isinstance(llm_trace, dict) else None
        if path:
            entries.append({
                "tool": f"ruta:{path}",
                "arguments": {},
                "result": (
                    "Ruta determinista del Cerebro"
                    if getattr(response, "model", None) in ("deterministic", "small-talk")
                    else "Ruta del Cerebro con modelo"
                ),
                "status": "ok",
            })
        elif getattr(response, "model", None):
            entries.append({
                "tool": "cerebro",
                "arguments": {},
                "result": f"Respuesta generada con {response.model}",
                "status": "ok",
            })
    sources = getattr(response, "sources", None) or []
    if sources:
        titles = [
            str(source.get("title") or source.get("type") or "fuente")[:80]
            for source in sources[:6]
            if isinstance(source, dict)
        ]
        entries.append({
            "tool": "fuentes_citadas",
            "arguments": {"count": len(sources)},
            "result": "; ".join(titles)[:_MAX_TEXT],
            "status": "ok",
        })
    context = getattr(response, "context", None) or {}
    if isinstance(context, dict) and context.get("ticker"):
        entries.append({
            "tool": "contexto_pagina",
            "arguments": {"ticker": str(context["ticker"])[:20]},
            "result": "Empresa de la pagina resuelta en servidor",
            "status": "ok",
        })
    return entries[:_MAX_ENTRIES]

"""Traza de herramientas del Cerebro: que se llamo, con que y que salio.

Estilo ROIC: cada respuesta del chat lleva `tool_trace`, una lista corta y
legible de las herramientas que la produjeron. Dos fuentes, sin inventar
ninguna:

1. Llamadas registradas explicitamente por una herramienta determinista con
   `record_tool_call` (nombre, argumentos resumidos, resultado resumido).
2. Si nadie registro nada, una entrada generica segun el tipo de respuesta
   (datos guardados o modelo) y las fuentes citadas.

La traza se pinta en la burbuja del Cerebro: nunca lleva nombres internos
(``ruta:portfolio_theses``, ``fuentes_citadas``...), solo etiquetas legibles.
El contador de fuentes es el de las visibles en la interfaz (deduplicadas
por tipo e id y con el mismo tope que aplica el frontal), para que el
numero anunciado cuadre con las fuentes que el usuario puede ver.

Los argumentos se resumen y se acotan: nunca salen secretos, tokens ni
textos largos por la traza.
"""

from __future__ import annotations

import contextvars
import re

_MAX_ENTRIES = 12
_MAX_TEXT = 240
# Mismo tope que `sanitizePortfolioChatCitations` en el frontal: anunciar
# mas fuentes de las que la interfaz muestra rompe la coherencia del
# contador (se anunciaban cientos y se veian 24).
_MAX_VISIBLE_SOURCES = 24

_TOOL_LABELS = {
    "fuentes_citadas": "Fuentes citadas",
    "contexto_pagina": "Contexto de la página",
    "cerebro": "Cerebro",
    "screener_lenguaje_natural": "Buscador de empresas",
}


def _tool_label(tool: object) -> str:
    """Etiqueta legible de una herramienta; nunca el nombre interno."""
    name = str(tool or "").strip()
    if not name or name.startswith("ruta:"):
        return "Datos guardados"
    if name in _TOOL_LABELS:
        return _TOOL_LABELS[name]
    if re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)*", name):
        label = name.replace("_", " ")
        return label[:1].upper() + label[1:]
    return name[:80]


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


def _visible_source_count(sources: list) -> int:
    """Fuentes que la interfaz muestra: deduplicadas y con su tope."""
    seen: set[tuple[str, str]] = set()
    for source in sources:
        if isinstance(source, dict):
            seen.add((str(source.get("type")), str(source.get("id"))))
        else:
            seen.add(("", str(source)))
    return min(len(seen), _MAX_VISIBLE_SOURCES)


def build_tool_trace(response, recorded: list[dict] | None = None) -> list[dict]:
    """Traza final para una ChatResponse ya construida."""
    entries: list[dict] = [
        {**entry, "tool": _tool_label(entry.get("tool"))}
        for entry in (recorded or [])
        if isinstance(entry, dict)
    ]
    llm_trace = getattr(response, "llm_trace", None) or {}
    if not entries:
        path = llm_trace.get("path") if isinstance(llm_trace, dict) else None
        if path:
            deterministic = getattr(response, "model", None) in ("deterministic", "small-talk")
            entries.append({
                "tool": "Datos guardados" if deterministic else "Cerebro",
                "arguments": {},
                "result": (
                    "Respuesta con tus datos guardados, sin modelo"
                    if deterministic
                    else "Respuesta generada con modelo"
                ),
                "status": "ok",
            })
        elif getattr(response, "model", None):
            entries.append({
                "tool": "Cerebro",
                "arguments": {},
                "result": "Respuesta generada con modelo",
                "status": "ok",
            })
    sources = getattr(response, "sources", None) or []
    if sources:
        titles = [
            str(source.get("title") or source.get("type") or "fuente")[:80]
            for source in sources[:6]
            if isinstance(source, dict)
        ]
        visible = _visible_source_count(sources)
        entries.append({
            "tool": "Fuentes citadas",
            "arguments": {},
            "result": (
                f"{visible} fuente{'s' if visible != 1 else ''} visible"
                f"{'s' if visible != 1 else ''}: " + "; ".join(titles)
            )[:_MAX_TEXT],
            "status": "ok",
        })
    context = getattr(response, "context", None) or {}
    if isinstance(context, dict) and context.get("ticker"):
        entries.append({
            "tool": "Contexto de la página",
            "arguments": {"empresa": str(context["ticker"])[:20]},
            "result": "Empresa de la página que estabas viendo",
            "status": "ok",
        })
    return entries[:_MAX_ENTRIES]

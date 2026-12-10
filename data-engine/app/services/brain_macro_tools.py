"""Herramienta macro del Cerebro: fuentes oficiales en vivo, con cita.

Responde preguntas de contexto macro (tipos del BCE, Euríbor, paro y PIB
del área euro, curva del Tesoro USA, SOFR, paro/CPI/empleo del BLS, PIB
del BEA, paro OCDE, censo USA, posicionamiento COT, Banco Mundial...)
pidiendo los datos a las fuentes registradas en ``macro_source_registry``
EN EL MOMENTO de la pregunta. Composición
DETERMINISTA (sin LLM): una línea por indicador con valor, unidad, periodo
y fuente; un estado degradado (``desfasado``/``sin_datos``/``no_disponible``)
se declara con el aviso literal de la fuente. Nunca se inventa una cifra.

Fail-closed: si TODAS las fuentes invocadas fallan, devuelve ``None`` y la
pregunta sigue a la ruta de datos guardados, con el aviso de fallo en vivo
(``LIVE_FAILURES``) ya cableado en ``chat_service.answer``.
"""

from __future__ import annotations

import asyncio
import logging
import re

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_concept_guard import is_conceptual
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.macro_source_registry import (
    MacroSourceSpec,
    indicator_line,
    resolve_fetcher,
    sources_for_question,
)

logger = logging.getLogger(__name__)

_MACRO_TIMEOUT_SECONDS = 8.0
_LETRA_RE = re.compile(r"(?i)\bletras?\s+del\s+tesoro\b")


async def _fetch(spec: MacroSourceSpec) -> dict | None:
    """Una fuente con tope duro; un fallo o excepcion devuelve None (fail-closed)."""
    try:
        return await asyncio.wait_for(resolve_fetcher(spec)(), timeout=_MACRO_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe la respuesta
        logger.warning("macro source %s fallo", spec.id, exc_info=True)
        return None


async def answer_macro_question(question: str) -> ChatResponse | None:
    """Respuesta con datos macro oficiales pedidos ahora, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de macro europea, o todas las fuentes invocadas fallaron; la ruta
    normal (datos guardados, siempre fechados) responde después.
    """
    text = (question or "").strip()
    if not text or not _live_calls_allowed():
        return None
    if is_conceptual(text) and not _LETRA_RE.search(text):
        # «Qué es el BCE / la curva invertida»: la define el glosario, no una
        # cifra. La letra del Tesoro sigue en vivo por diseño (pineado).
        return None
    sources = sources_for_question(text)
    if not sources:
        return None
    english = _english()
    payloads = dict(zip((s.id for s in sources), await asyncio.gather(*(_fetch(s) for s in sources))))
    available = [s for s in sources if payloads[s.id] is not None]
    failed = [s for s in sources if payloads[s.id] is None]
    if not available:
        sink = LIVE_FAILURES.get()
        if sink is not None:
            sink.append("the official macro sources" if english else "las fuentes macro oficiales")
        return None
    parts: list[str] = []
    citations: list[dict] = []
    for spec in available:
        for indicator in payloads[spec.id].get("indicators") or []:
            parts.append(indicator_line(indicator, english=english))
            url = indicator.get("fuente_url")
            if url:
                citations.append(
                    {
                        "type": "macro_source",
                        "id": f"{spec.id}:{indicator.get('id')}",
                        "title": f"{indicator.get('fuente')}: {indicator.get('nombre')}",
                        "url": url,
                    }
                )
    for spec in failed:
        # Una fuente de la pregunta no respondió: se declara en la respuesta,
        # no se deja creer que el panorama está completo.
        if english:
            parts.append(f"{spec.nombre} did not answer right now; its figures are not shown.")
        else:
            parts.append(f"{spec.nombre} no responde ahora mismo; sus cifras no se muestran.")
    return ChatResponse(
        answer="\n".join(parts),
        sources=citations,
        model="deterministic",
        prompt_version="brain-macro-v2",
        confidence=0.9,
        llm_trace={"path": "macro_live", "provider_calls": 0, "generated": False},
    )

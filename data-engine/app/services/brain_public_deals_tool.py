"""Cerebro: Public Deals (merger-arb cash) guardados, tras su flag.

El módulo Public Deals ya tenía ingesta EDGAR, API y UI tras
``PUBLIC_DEALS_ENABLED`` (apagado), pero el Cerebro no lo leía: «¿qué deals
de fusión en efectivo hay?» caía a la ruta general sin datos. Tool
estructurada con cita al filing, nunca corpus: solo deals completos y
anunciados de ``list_deals``; spread con precio actual de la misma divisa
o N/D; fecha de cierre estimada rotulada como estimación.
Con el flag apagado devuelve ``None``: el chat no cambia.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_data_tools import _number, _source
from app.services.public_deals import DISCLAIMER, list_deals, public_deals_enabled

_ASKS_DEALS_RE = re.compile(
    r"(?i)\b(?:public\s+deals?|merger[-\s]?arb(?:itrage)?|arbitraje\s+de\s+fusi[oó]n|"
    r"deals?\s+de\s+fusi[oó]n|fusi[oó]n(?:es)?\s+en\s+efectivo|cash\s+mergers?|"
    r"spread\s+del\s+deal|deals?\s+anunciados?)\b"
)
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa)\b.*\b(?:merger|arbitraje\s+de\s+fusi[oó]n)\b"
    r"|\bwhat\s+is\b.*\bmerger[-\s]?arb"
)
_MAX_ROWS = 5


def answer_public_deals_question(db: Session, question: str) -> ChatResponse | None:
    """Deals cash anunciados guardados, o ``None`` si no es su pregunta/flag off."""
    text = (question or "").strip()
    if not text or not _ASKS_DEALS_RE.search(text) or _CONCEPT_RE.search(text):
        return None
    if not public_deals_enabled():
        return None
    en = _english()
    payload = list_deals(db, sort="spread")
    deals = payload["deals"][:_MAX_ROWS]
    lines = [
        "**Public Deals · fusiones en efectivo anunciadas (EDGAR)**"
        if not en else "**Public Deals · announced cash mergers (EDGAR)**"
    ]
    sources: list[dict] = []
    if not deals:
        lines.append(
            "No hay deals completos anunciados guardados ahora mismo "
            "(hueco declarado; los incompletos no se sirven)."
            if not en else
            "No complete announced deals saved right now (declared gap; "
            "incomplete ones are not served)."
        )
    for deal in deals:
        math = deal["math"]
        spread = math["spread_gross_pct"]
        spread_text = (
            f"{_number(spread)} %" if spread is not None else "N/D"
        )
        close = deal["estimated_close_on"] or deal["expected_close_text"] or "N/D"
        lines.append(
            f"- {deal['target_name'] or deal['target_ticker'] or 'N/D'}"
            f" ({deal['target_ticker'] or 'N/D'}): "
            f"{_number(deal['cash_price']) if deal['cash_price'] is not None else 'N/D'} {deal['currency']} en efectivo"
            f" · spread bruto {spread_text}"
            f" · cierre estimado (estimación, no hecho): {close}"
            f" · anunciado {deal['announced_on'] or 'N/D'}"
        )
        for source in deal.get("sources") or []:
            url = source.get("url") if isinstance(source, dict) else None
            if url:
                sources.append(_source(
                    "public_deal", deal["id"],
                    f"Deal {deal['target_ticker'] or deal['id']} (EDGAR)", url,
                ))
                break
    if payload.get("incomplete_hidden"):
        lines.append(
            "Hay deals incompletos ocultos: sin precio cash literal en el "
            "filing no se publican." if not en else
            "Incomplete deals are hidden: without a literal cash price in "
            "the filing they are not published."
        )
    lines.append(DISCLAIMER)
    return ChatResponse(
        answer="\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-public-deals-v1",
        confidence=0,
        llm_trace={"path": "public_deals", "provider_calls": 0, "generated": False},
    )

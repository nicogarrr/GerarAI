"""Cerebro: Public Deals (merger-arb cash US) como tool estructurada.

Auditoria A24-4 (2026-12-12, deploy 267d3090): el backend de Public Deals
(``public_deals.py``, tabla ``public_deals``, API tras
``PUBLIC_DEALS_ENABLED`` apagado) no tenia ningun lector en el Cerebro:
0 referencias en brain_*/chat/expertos. Un deal es dato estructurado con
cita al filing, no corpus: aqui se lee ``list_deals`` (solo completos y
anunciados, spread contra cierre oficial guardado) y se responde
determinista, sin LLM y sin red.

Tras el mismo flag apagado: con ``PUBLIC_DEALS_ENABLED`` sin encender la
tool devuelve None y el chat se comporta byte a byte como hoy. Encenderlo
es decision del dueno. Sin deals completos, abstencion declarada; nunca
se inventa spread, probabilidad ni fecha de cierre.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import Company
from app.schemas import ChatResponse
from app.services import public_deals as svc

_ASKS_RE = re.compile(
    r"(?i)public\s+deals|merger[-\s]?arb|arbitraje\s+de\s+(?:fusion|fusión)"
    r"|deals?\s+de\s+(?:fusion|fusión)|fusion\s+en\s+efectivo"
    r"|opa\s+en\s+efectivo|spread\s+del\s+deal"
)
_CONCEPT_RE = re.compile(
    r"(?i)qu[eé]\s+(?:es|significa)\s+(?:el\s+|un\s+)?(?:merger|arbitraje)"
    r"|what\s+is\s+merger"
)


def asks_public_deals(question: str) -> bool:
    text = (question or "").strip()
    return bool(text and _ASKS_RE.search(text) and not _CONCEPT_RE.search(text))


def _es(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "N/D"
    return f"{value:,.2f}".replace(",", "\0").replace(".", ",").replace("\0", ".") + suffix


def _deal_line(deal: dict[str, Any]) -> str:
    math = deal.get("math") or {}
    current = deal.get("current_price") or {}
    conds = ", ".join(
        f"{c.get('kind')}: {c.get('status')}" for c in deal.get("conditions") or []
    ) or "sin condiciones declaradas en el filing"
    return (
        f"- **{deal.get('target_ticker') or deal.get('target_name')}**: "
        f"{_es(deal.get('cash_price'))} {deal.get('currency')} en efectivo"
        f" (comprador: {deal.get('buyer_name') or 'N/D'}; anunciado "
        f"{deal.get('announced_on') or 'N/D'}). Cierre guardado "
        f"{_es(current.get('price'))} a {current.get('as_of') or 'N/D'}; "
        f"spread bruto {_es(math.get('spread_gross_pct'), ' %')}"
        f", anualizado {_es(math.get('spread_annualized_pct'), ' %')}"
        f" (solo si hay fecha estimada declarada); si se rompe, "
        f"{_es(math.get('loss_if_broken_pct'), ' %')} contra el cierre "
        f"pre-anuncio declarado. Condiciones: {conds}. "
        f"Outside date: {deal.get('outside_date') or 'N/D'}."
    )


def answer_public_deals_question(
    db: Session, question: str, tenant: int, company: Company | None
) -> ChatResponse | None:
    """Respuesta determinista de deals, o None si no es su pregunta / flag off."""
    if not asks_public_deals(question):
        return None
    if not svc.public_deals_enabled():
        return None  # flag apagado: comportamiento identico al actual
    payload = svc.list_deals(db)
    deals = payload["deals"]
    if company is not None:
        deals = [d for d in deals if (d.get("target_ticker") or "").upper() == company.ticker.upper()]
    sources = []
    for deal in deals[:5]:
        for src in deal.get("sources") or []:
            if src.get("url"):
                sources.append({
                    "type": "sec_filing",
                    "id": src.get("accession"),
                    "title": f"{deal.get('target_ticker')}: {src.get('form')} del deal",
                    "url": src["url"],
                })
    if not deals:
        scope = f" para {company.ticker}" if company is not None else ""
        return ChatResponse(
            answer=(
                f"Sin deals en efectivo completos y anunciados{scope} en la "
                "tabla guardada: no doy ningún spread. Los incompletos se "
                "cuentan, no se sirven."
            ),
            sources=[], model="deterministic",
            prompt_version="brain-public-deals-v1", confidence=0,
            llm_trace={"path": "public_deals_empty", "provider_calls": 0, "generated": False},
        )
    lines = [
        f"**{len(deals)} deal(s) en efectivo anunciado(s)** con precio cash "
        "verificado en el filing (spread contra el cierre oficial guardado, "
        "no cotización en vivo).",
        "",
        "### Deals",
        *[_deal_line(d) for d in deals[:5]],
        "",
        "### Riesgos",
        "- Un deal anunciado puede no cerrar; la probabilidad implícita solo "
        "se muestra cuando el precio cae entre el pre-anuncio y el cash.",
        f"- {svc.DISCLAIMER}",
    ]
    return ChatResponse(
        answer="\n".join(lines), sources=sources, model="deterministic",
        prompt_version="brain-public-deals-v1", confidence=0,
        llm_trace={"path": "public_deals", "provider_calls": 0, "generated": False},
    )

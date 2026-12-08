"""Cerebro: catalizadores guardados de una compañía.

P8 del inventario de huecos. La tabla ``catalysts`` existe y se alimenta de
fuentes oficiales (calendario de resultados, fechas regulatorias, IR; ver
``app/services/official_catalysts.py``), pero el Cerebro no la leía:
«¿qué catalizadores tiene ASTS?» caía en el flujo general de empresa.

Reglas:
- Determinista sobre lo guardado, sin LLM: cada catalizador abierto sale
  con su título, tipo, fecha (N/D si no tiene) y materialidad sobre 10.
- Solo catalizadores ``open``; orden por fecha ascendente, los sin fecha al
  final; máximo ``_MAX_ROWS``.
- Sin filas guardadas se declara el hueco; nada se inventa.
- Routing acotado: la palabra «catalizador/catalyst» con compañía clara;
  preguntas de concepto («qué es un catalizador») y frases con dos
  compañías nombradas se dejan pasar (``None``).
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company
from app.models.entities import Catalyst
from app.schemas import ChatResponse
from app.services.brain_candles_tool import _companies_for_technical, _english

_MAX_ROWS = 5

_ASKS_CATALYSTS_RE = re.compile(r"(?i)\bcatalizador(?:es)?\b|\bcatalysts?\b")
# Pregunta de concepto: «qué es un catalizador» pide explicación.
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+es\s+(?:un[ao]?\s+)?catalizador\b"
    r"|\bwhat\s+is\s+(?:a\s+)?catalyst\b"
)


def _fmt_day(value, en: bool) -> str:
    if value is None:
        return "N/D"
    return value.isoformat() if en else value.strftime("%d/%m/%Y")


def _line(row: Catalyst, en: bool) -> str:
    title = (row.title or "").strip() or "N/D"
    kind = (row.catalyst_type or "").strip() or "N/D"
    day = _fmt_day(row.due_date, en)
    materiality = row.materiality_score
    if en:
        return f"- {title} ({kind}), due {day}, materiality {materiality}/10."
    return f"- {title} ({kind}), fecha {day}, materialidad {materiality}/10."


def answer_catalysts_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Catalizadores abiertos de la compañía nombrada, o ``None`` si no es su pregunta."""
    text = (question or "").strip()
    if not text:
        return None
    if not _ASKS_CATALYSTS_RE.search(text):
        return None
    if _CONCEPT_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    en = _english()

    rows = db.scalars(
        select(Catalyst)
        .where(
            *tenant_filters(db, Catalyst),
            Catalyst.company_id == company.id,
            Catalyst.status == "open",
        )
        .order_by(Catalyst.due_date.is_(None), Catalyst.due_date.asc())
        .limit(_MAX_ROWS)
    ).all()

    head = f"**{company.ticker} · {company.name}**"
    lines = [head]
    if rows:
        lines.append(
            "Open saved catalysts (title, type, date, materiality out of 10):"
            if en
            else "Catalizadores abiertos guardados (título, tipo, fecha, materialidad sobre 10):"
        )
        lines.extend(_line(row, en) for row in rows)
    else:
        lines.append(
            f"I have no open catalyst saved for {company.ticker} (gap declared; the saved data is fed by the official calendar - earnings, regulatory dates, IR - not the chat)."
            if en
            else f"No tengo ningún catalizador abierto guardado de {company.ticker} (hueco declarado; la ingesta es el calendario oficial - resultados, fechas regulatorias, IR - no el chat)."
        )

    return ChatResponse(
        answer="\n".join(lines),
        confidence=0.85 if rows else 0.2,
        insufficient_data=not rows,
        llm_trace={"path": "catalysts", "provider_calls": 0, "generated": False},
        sources=[
            {
                "kind": "catalysts",
                "company_id": company.id,
                "title": f"Catalizadores {company.ticker} (fuentes oficiales)",
            }
        ],
    )

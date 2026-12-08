"""Cerebro: presentaciones FCC guardadas de una compañía (fase 1: ECFS).

La tabla ``fcc_filings`` (migración 0163) guarda presentaciones públicas
ante la FCC leídas de la API oficial del ECFS, pero el Cerebro no la leía:
«¿qué filings de la FCC tiene ASTS?» caía en el flujo general.

Reglas:
- Determinista sobre lo guardado, sin LLM: cada fila sale con fecha, tipo
  traducido, expediente (docket) y enlace oficial al documento.
- Veracidad: una presentación NO es una aprobación. Solo una fila con
  ``is_decision`` (ORDER / DECISION / AUTHORIZATION) se presenta como
  decisión de la FCC; todo lo demás se etiqueta «presentación, no
  aprobación». Fecha ausente se declara como N/D.
- El estado de la fuente va en la propia respuesta (decisión explícita:
  fuera de data_health): fecha del último documento guardado y nota de que
  ICFS (aplicaciones de satélite) es fase 2 pendiente.
- Mapeo ticker -> filer explícito (``TICKER_FILER_MAP``): si el ticker no
  está mapeado, el hueco se declara y no se adivina el nombre legal.
- Top ``_MAX_ROWS`` por fecha descendente; sin filas, hueco declarado;
  nada se inventa.
- Routing acotado: «fcc» / «filings fcc» con compañía clara; preguntas de
  concepto y frases con dos compañías -> ``None``.
"""

from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company
from app.models.fcc_filing import FccFiling
from app.schemas import ChatResponse
from app.services.brain_candles_tool import _companies_for_technical, _english
from app.services.fcc_filings_ingest import TICKER_FILER_MAP

_MAX_ROWS = 5

_ASKS_FCC_RE = re.compile(r"(?i)\bfcc\b|\bfilings?\s+(?:de\s+la\s+|ante\s+la\s+)?fcc\b")
# Pregunta de concepto: «qué es la FCC / un filing».
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa)\s+(?:el|la|un[ao]?)?\s*(?:fcc|filing)\b"
    r"|\bwhat(?:'s|\s+is)\s+(?:the\s+|a\s+)?(?:fcc|filing)\b"
)


def _fmt_day(value, en: bool) -> str:
    if value is None:
        return "N/D"
    return value.date().isoformat() if en else value.strftime("%d/%m/%Y")


def _line(row: FccFiling, en: bool) -> str:
    day = _fmt_day(row.date_received, en)
    filing_type = (row.filing_type or "").strip() or "N/D"
    docket = (row.proceeding or "").strip()
    if row.is_decision:
        kind = "FCC decision" if en else "decisión de la FCC"
    else:
        kind = "filing, not a grant" if en else "presentación, no aprobación"
    tail = f" ({kind})"
    if docket:
        tail += (" — docket " if en else " — expediente ") + docket
    return f"- {day}: {filing_type}{tail}."


def answer_fcc_filings_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Presentaciones FCC de la compañía nombrada, o ``None`` si no es su pregunta."""
    text = (question or "").strip()
    if not text:
        return None
    if not _ASKS_FCC_RE.search(text):
        return None
    if _CONCEPT_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    en = _english()
    ticker = company.ticker

    head = f"**{ticker} · {company.name}**"
    lines = [head]
    sources: list[dict] = []

    filer_name = TICKER_FILER_MAP.get(ticker)
    if filer_name is None:
        lines.append(
            f"I don't have the legal filer name that {ticker} signs with at the FCC mapped (gap declared; I don't guess it). Ask to add it explicitly."
            if en
            else f"No tengo mapeado el nombre legal con el que {ticker} presenta ante la FCC (hueco declarado; no lo adivino). Puedes pedir añadirlo explícitamente."
        )
        return ChatResponse(
            answer="\n".join(lines),
            confidence=0.2,
            insufficient_data=True,
            llm_trace={"path": "fcc_filings", "provider_calls": 0, "generated": False},
            sources=sources,
        )

    rows = db.scalars(
        select(FccFiling)
        .where(*tenant_filters(db, FccFiling), FccFiling.ticker == ticker)
        .order_by(FccFiling.date_received.desc().nulls_last())
        .limit(_MAX_ROWS)
    ).all()

    if rows:
        lines.append(
            f"FCC filings of {filer_name} (ECFS, official):"
            if en
            else f"Presentaciones FCC de {filer_name} (ECFS, oficial):"
        )
        lines.extend(_line(row, en) for row in rows)
        latest = max((r.date_received for r in rows if r.date_received is not None), default=None)
        if latest is not None:
            lines.append(
                f"Latest document saved: {latest.date().isoformat()}."
                if en
                else f"Último documento guardado: {latest.strftime('%d/%m/%Y')}."
            )
        first_url = next((r.url for r in rows if r.url), None)
        if first_url:
            sources.append(
                {
                    "kind": "fcc_filings",
                    "company_id": company.id,
                    "title": f"Presentaciones FCC {ticker}",
                    "url": first_url,
                }
            )
    else:
        lines.append(
            f"I have no FCC filing saved for {ticker} (filer: {filer_name}) — gap declared; the data is loaded from the official ECFS API, not from the chat."
            if en
            else f"No tengo ninguna presentación FCC guardada de {ticker} (filer: {filer_name}) — hueco declarado; la carga viene de la API oficial del ECFS, no del chat."
        )
        return ChatResponse(
            answer="\n".join(lines),
            confidence=0.2,
            insufficient_data=True,
            llm_trace={"path": "fcc_filings", "provider_calls": 0, "generated": False},
            sources=sources,
        )

    lines.append(
        "Satellite applications (ICFS) are a pending phase 2, not included here."
        if en
        else "Las aplicaciones de satélite (ICFS) son una fase 2 pendiente; no están incluidas aquí."
    )

    total = db.scalar(
        select(func.count(FccFiling.id)).where(*tenant_filters(db, FccFiling), FccFiling.ticker == ticker)
    )
    return ChatResponse(
        answer="\n".join(lines),
        confidence=0.85,
        insufficient_data=False,
        llm_trace={
            "path": "fcc_filings",
            "provider_calls": 0,
            "generated": False,
            "stored_filings": int(total or 0),
        },
        sources=sources,
    )

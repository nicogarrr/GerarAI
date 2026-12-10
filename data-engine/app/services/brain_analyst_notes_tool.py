"""Cerebro: notas de analistas guardadas de una compañía.

P9 del inventario de huecos. La tabla ``analyst_notes`` (migración 0130)
guarda notas de firmas con rating, precio objetivo, cita y verificación,
pero el Cerebro no la leía: «¿qué dicen los analistas de ASTS?» caía en el
flujo general.

Reglas:
- Determinista sobre lo guardado, sin LLM: cada nota sale con firma,
  analista (N/D si no consta), fecha, acción traducida, rating antes ->
  después y precio objetivo antes -> después con su divisa.
- La verificación se declara: ``fragmento`` se etiqueta como fragmento sin
  cita completa y ``rumor_no_verificado`` como rumor no verificado; nada se
  presenta como confirmado si no lo está.
- Top ``_MAX_ROWS`` por fecha de nota descendente; sin filas, hueco
  declarado; nada se inventa.
- Routing acotado: «analista(s)/analyst/precio objetivo» con compañía
  clara; preguntas de concepto y frases con dos compañías -> ``None``.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company
from app.models.analyst_note import AnalystNote
from app.schemas import ChatResponse
from app.services.brain_candles_tool import _companies_for_technical, _english

_MAX_ROWS = 5

_ASKS_NOTES_RE = re.compile(r"(?i)\banalistas?\b|\banalysts?\b|\bprecio\s+objetivo\b|\bprice\s+target\b")
# Las preguntas de CONSENSO son del tool de consenso (snapshot guardado de
# recomendaciones, en brain_data_tools): el tool de notas nunca debe
# contestarlas, ni siquiera con su hueco. «Consenso» y «recomendaciones de
# analistas» nombran los recuentos buy/hold/sell, no una nota de firma.
_CONSENSUS_GUARD_RE = re.compile(
    r"(?i)\bconsens[ou]\w*\b"
    r"|\brecomendaciones?\s+de\s+(?:los\s+)?analistas\b"
    r"|\banalyst\s+(?:consensus|recommendations?)\b"
)
# Pregunta de concepto: «qué es una nota de analista / un price target».
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa)\s+(?:el|la|un[ao]?)?\s*(?:nota\s+de\s+analista|precio\s+objetivo|price\s+target|analyst\s+note|rating)\b"
    r"|\bwhat(?:'s|\s+is)\s+(?:a\s+|an\s+)?(?:analyst\s+note|price\s+target|rating)\b"
)

_ACTION_ES = {
    "initiate": "inicia cobertura",
    "reiterate": "reitera",
    "upgrade": "sube",
    "downgrade": "baja",
    "maintain": "mantiene",
    "other": "actualiza",
}
_ACTION_EN = {
    "initiate": "initiates coverage",
    "reiterate": "reiterates",
    "upgrade": "upgrades",
    "downgrade": "downgrades",
    "maintain": "maintains",
    "other": "updates",
}
# Un rumor no es una acción de la firma: se nombra como afirmación.
_ACTION_NOUN_ES = {
    "initiate": "iniciación de cobertura",
    "reiterate": "reiteración",
    "upgrade": "subida",
    "downgrade": "bajada",
    "maintain": "mantenimiento",
    "other": "actualización",
}
_ACTION_NOUN_EN = {
    "initiate": "coverage initiation",
    "reiterate": "reiteration",
    "upgrade": "upgrade",
    "downgrade": "downgrade",
    "maintain": "maintain",
    "other": "update",
}


def _es_number(text: str) -> str:
    """«1,250.75» -> «1.250,75»: separadores de miles y decimales al español."""
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def _fmt_money(value, currency: str | None, en: bool) -> str:
    if value is None:
        return "N/D"
    text = f"{float(value):,.2f}".rstrip("0").rstrip(".")
    if not en:
        text = _es_number(text)
    if not currency:
        return f"{text} (currency N/D)" if en else f"{text} (divisa N/D)"
    return f"{text} {currency}"


def _fmt_day(value, en: bool) -> str:
    if value is None:
        return "N/D"
    return value.isoformat() if en else value.strftime("%d/%m/%Y")


def _verification_tag(note: AnalystNote, en: bool) -> str:
    # Los rumores se enmarcan en _line (etiqueta inline); aquí solo quedan
    # los fragmentos, que sí siguen el formato normal de la nota.
    if note.verification == "fragmento":
        return " [fragment, full quote not verified]" if en else " [fragmento, sin cita completa verificada]"
    return ""


def _line(note: AnalystNote, en: bool) -> str:
    firm = (note.firm or "").strip() or "N/D"
    analyst = (note.analyst or "").strip() or "N/D"
    day = _fmt_day(note.note_date, en)
    rating_old = note.rating_old or "N/D"
    rating_new = note.rating_new or "N/D"
    pt_old = _fmt_money(note.pt_old, note.currency, en)
    pt_new = _fmt_money(note.pt_new, note.currency, en)
    if note.verification == "rumor_no_verificado":
        noun = (_ACTION_NOUN_EN if en else _ACTION_NOUN_ES).get(note.action, note.action)
        if en:
            return (
                f"- {day}: [unverified rumour] claim attributed to {firm} ({analyst}), "
                f"unconfirmed: {noun} of rating {rating_old} -> {rating_new}, "
                f"price target {pt_old} -> {pt_new}."
            )
        return (
            f"- {day}: [rumor no verificado] afirmación atribuida a {firm} ({analyst}), "
            f"sin confirmar: {noun} de rating {rating_old} -> {rating_new}, "
            f"precio objetivo {pt_old} -> {pt_new}."
        )
    action = (_ACTION_EN if en else _ACTION_ES).get(note.action, note.action)
    tag = _verification_tag(note, en)
    if en:
        return (
            f"- {day}: {firm} ({analyst}) {action}: rating {rating_old} -> {rating_new}, "
            f"price target {pt_old} -> {pt_new}.{tag}"
        )
    return (
        f"- {day}: {firm} ({analyst}) {action}: rating {rating_old} -> {rating_new}, "
        f"precio objetivo {pt_old} -> {pt_new}.{tag}"
    )


def answer_analyst_notes_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Notas de analistas de la compañía nombrada, o ``None`` si no es su pregunta."""
    text = (question or "").strip()
    if not text:
        return None
    if not _ASKS_NOTES_RE.search(text):
        return None
    if _CONCEPT_RE.search(text):
        return None
    if _CONSENSUS_GUARD_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    en = _english()

    rows = db.scalars(
        select(AnalystNote)
        .where(*tenant_filters(db, AnalystNote), AnalystNote.ticker == company.ticker)
        .order_by(AnalystNote.note_date.desc().nulls_last())
        .limit(_MAX_ROWS)
    ).all()

    head = f"**{company.ticker} · {company.name}**"
    lines = [head]
    sources: list[dict] = []
    if rows:
        lines.append("Recorded analyst notes:" if en else "Notas de analistas registradas:")
        lines.extend(_line(row, en) for row in rows)
        first_url = next((r.source_url for r in rows if r.source_url), None)
        if first_url:
            sources.append(
                {
                    "kind": "analyst_notes",
                    "company_id": company.id,
                    "title": f"Notas de analistas {company.ticker}",
                    "url": first_url,
                }
            )
    else:
        lines.append(
            f"I have no analyst note saved for {company.ticker} (gap declared; notes are loaded from published sources, not the chat)."
            if en
            else f"No tengo ninguna nota de analista guardada de {company.ticker} (hueco declarado; la ingesta viene de las notas publicadas, no del chat)."
        )

    return ChatResponse(
        answer="\n".join(lines),
        confidence=0.85 if rows else 0.2,
        insufficient_data=not rows,
        llm_trace={"path": "analyst_notes", "provider_calls": 0, "generated": False},
        sources=sources,
    )

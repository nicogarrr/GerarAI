"""Herramienta de promesas del Cerebro: lo que la directiva dijo y cómo quedó.

Responde «¿qué promesas ha hecho el CEO de ASTS?», «¿cumplió la directiva lo
que dijo?», «¿qué guidance dio?» con las filas guardadas de
``ManagementPromise`` (registradas desde las claims de las calls y
reconciliadas contra los hechos financieros), la misma fuente del panel de
credibilidad de la directiva.

Veracidad:

- Composición determinista (sin LLM ni llamadas a proveedores): cada
  promesa se cita con su fecha, su periodo prometido y su estado
  (cumplida/parcial/no cumplida/abierta), con objetivo y valor real cuando
  existen. La puntuación sigue el método del panel: cumplida=1, parcial=0.5,
  no cumplida=0 sobre las ya resueltas.
- Cada hueco se declara: si no hay promesas registradas del valor, la
  respuesta dice que no hay y de dónde saldrán (claims de las calls); una
  promesa abierta se dice pendiente de verificar, nunca cumplida.
- Fail-closed: si la pregunta no es de promesas/guidance/credibilidad, es
  de concepto («¿qué es la guidance?») o no nombra exactamente una
  compañía del catálogo (ni hay una en la página), devuelve ``None`` y la
  pregunta sigue su ruta normal. Nunca se adivina la empresa.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.models import Company, ManagementPromise
from app.schemas import ChatResponse
from app.services.brain_data_tools import _date_en, _number, _source
from app.services.brain_technical_tools import _companies_for_technical
from app.services.display_es import fecha_es as _fecha_es

# Términos inequívocos de promesas de la directiva.
_PROMISES_CLEAR_RE = re.compile(
    r"(?i)\b(?:promesas?|prometi\w+|"
    r"credibilidad\s+de[l]?\s+(?:la\s+)?(?:directiva|ceo|management|equipo)|"
    r"cumpli\w*(?:\s+\w+){0,5}\s+lo\s+que\s+dijo|"
    r"promises?|management\s+credibility)\b"
)
# «Compromisos», «guidance» y «pledges» solo enrutan con contexto de
# directiva: los compromisos de deuda o de capex, la guidance suelta y los
# climate pledges no son promesas de la directiva registradas aquí.
_PROMISES_CONTEXT_RE = re.compile(r"(?i)\b(?:compromisos?|guidance|pledges?)\b")
_MANAGEMENT_CONTEXT_RE = re.compile(
    r"(?i)\b(?:directiva|ceo|cfo|management|consejo|dijo|dio\w*|dieron|prometi\w+|anunci\w+)\b"
)
# Dominios que nunca son promesas de la directiva, aunque digan «promesa».
_NON_MANAGEMENT_RE = re.compile(r"(?i)\b(?:electoral(?:es)?|pol[ií]tic\w+|clima\w*|climate)\b")
# «¿Qué es la guidance?» es de concepto: la explica la ruta general. La
# guarda exige el nombre del concepto tras «qué es»: «qué es lo que
# prometió el CEO» es una pregunta de promesas, no de concepto.
_CONCEPT_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+es|qu[eé]\s+significa|what\s+is|what's|"
    r"what\s+does\s+\w+\s+mean|significa|meaning\s+of|c[oó]mo\s+se\s+calcula)"
    r"\s+(?:una?\s+|la\s+|el\s+|los\s+|las\s+)?(?:guidance|promesa\w*|compromiso\w*|pledge\w*)\b"
)


def _is_promises_ask(text: str) -> bool:
    if _PROMISES_CLEAR_RE.search(text):
        return True
    return bool(_PROMISES_CONTEXT_RE.search(text)) and bool(_MANAGEMENT_CONTEXT_RE.search(text))


_STATUS_LABEL = {
    "met": ("cumplida", "met"),
    "partial": ("parcialmente cumplida", "partially met"),
    "missed": ("no cumplida", "missed"),
    "open": ("abierta, pendiente de verificar", "open, pending verification"),
}
# Límite de promesas citadas en el chat: el panel web lleva el detalle
# completo; aquí basta la foto con las más recientes.
_MAX_PROMISE_LINES = 10


def _fmt_target(value, unit: str | None, english: bool) -> str:
    num = f"{float(value):,.2f}" if english else _number(value)
    return f"{num} {unit}".strip()


def _promise_line(row: ManagementPromise, english: bool) -> str:
    day = _date_en(row.promise_date) if english else _fecha_es(row.promise_date)
    status_es, status_en = _STATUS_LABEL.get(row.status, (row.status, row.status))
    status = status_en if english else status_es
    if english:
        line = f"- {day}: «{row.promise}» (period: {row.expected_period}) — {status}."
    else:
        line = f"- {day}: «{row.promise}» (periodo {row.expected_period}) — {status}."
    facts: list[str] = []
    if row.target_value is not None:
        facts.append(
            ("target" if english else "objetivo") + f" {_fmt_target(row.target_value, row.unit, english)}"
        )
    if row.actual_value is not None:
        facts.append(
            ("actual" if english else "real") + f" {_fmt_target(row.actual_value, row.unit, english)}"
        )
    if facts:
        line += " " + ("; ".join(facts)) + "."
    return line


def answer_promises_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Promesas de la directiva de UNA compañía, o None si la pregunta no es de eso.

    ``None`` = esta herramienta no se hace cargo: la pregunta no pide
    promesas/guidance/credibilidad, es de concepto, o no resuelve
    exactamente una compañía (ni hay una en la página). La ruta normal
    responde después; nunca se adivina la empresa.
    """
    text = (question or "").strip()
    if not text or not _is_promises_ask(text) or _CONCEPT_RE.search(text) or _NON_MANAGEMENT_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    english = _english()
    stmt = select(ManagementPromise).where(ManagementPromise.company_id == company.id)
    # Predicado explícito además del criteria global de database.py: la
    # promesa de un tenant nunca se lee con la sesión de otro.
    tenant = db.info.get("tenant_id")
    if tenant is not None:
        stmt = stmt.where(ManagementPromise.tenant_id == tenant)
    rows = list(
        db.scalars(stmt.order_by(ManagementPromise.promise_date.desc(), ManagementPromise.id.desc())).all()
    )
    if not rows:
        if english:
            answer = (
                f"**{company.ticker} · {company.name}**: I have no management promises registered for this "
                "company yet. They are recorded from earnings-call claims and later reconciled against the "
                "filed financial facts; as soon as a call with claims is processed, they will show up here "
                "with date and status. I won't invent any."
            )
        else:
            answer = (
                f"**{company.ticker} · {company.name}**: todavía no tengo promesas de la directiva "
                "registradas de este valor. Se registran desde las afirmaciones de las presentaciones de "
                "resultados y después se reconcilian contra los hechos financieros presentados; en cuanto "
                "se procese una call con afirmaciones, aparecerán aquí con fecha y estado. No voy a "
                "inventarlas."
            )
        return ChatResponse(
            answer=answer,
            sources=[],
            model="deterministic",
            prompt_version="brain-promises-v1",
            confidence=0.85,
            insufficient_data=True,
            llm_trace={"path": "promises", "provider_calls": 0, "generated": False},
        )
    resolved = [row for row in rows if row.status in {"met", "partial", "missed"}]
    counts = {
        status: sum(row.status == status for row in rows) for status in ("open", "met", "partial", "missed")
    }
    if english:
        counts_label = (
            f"{counts['met']} met, {counts['partial']} partially met, "
            f"{counts['missed']} missed, {counts['open']} open"
        )
    else:
        counts_label = (
            f"{counts['met']} cumplidas, {counts['partial']} parcialmente cumplidas, "
            f"{counts['missed']} no cumplidas, {counts['open']} abiertas"
        )
    header = (
        f"**{company.ticker} · {company.name}**: {len(rows)} registered management promises ({counts_label})."
        if english
        else f"**{company.ticker} · {company.name}**: {len(rows)} promesas de la directiva registradas ({counts_label})."
    )
    lines = [header]
    if resolved:
        score = sum(
            1 if row.status == "met" else 0.5 if row.status == "partial" else 0 for row in resolved
        ) / len(resolved)
        score_label = f"{score * 100:.0f}%"
        lines.append(
            f"Track record on the {len(resolved)} resolved ones: {score_label} "
            "(met = 1, partial = 0.5, missed = 0)."
            if english
            else f"Track record sobre las {len(resolved)} ya resueltas: {score_label} "
            "(cumplida = 1, parcial = 0.5, no cumplida = 0)."
        )
    elif counts["open"]:
        lines.append(
            "None is resolved yet: all are open, pending verification against the filed facts."
            if english
            else "Ninguna está resuelta todavía: todas siguen abiertas, pendientes de verificar contra los hechos presentados."
        )
    lines.extend(_promise_line(row, english) for row in rows[:_MAX_PROMISE_LINES])
    if len(rows) > _MAX_PROMISE_LINES:
        lines.append(
            f"…and {len(rows) - _MAX_PROMISE_LINES} more on the company page."
            if english
            else f"…y {len(rows) - _MAX_PROMISE_LINES} más en la ficha del valor."
        )
    lines.append(
        "These are the promises stored from earnings-call claims, reconciled against filed facts; "
        "it is not investment advice."
        if english
        else "Son las promesas guardadas desde las afirmaciones de las calls, reconciliadas contra los "
        "hechos presentados; no es una recomendación de inversión."
    )
    sources = [
        _source(
            "management_promises",
            company.id,
            f"Management promises {company.ticker} ({len(rows)})"
            if english
            else f"Promesas de la directiva {company.ticker} ({len(rows)})",
            f"/research/{company.ticker}?view=financials",
        )
    ]
    return ChatResponse(
        answer="\n\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-promises-v1",
        confidence=0.85,
        llm_trace={"path": "promises", "provider_calls": 0, "generated": False},
    )

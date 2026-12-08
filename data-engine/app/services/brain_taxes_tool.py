"""Cerebro: informe de renta guardado (/taxes) respondido en el chat.

La suite tax_* calcula y persiste el informe IRPF del ejercicio
(``tax_reports``, uno por tenant y año), pero el Cerebro no la leía:
«¿cómo va mi renta 2025?» caía en el flujo general.

Reglas:
- Determinista sobre el informe GUARDADO, sin LLM y sin recalcular cifras
  en el chat: dividendos, retenciones, ganancia realizada y base neta del
  resumen persistido, con su divisa y fecha de generación.
- Si la huella de los datos actuales no coincide con la guardada, el
  informe se declara DESACTUALIZADO (no se borra ni se reescribe aquí: la
  regeneración es camino POST de /taxes).
- Cifra ausente (p. ej. base neta no calculable por FX incompleto) = N/D;
  nunca un 0 inventado. Si el informe exige revisión manual, se dice.
- Estimado siempre: no es la declaración presentada.
- Routing acotado: «renta/irpf/impuestos/taxes/casilla/modelo 720»; año
  explícito se honra y su hueco se declara; preguntas de concepto («qué es
  el IRPF») -> ``None``.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import TaxReport
from app.schemas import ChatResponse
from app.services.brain_candles_tool import _english
from app.services.tax_report_fingerprint import data_fingerprint, fingerprint_digest

_ASKS_TAX_RE = re.compile(
    r"(?i)\brenta\b|\birpf\b|\bimpuestos?\b|\btaxes?\b|\btax\s+(?:report|return)\b"
    r"|\bcasillas?\b|\bmodelo\s+720\b|\bdeclaraci[oó]n\s+de\s+(?:la\s+)?renta\b"
)
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa)\s+(?:el|la|un[ao]?)?\s*(?:irpf|modelo\s+720|casilla)\b"
    r"|\bwhat(?:'s|\s+is)\s+(?:the\s+|a\s+)?(?:irpf|modelo\s+720)\b"
)
_YEAR_RE = re.compile(r"\b(20\d\d)\b")


def _fmt_money(value, currency: str | None, en: bool) -> str:
    if value is None:
        return "N/D"
    text = f"{float(value):,.2f}".rstrip("0").rstrip(".")
    if not currency:
        return f"{text} (currency N/D)" if en else f"{text} (divisa N/D)"
    return f"{text} {currency}"


def _is_stale(db: Session, report: TaxReport) -> bool:
    current = data_fingerprint(db, report.fiscal_year)
    return fingerprint_digest(report.data_fingerprint) != fingerprint_digest(current)


def answer_taxes_question(db: Session, question: str) -> ChatResponse | None:
    """Resumen del informe de renta guardado, o ``None`` si no es su pregunta."""
    text = (question or "").strip()
    if not text:
        return None
    if not _ASKS_TAX_RE.search(text):
        return None
    if _CONCEPT_RE.search(text):
        return None
    en = _english()

    year_match = _YEAR_RE.search(text)
    named_year = int(year_match.group(1)) if year_match else None

    if named_year is not None:
        report = db.scalar(
            select(TaxReport).where(*tenant_filters(db, TaxReport), TaxReport.fiscal_year == named_year)
        )
    else:
        report = db.scalar(
            select(TaxReport)
            .where(*tenant_filters(db, TaxReport))
            .order_by(TaxReport.fiscal_year.desc())
            .limit(1)
        )

    if report is None:
        if named_year is not None:
            msg = (
                f"I have no saved tax report for {named_year} (gap declared; the report is generated from /taxes, not from the chat)."
                if en
                else f"No tengo informe de renta guardado de {named_year} (hueco declarado; el informe se genera desde /taxes, no desde el chat)."
            )
        else:
            msg = (
                "I have no saved tax report yet (gap declared; generate it from /taxes first)."
                if en
                else "No tengo ningún informe de renta guardado todavía (hueco declarado; genéralo primero desde /taxes)."
            )
        return ChatResponse(
            answer=msg,
            confidence=0.2,
            insufficient_data=True,
            llm_trace={"path": "taxes", "provider_calls": 0, "generated": False},
            sources=[],
        )

    summary = report.summary or {}
    currency = summary.get("base_currency") or report.base_currency
    generated = report.generated_at
    day = (
        generated.date().isoformat()
        if (en and generated)
        else (generated.strftime("%d/%m/%Y") if generated else "N/D")
    )
    stale = _is_stale(db, report)

    head = f"**Renta {report.fiscal_year}**" if not en else f"**Tax report {report.fiscal_year}**"
    lines = [head]
    if stale:
        lines.append(
            "The saved report is OUTDATED: you changed operations/cash/dividends after generating it. Regenerate it from /taxes."
            if en
            else "El informe guardado está DESACTUALIZADO: cambiaron operaciones, caja o dividendos después de generarlo. Regenéralo desde /taxes."
        )
    dividends = _fmt_money(summary.get("total_dividends_base"), currency, en)
    withholding = _fmt_money(summary.get("total_withholding_base"), currency, en)
    gain = _fmt_money(summary.get("total_realized_gain_base"), currency, en)
    base = _fmt_money(summary.get("net_taxable_base"), currency, en)
    if en:
        lines.append(
            f"Saved report (generated {day}): gross dividends {dividends}, withholdings {withholding}, "
            f"realized gain {gain}, estimated net taxable base {base}."
        )
    else:
        lines.append(
            f"Informe guardado (generado el {day}): dividendos brutos {dividends}, retenciones {withholding}, "
            f"ganancia realizada {gain}, base neta estimada {base}."
        )
    if summary.get("manual_review"):
        lines.append(
            "The report flags items that require manual review."
            if en
            else "El informe marca partidas que requieren revisión manual."
        )
    lines.append(
        "Estimate from your recorded operations; it is not a filed return."
        if en
        else "Estimación sobre tus operaciones registradas; no es la declaración presentada."
    )
    return ChatResponse(
        answer="\n".join(lines),
        confidence=0.85,
        insufficient_data=False,
        llm_trace={"path": "taxes", "provider_calls": 0, "generated": False},
        sources=[
            {
                "kind": "tax_report",
                "title": f"Renta {report.fiscal_year}",
                "url": "/taxes",
            }
        ],
    )

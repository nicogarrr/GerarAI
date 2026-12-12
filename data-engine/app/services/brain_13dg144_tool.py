"""Cerebro: 13D/G (titulares >5 %) y Form 144 (ventas propuestas) guardados.

P7 del inventario de huecos. Las tablas existen y se alimentan de la SEC
(y de la CNMV para participaciones significativas, misma tabla 13D/G), pero
el Cerebro no las leía: «¿quién ha cruzado el 5% en ASTS?» o «¿hay ventas
planificadas de insiders?» caían a la ruta general. Esta herramienta las
responde solo con lo guardado, sin modelo.

Veracidad ("avisar en vez de ocultar"):

- Un 13D/G muestra titulares >5 % TAL COMO se declaró a la SEC/CNMV: cada
  cifra es la del filing, con su fecha; un campo no leído sale N/D y una
  enmienda se marca como enmienda (nunca reescribe el filing original).
- Un Form 144 es un AVISO de venta PROPUESTA, no una venta ejecutada: la
  respuesta lo dice siempre y la fecha aproximada se atribuye al filer.
- Sin filas guardadas se declara el hueco; nada se inventa.
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.core.tenancy import tenant_filters
from app.models import Company, Schedule13DGFiling
from app.models.entities import Form144Notice
from app.schemas import ChatResponse
from app.services.brain_data_tools import _number, _source
from app.services.cnmv_ps_positions import cnmv_ps_positions
from app.services.brain_technical_tools import _companies_for_technical

_MAX_ROWS = 5  # últimos filings mostrados por sección

# 13D/13G y «cruzado el 5 %»: el 5 % solo enruta con cruzar/superar o con
# «participación/titular significativo» («un 5 % de rentabilidad» no entra).
_ASKS_13DG_RE = re.compile(
    r"(?i)\b(?:13\s*-?\s*[dg](?:\s*/\s*a)?|schedule\s+13\s*-?\s*[dg]|sc\s+13\s*-?\s*[dg]|"
    r"(?:cruzad\w+|superad\w+|rebasa\w+)\s+(?:el\s+)?5\s*%|"
    r"(?:cross\w*|above|over|exceed\w*)\s+(?:the\s+)?5\s*%|5\s*%\s+(?:stake|holders?)|"
    r"participaci[oó]n(?:es)?\s+significativas?|titular(?:es)?\s+significativos?)(?![\w])"
)
# Form 144: aviso de venta propuesta de un insider (Rule 144).
_ASKS_144_RE = re.compile(
    r"(?i)\b(?:form(?:ulario)?\s+144|rule\s+144|regla\s+144|"
    r"ventas?\s+planificadas?\s+de\s+insiders?|"
    r"venta\s+propuesta\s+de\s+(?:un\s+)?insider|aviso\s+de\s+venta\s+de\s+(?:un\s+)?insider)\b"
)
# Pregunta de concepto: «qué es un 13D / un Form 144» pide explicación.
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+(?:es|significa)\s+(?:el|la|lo|un[ao]?)?\s*(?:13\s*-?\s*[dg]|form(?:ulario)?\s+144|"
    r"schedule\s+13|rule\s+144|participaci[oó]n\s+significativa)\b"
    r"|\bwhat(?:'s|\s+is)\s+(?:a\s+)?(?:13\s*-?\s*[dg]|form\s+144|rule\s+144)\b"
)


def _fmt_num(value: float | None, en: bool) -> str:
    """Acciones e importes: enteros sin decimales; no enteros con _number."""
    if value is None:
        return "N/D"
    if float(value).is_integer():
        text = f"{int(value):,}"
        return text if en else text.replace(",", ".")
    return _number(value)


def _fmt_pct(value: float | None, en: bool) -> str:
    if value is None:
        return "N/D"
    text = f"{value:.2f}"
    return f"{text} %" if en else f"{text.replace('.', ',')} %"


def _dg_line(row: Schedule13DGFiling, en: bool) -> str:
    holder = row.holder_name or "N/D"
    date = row.filing_date or row.report_date or "N/D"
    amend = ""
    if row.is_amendment:
        amend = " (amendment)" if en else " (enmienda)"
    if en:
        return (
            f"- {holder}: {_fmt_pct(row.percent_of_class, en)} of the class, "
            f"{_fmt_num(row.aggregate_shares, en)} shares. {row.form}{amend}, filed {date}."
        )
    return (
        f"- {holder}: {_fmt_pct(row.percent_of_class, en)} de la clase, "
        f"{_fmt_num(row.aggregate_shares, en)} acciones. {row.form}{amend}, presentado el {date}."
    )


def _144_line(row: Form144Notice, en: bool) -> str:
    seller = row.seller_name or "N/D"
    rel = ", ".join(row.relationships or []) or "N/D"
    date = row.filing_date or "N/D"
    approx = row.approx_sale_date or "N/D"
    amend = ""
    if row.is_amendment:
        amend = " (144/A)"
    if en:
        return (
            f"- {seller} ({rel}): notice to sell {_fmt_num(row.shares_to_sell, en)} shares "
            f"({_fmt_num(row.aggregate_market_value, en)} USD), sale date stated by the filer: {approx}. "
            f"Filed {date}{amend}."
        )
    return (
        f"- {seller} ({rel}): aviso de venta de {_fmt_num(row.shares_to_sell, en)} acciones "
        f"({_fmt_num(row.aggregate_market_value, en)} USD), fecha declarada por el filer: {approx}. "
        f"Presentado el {date}{amend}."
    )


def answer_13dg144_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """13D/G y/o Form 144 de la compañía nombrada, o ``None`` si no es su pregunta."""
    text = (question or "").strip()
    if not text:
        return None
    wants_dg = bool(_ASKS_13DG_RE.search(text))
    wants_144 = bool(_ASKS_144_RE.search(text))
    if not (wants_dg or wants_144):
        return None
    if _CONCEPT_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    en = _english()

    head = f"**{company.ticker} · {company.name}**"
    lines = [head]
    sources: list[dict] = []

    if wants_dg:
        rows = db.scalars(
            select(Schedule13DGFiling)
            .where(
                *tenant_filters(db, Schedule13DGFiling), Schedule13DGFiling.issuer_ticker == company.ticker,
                # PS-ES (CNMV) no es un 13D/G: seccion propia tras flag.
                Schedule13DGFiling.form != "PS-ES",
            )
            .order_by(Schedule13DGFiling.filing_date.desc().nulls_last())
            .limit(_MAX_ROWS)
        ).all()
        if rows:
            lines.append(
                "Holders above 5% as filed (13D/G; amendments keep the original filing):"
                if en
                else "Titulares por encima del 5 % tal como se declaró (13D/G; las enmiendas no reescriben el filing original):"
            )
            lines.extend(_dg_line(row, en) for row in rows)
            first_url = next((r.source_url for r in rows if r.source_url), None)
            if first_url:
                sources.append(
                    _source(
                        "schedule_13dg",
                        company.id,
                        f"13D/G {company.ticker} (SEC/CNMV)",
                        first_url,
                    )
                )
        else:
            lines.append(
                f"I have no 13D/G saved for {company.ticker} (gap declared; the saved data is fed by the SEC/CNMV feed, not the chat)."
                if en
                else f"No tengo ningún 13D/G guardado de {company.ticker} (hueco declarado; la ingesta es el feed SEC/CNMV, no el chat)."
            )

    if wants_dg:
        ps = cnmv_ps_positions(db, company.ticker)
        if ps["status"] == "ok":
            lines.append(
                "CNMV significant holdings (official Spanish register; % declared, shares N/D):"
                if en else
                "Participaciones significativas CNMV (registro oficial; % declarado, acciones N/D):"
            )
            for holder in ps["holders"][:_MAX_ROWS]:
                lines.append(
                    f"- {holder['holder_name']}: {_fmt_pct(holder['pct_total'], en)}"
                    f" (registro {holder['registry_date'] or 'N/D'})"
                )
            first_url = next((h["source_url"] for h in ps["holders"] if h.get("source_url")), None)
            if first_url:
                sources.append(_source("cnmv_ps", company.id,
                                       f"CNMV PS {company.ticker}", first_url))

    if wants_144:
        rows = db.scalars(
            select(Form144Notice)
            .where(*tenant_filters(db, Form144Notice), Form144Notice.issuer_ticker == company.ticker)
            .order_by(Form144Notice.filing_date.desc().nulls_last())
            .limit(_MAX_ROWS)
        ).all()
        if rows:
            lines.append(
                "Form 144 notices — PROPOSED sales, not executed ones; they never add to insider sell totals:"
                if en
                else "Avisos Form 144: ventas PROPUESTAS, no ejecutadas; nunca suman a los totales de venta de insiders:"
            )
            lines.extend(_144_line(row, en) for row in rows)
            first_url = next((r.source_url for r in rows if r.source_url), None)
            if first_url:
                sources.append(
                    _source(
                        "form144",
                        company.id,
                        f"Form 144 {company.ticker} (SEC)",
                        first_url,
                    )
                )
        else:
            lines.append(
                f"I have no Form 144 saved for {company.ticker} (gap declared; no planned insider sale notice has been loaded)."
                if en
                else f"No tengo ningún Form 144 guardado de {company.ticker} (hueco declarado; no hay aviso de venta planificada ingerido)."
            )

    return ChatResponse(
        answer="\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-13dg144-v1",
        confidence=0,
        llm_trace={"path": "13dg144", "provider_calls": 0, "generated": False},
    )

"""Cerebro: contraste EDGAR/Yahoo de fundamentales, en el chat.

El contraste (#8317 pieza genérica + #8319 EDGAR vs Yahoo) marcaba
discrepancias ``en_revision`` en la ingesta/valoración, pero el chat no
podía decir «esta cifra está en revisión entre EDGAR y Yahoo». Aquí se lee
el contraste de lo ya guardado (``edgar_contrast.contrast_for_company``,
lectura pura sin red ni ingesta nueva; el testigo Yahoo sigue tras su flag
de grabación) y se responde determinista:

- manda siempre la cifra oficial EDGAR, con periodo, vintage (filed) y
  accession como cita; el testigo Yahoo se muestra como testigo no oficial
  con su vintage, nunca promediado ni sustituyendo a la oficial;
- ``confirmado`` / ``en_revision`` / ``sin_contraste`` / ``no_comparable``
  / ``sin_datos`` se declaran tal cual: sin testigo no se finge contraste.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.entities import Company
from app.schemas import ChatResponse

_ASKS_CONTRAST_RE = re.compile(
    r"(?i)contraste\s+(?:de\s+)?fuentes|discrepan\w*\s+(?:las\s+)?fuentes"
    r"|en\s+revisi[oó]n\s+(?:entre\s+)?(?:edgar|yahoo|fuentes)"
    r"|edgar[^.]{0,40}yahoo|yahoo[^.]{0,40}edgar"
    r"|coinciden\s+(?:las\s+)?fuentes|source\s+contrast|do\s+(?:the\s+)?sources\s+agree"
)

_METRIC_ES = {
    "revenue": "Ingresos",
    "operating_income": "Beneficio operativo",
    "net_income": "Beneficio neto",
    "total_debt": "Deuda total",
    "shares_diluted": "Acciones diluidas",
}
_STATUS_ES = {
    "confirmado": "confirmado por ambas fuentes",
    "en_revision": "EN REVISIÓN: las fuentes discrepan",
    "sin_contraste": "sin contraste (una sola fuente oficial)",
    "no_comparable": "no comparable",
    "una_sola_fuente_no_oficial": "solo testigo no oficial, sin cifra oficial",
    "sin_datos": "sin datos",
}


def asks_contrast(question: str) -> bool:
    return bool(_ASKS_CONTRAST_RE.search((question or "").strip()))


def _fmt(row: dict[str, Any] | None) -> str:
    if not row or row.get("value") is None:
        return "sin cifra"
    value = float(row["value"])
    text = f"{value:,.0f}".replace(",", "\0").replace(".", ",").replace("\0", ".")
    return f"{text} {row.get('unit') or ''}".strip()


def answer_contrast_question(
    db: Session, question: str, tenant: int, company: Company | None
) -> ChatResponse | None:
    if not asks_contrast(question) or company is None:
        return None
    from app.services.edgar_contrast import contrast_for_company

    # contrast_for_company filtra por el tenant de la sesión (tenant_filters).
    previous = db.info.get("tenant_id")
    db.info["tenant_id"] = tenant
    try:
        block = contrast_for_company(db, company)
    finally:
        if previous is None:
            db.info.pop("tenant_id", None)
        else:
            db.info["tenant_id"] = previous
    lines = [
        f"Contraste de fuentes de {company.ticker} "
        f"({block['source_official']} frente a {block['source_witness']}):"
    ]
    sources: list[dict] = []
    for metric, verdict in block["metrics"].items():
        label = _METRIC_ES.get(metric, metric)
        status = _STATUS_ES.get(verdict["status"], verdict["status"])
        chosen = verdict.get("chosen")
        witness = verdict.get("witness")
        parts = [f"- {label}: {status}."]
        if chosen:
            cite = f" [financial_fact:{chosen['fact_id']}]" if chosen.get("fact_id") else ""
            parts.append(
                f"Oficial EDGAR {_fmt(chosen)}, periodo {chosen.get('period')}"
                + (f", filed {chosen['filed']}" if chosen.get("filed") else "")
                + (f", accession {chosen['accession_number']}" if chosen.get("accession_number") else "")
                + f".{cite}"
            )
        if witness:
            parts.append(
                f"Testigo Yahoo {_fmt(witness)}, periodo {witness.get('period')}"
                + (f", recogido {str(witness['retrieved_at'])[:10]}" if witness.get("retrieved_at") else "")
                + "."
            )
        if verdict.get("diff_pct") is not None and verdict["status"] in ("confirmado", "en_revision"):
            diff = f"{verdict['diff_pct'] * 100:.1f}".replace(".", ",")
            parts.append(f"Diferencia {diff} % (tolerancia {verdict['tolerance'] * 100:g} %).")
        if verdict.get("note"):
            parts.append(str(verdict["note"]).capitalize() + ".")
        lines.append(" ".join(parts))
    if block["en_revision"]:
        lines.append(
            "Hay cifras en revisión: se muestra la oficial de EDGAR sin promediar "
            "ni sustituirla por Yahoo."
        )
    return ChatResponse(
        answer="\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-contrast-v1",
        confidence=0,
        llm_trace={"path": "source_contrast", "provider_calls": 0, "generated": False},
    )

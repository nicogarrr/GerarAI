"""Cerebro: participaciones significativas CNMV (PS-ES) con lector.

Auditoria A24-4 (2026-12-12, deploy 267d3090): ``cnmv_ps_ingestion``
ingeria a diario (scheduler ``cnmv_ps_daily`` 21:45) filas ``PS-ES`` en
``schedule_13dg_filings`` y NADIE las leia: ownership filtra
``FORMS_13DG``, noticias exige accession SEC y el grafo las excluye por
construccion. Productor sin consumidor, y ni siquiera estaba en el
registro anti-silos.

Aqui el Cerebro las lee determinista (sin LLM ni red): ultimo registro
por titular para la empresa, porcentaje total declarado (A+B) tal cual
lo declara la CNMV, fecha de registro y enlace al documento. Acciones
del titular y sole/shared son N/D por construccion de la fuente: nunca
se derivan del porcentaje.

Tras ``GERARAI_CNMV_PS_CEREBRO_ENABLED`` apagado por defecto: con el
flag sin encender devuelve None y el chat no cambia. Encenderlo es
decision del dueno.
"""
from __future__ import annotations

import os
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Company, Schedule13DGFiling
from app.schemas import ChatResponse

FLAG_ENV = "GERARAI_CNMV_PS_CEREBRO_ENABLED"
FORM = "PS-ES"
_TRUE = {"1", "true", "yes", "on"}

_ASKS_RE = re.compile(
    r"(?i)participaciones\s+significativas|accionistas?\s+significativos?"
    r"|qui[eé]n(?:es)?\s+(?:tiene|tienen|posee|poseen)\s+(?:m[aá]s\s+del|un|el)"
    r"|cnmv.*(?:participaci|accionista)|(?:participaci|accionista).*cnmv"
)


def cnmv_ps_cerebro_enabled(env: dict[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    return str(source.get(FLAG_ENV, "")).strip().lower() in _TRUE


def asks_cnmv_ps(question: str) -> bool:
    text = (question or "").strip()
    return bool(text and _ASKS_RE.search(text))


def cnmv_ps_context(db: Session, tenant: int, company: Company) -> dict[str, Any]:
    """Ultimo registro PS-ES por titular (solo lectura, por tenant)."""
    rows = db.scalars(
        select(Schedule13DGFiling)
        .where(
            Schedule13DGFiling.tenant_id == tenant,
            Schedule13DGFiling.form == FORM,
            Schedule13DGFiling.issuer_ticker == company.ticker.upper(),
        )
        .order_by(Schedule13DGFiling.id.desc())
    ).all()
    latest: dict[str, Schedule13DGFiling] = {}
    for row in rows:
        key = (row.holder_name or "").strip().upper()
        if key and key not in latest:
            latest[key] = row
    holders = []
    for row in sorted(latest.values(), key=lambda r: -(r.percent_of_class or 0)):
        detail = (row.holders or [{}])[0] if isinstance(row.holders, list) and row.holders else {}
        holders.append({
            "holder_name": row.holder_name,
            "pct_total": row.percent_of_class,
            "pct_direct": detail.get("pct_direct"),
            "pct_indirect": detail.get("pct_indirect"),
            "pct_instruments": detail.get("pct_instruments"),
            "registry_date": detail.get("registry_date") or row.filing_date,
            "document_url": detail.get("document_url") or row.source_url,
            "accession": row.accession_number,
        })
    return {"status": "ok" if holders else "sin_datos", "ticker": company.ticker, "holders": holders}


def _pct(value: Any) -> str:
    if value is None:
        return "N/D"
    try:
        return f"{float(value):,.2f}".replace(",", "\0").replace(".", ",").replace("\0", ".") + " %"
    except (TypeError, ValueError):
        return "N/D"


def answer_cnmv_ps_question(
    db: Session, question: str, tenant: int, company: Company | None
) -> ChatResponse | None:
    if not asks_cnmv_ps(question) or company is None:
        return None
    if not cnmv_ps_cerebro_enabled():
        return None  # flag apagado: comportamiento identico al actual
    ctx = cnmv_ps_context(db, tenant, company)
    if ctx["status"] == "sin_datos":
        return ChatResponse(
            answer=(f"{company.ticker}: sin participaciones significativas CNMV "
                    "guardadas para esta empresa; no doy ningún titular."),
            sources=[], model="deterministic", prompt_version="brain-cnmv-ps-v1",
            confidence=0,
            llm_trace={"path": "cnmv_ps_empty", "provider_calls": 0, "generated": False},
        )
    lines = [
        f"**{company.ticker}: {len(ctx['holders'])} titular(es) significativo(s)** "
        "según el registro oficial CNMV (último registro por titular).",
        "",
        "### Titulares",
    ]
    sources = []
    for h in ctx["holders"][:10]:
        lines.append(
            f"- **{h['holder_name']}**: {_pct(h['pct_total'])} total declarado "
            f"(directo {_pct(h['pct_direct'])}, indirecto {_pct(h['pct_indirect'])}, "
            f"instrumentos {_pct(h['pct_instruments'])}; registro {h['registry_date'] or 'N/D'})."
        )
        if h["document_url"]:
            sources.append({"type": "cnmv_ps", "id": h["accession"],
                            "title": f"CNMV PS {company.ticker}: {h['holder_name']}",
                            "url": h["document_url"]})
    lines += ["", "La CNMV declara porcentajes y fecha; acciones del titular: N/D, "
              "nunca derivadas del porcentaje. Investigación, no asesoramiento financiero."]
    return ChatResponse(
        answer="\n".join(lines), sources=sources, model="deterministic",
        prompt_version="brain-cnmv-ps-v1", confidence=0,
        llm_trace={"path": "cnmv_ps", "provider_calls": 0, "generated": False},
    )

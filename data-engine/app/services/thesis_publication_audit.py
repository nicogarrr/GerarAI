"""Auditor automático de la tesis contra cada publicación nueva.

``FilingThesisAuditService`` ya contrastaba la tesis activa contra el último
filing, pero solo cuando el usuario preguntaba algo composicional: una
publicación nueva podía contradecir la tesis y nadie se enteraba hasta
preguntar. Aquí se ejecuta en la ingesta del documento, 100 % determinista
(sin LLM: funciona también sin cuota), y solo avisa si hay hallazgos:

* claims contradichas/debilitadas, reglas de invalidación cruzadas,
  promesas incumplidas, tensiones con principios o cambio de guidance;
* el aviso lleva la cita exacta que el auditor ya verificó literalmente;
* identidad por (empresa, documento, versión de tesis): reingerir la misma
  publicación no duplica el aviso ni reabre uno cerrado; solo una
  publicación distinta crea un aviso nuevo;
* sin tesis activa o sin hallazgos no hay aviso (nada de ruido).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id
from app.models import Company, Document, ResearchAlert
from app.services.filing_thesis_audit import FilingThesisAuditService

logger = logging.getLogger(__name__)

ALERT_TYPE = "thesis_publication_audit"


def _fingerprint(company_id: int, document_id: int, thesis_version_id: int | None) -> str:
    return f"{ALERT_TYPE}:{company_id}:{document_id}:{thesis_version_id or 0}"


def run_publication_thesis_audit(
    db: Session, company: Company, document: Document
) -> ResearchAlert | None:
    """Audita la tesis contra ``document`` y crea el aviso si hay hallazgos.

    Devuelve el aviso creado, el ya existente para esa misma publicación, o
    ``None`` si no hay tenant, no hay tesis que auditar o no hay hallazgos.
    No hace commit: el caller (ingesta) confirma su transacción.
    """
    tenant = session_tenant_id(db)
    if tenant is None or document.company_id != company.id:
        return None
    verdict = FilingThesisAuditService().audit(db, company, document=document)
    if verdict.get("thesis_version_id") is None or verdict.get("status") == "SIN_DATOS":
        return None
    weakened: list[dict[str, Any]] = list(verdict.get("contradicted_or_weakened_claims") or [])
    tensions: list[dict[str, Any]] = list(verdict.get("principle_tensions") or [])
    guidance = verdict.get("guidance_delta") or {}
    guidance_changed = guidance.get("status") == "changed"
    if not weakened and not tensions and not guidance_changed:
        return None

    fingerprint = _fingerprint(company.id, document.id, verdict.get("thesis_version_id"))
    existing = db.scalar(
        select(ResearchAlert).where(
            ResearchAlert.tenant_id == tenant,
            ResearchAlert.fingerprint == fingerprint,
        )
    )
    if existing is not None:
        # Misma publicación reingerida: ni duplicado ni reapertura.
        return existing

    severity = (
        "high"
        if any(item.get("severity") == "high" for item in weakened)
        else "medium"
    )
    lines = [
        f"La publicación «{document.title}» se ha contrastado con tu tesis "
        f"v{verdict.get('thesis_version')} de {company.ticker}."
    ]
    for item in weakened[:5]:
        quote = item.get("verbatim_quote")
        lines.append(
            f"- {item.get('statement')}: {item.get('reason')}"
            + (f" Cita exacta: «{quote}»" if quote else "")
            + (f" [{item.get('citation')}]" if item.get("citation") else "")
        )
    for tension in tensions[:3]:
        lines.append(f"- Principio en tensión: {tension.get('tension_reason')}")
    if guidance_changed:
        lines.append("- La guidance del documento cambia respecto a la publicación anterior.")
    lines.append(
        "Decide si mantienes, actualizas o descartas la tesis; el auditor no "
        "la modifica por ti."
    )
    alert = ResearchAlert(
        tenant_id=tenant,
        company_id=company.id,
        severity=severity,
        status="open",
        alert_type=ALERT_TYPE,
        title=(
            f"{company.ticker}: la nueva publicación tensiona tu tesis "
            f"v{verdict.get('thesis_version')}"
        )[:300],
        message="\n".join(lines),
        fingerprint=fingerprint,
        channels=["in_app"],
        last_triggered_at=datetime.now(UTC),
        metadata_={
            "document_id": document.id,
            "thesis_version_id": verdict.get("thesis_version_id"),
            "thesis_version": verdict.get("thesis_version"),
            "weakened": weakened[:10],
            "principle_tensions": tensions[:10],
            "guidance_changed": guidance_changed,
            "confirmed_count": len(verdict.get("confirmed_claims") or []),
            "provenance_summary": verdict.get("provenance_summary"),
            "llm_enhanced": False,
        },
    )
    db.add(alert)
    db.flush()
    return alert

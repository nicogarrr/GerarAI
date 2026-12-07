"""Veracidad publicada, agregada y visible: cuantas tesis publicadas tienen
cero afirmaciones sin fuente.

Idea Tracking Alpha (Nico, 7-dic-2026, "0 datos inventados publicados" como
metrica estrella). El dato ya existe por version en SourceAudit
(unsupported_claims, weak_claims, source_coverage_score); aqui se agrega
sobre la ULTIMA version publicada de cada empresa del tenant, que es lo que
un usuario ve. Sin LLM, solo lectura de tablas.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import SourceAudit, ThesisVersion


def published_veracity_summary(db: Session) -> dict:
    """Agregado de veracidad de las tesis publicadas vigentes del tenant.

    Cada empresa cuenta una vez (su ultima version publicada) con su ultima
    auditoria; una publicada sin auditoria se cuenta aparte (unaudited),
    nunca se supone limpia.
    """
    ranked_versions = (
        select(
            ThesisVersion.id.label("id"),
            func.row_number()
            .over(
                partition_by=ThesisVersion.company_id,
                order_by=desc(ThesisVersion.version),
            )
            .label("r"),
        )
        .where(ThesisVersion.status == "published", *tenant_filters(db, ThesisVersion))
        .subquery()
    )
    version_ids = [
        row.id for row in db.execute(select(ranked_versions.c.id).where(ranked_versions.c.r == 1))
    ]
    if not version_ids:
        return {
            "published_theses": 0,
            "audited_theses": 0,
            "unaudited_theses": 0,
            "theses_zero_unsupported": 0,
            "unsupported_claims_total": 0,
            "weak_claims_total": 0,
            "coverage_mean": None,
            "as_of": datetime.now(UTC).isoformat(),
        }
    ranked_audits = (
        select(
            SourceAudit.id.label("id"),
            func.row_number()
            .over(
                partition_by=SourceAudit.thesis_version_id,
                order_by=(desc(SourceAudit.created_at), desc(SourceAudit.id)),
            )
            .label("r"),
        )
        .where(
            SourceAudit.thesis_version_id.in_(version_ids),
            *tenant_filters(db, SourceAudit),
        )
        .subquery()
    )
    audit_ids = [
        row.id for row in db.execute(select(ranked_audits.c.id).where(ranked_audits.c.r == 1))
    ]
    audits = (
        list(db.scalars(select(SourceAudit).where(SourceAudit.id.in_(audit_ids))))
        if audit_ids
        else []
    )
    coverages = [audit.source_coverage_score for audit in audits]
    return {
        "published_theses": len(version_ids),
        "audited_theses": len(audits),
        "unaudited_theses": len(version_ids) - len(audits),
        "theses_zero_unsupported": sum(1 for audit in audits if not audit.unsupported_claims),
        "unsupported_claims_total": sum(
            len(audit.unsupported_claims or []) for audit in audits
        ),
        "weak_claims_total": sum(len(audit.weak_claims or []) for audit in audits),
        "coverage_mean": (
            round(sum(coverages) / len(coverages), 1) if coverages else None
        ),
        "as_of": datetime.now(UTC).isoformat(),
    }

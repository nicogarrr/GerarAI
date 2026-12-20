"""Freeze cited evidence for a user-selected filing alert, never for an inferred match."""
from math import isfinite

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id
from app.models import Document, ResearchAlert, ThesisVersion
from app.services.filing_intelligence import official_document


def _id(value: object) -> bool:
    return type(value) is int and value > 0


def filing_evidence(db: Session, company_id: int, alert_id: int) -> dict:
    unavailable = ValueError("La alerta de tesis seleccionada no tiene evidencia de informe disponible.")
    tenant = session_tenant_id(db)
    if tenant is None:
        raise unavailable
    alert = db.scalar(select(ResearchAlert).where(
        ResearchAlert.id == alert_id,
        ResearchAlert.tenant_id == tenant,
        ResearchAlert.company_id == company_id,
        ResearchAlert.alert_type == "thesis_invalidation_filing",
    ))
    metadata = alert.metadata_ if alert and isinstance(alert.metadata_, dict) else {}
    source, rule = metadata.get("source"), metadata.get("thesis_rule")
    thesis_id = metadata.get("thesis_version_id")
    if not isinstance(source, dict) or not isinstance(rule, dict) or not _id(thesis_id):
        raise unavailable
    document_id = source.get("document_id")
    if not _id(document_id) or document_id != metadata.get("document_id") or rule.get("status") != "crossed":
        raise unavailable
    metric, operator = rule.get("metric"), rule.get("operator")
    threshold, observed = rule.get("threshold"), rule.get("observed")
    if (
        not isinstance(metric, str) or not metric
        or operator not in ("<", ">", "<=", ">=", "==", "!=")
        or not all(type(value) in (int, float) and -1e300 < value < 1e300 and isfinite(value) for value in (threshold, observed))
    ):
        raise unavailable
    document = db.scalar(select(Document).where(
        Document.id == document_id, Document.tenant_id == tenant, Document.company_id == company_id,
    ))
    thesis_version = db.scalar(select(ThesisVersion.version).where(
        ThesisVersion.id == thesis_id, ThesisVersion.tenant_id == tenant, ThesisVersion.company_id == company_id,
    ))
    if (
        thesis_version is None or document is None or not official_document(document)
        or document.source_url != source.get("url") or not document.checksum
        or document.checksum != source.get("checksum")
    ):
        raise unavailable
    return {
        "alert_id": alert_id,
        "document_id": document.id,
        "source_url": document.source_url,
        "checksum": document.checksum,
        "title": alert.title,
        "published_at": source["published_at"] if isinstance(source.get("published_at"), str) else None,
        "thesis_version_id": thesis_id,
        "thesis_version": thesis_version,
        "criterion": {"metric": metric, "operator": operator, "observed": observed, "threshold": threshold},
    }

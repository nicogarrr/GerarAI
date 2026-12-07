"""Nota de foso por segmento, solo cuando una claim lo nombra con extracto literal.

Fase 1 editorial: las claims NO tienen scope de segmento (no hay claim_scope
formal), asi que una nota por segmento SOLO existe cuando una evidencia
persistida lleva un ``quote`` (extracto literal) que nombra el segmento.
Mencionar el segmento en el statement de la claim NO basta: la nota cuelga
del extracto, que es lo que el lector puede verificar.

Los segmentos declarados se leen de los hechos por segmento del 10-K
(``FundamentalDriver`` con ``driver_key`` ``segment_*``). Un segmento sin
extracto que lo nombre aparece en ``segments_without_note``: se declara,
nunca se inventa una nota.

Solo lectura, tenant-scoped. Nada aqui puntua ni reevalua.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import (
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FundamentalDriver,
)

SEGMENT_NOTES_METHOD = "MOAT_SEGMENT_NOTES_V1"

SEGMENT_NOTES_BASIS = (
    "Nota por segmento SOLO cuando una evidencia persistida lleva un extracto "
    "literal (quote) que nombra el segmento; la mención en el statement no "
    "basta. Los segmentos sin extracto que los nombre se declaran en "
    "segments_without_note. As of = published_at de la fuente; sin fecha se "
    "declara."
)

NO_DATE_LABEL = "Sin fecha de publicación en la fuente."


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def segments_statement(db: Session, company: Company):
    """Segmentos declarados por el emisor (hechos segment_* del 10-K).

    Predicado de tenant EXPLICITO: defensa en profundidad sobre el loader
    criteria, igual que en moat_ranking / moat_durability.
    """
    return (
        select(func.distinct(FundamentalDriver.segment))
        .where(
            FundamentalDriver.company_id == company.id,
            FundamentalDriver.driver_key.like("segment\\_%", escape="\\"),
            FundamentalDriver.segment != "consolidated",
            *tenant_filters(db, FundamentalDriver),
        )
        .order_by(FundamentalDriver.segment)
    )


def mentions_statement(db: Session, company: Company, segment: str):
    """Evidencias con extracto literal que nombra el segmento (tenant activo)."""
    pattern = f"%{_escape_like(segment)}%"
    return (
        select(ClaimEvidence, Claim)
        .join(Claim, Claim.id == ClaimEvidence.claim_id)
        .where(
            Claim.company_id == company.id,
            ClaimEvidence.quote.isnot(None),
            ClaimEvidence.quote.ilike(pattern, escape="\\"),
            *tenant_filters(db, ClaimEvidence, Claim),
        )
    )


class MoatSegmentNotesService:
    def segment_notes(self, db: Session, company: Company) -> dict:
        segments = [row[0] for row in db.execute(segments_statement(db, company)).all()]
        notes = []
        without_note = []
        for segment in segments:
            rows = db.execute(mentions_statement(db, company, segment)).all()
            if not rows:
                without_note.append(segment)
                continue
            doc_ids = [ev.document_id for ev, _claim in rows if ev.document_id]
            documents = (
                {doc.id: doc for doc in db.scalars(select(Document).where(Document.id.in_(doc_ids)))}
                if doc_ids
                else {}
            )
            mentions = []
            for evidence, claim in rows:
                document = documents.get(evidence.document_id)
                mention = {
                    "claim_id": claim.id,
                    "statement": claim.statement,
                    "quote": evidence.quote,
                    "source_title": document.title if document else None,
                    "source_type": document.source_type if document else None,
                    "as_of": document.published_at.isoformat()
                    if document and document.published_at
                    else None,
                }
                if mention["as_of"] is None:
                    mention["as_of_note"] = NO_DATE_LABEL
                mentions.append(mention)
            notes.append({"segment": segment, "mentions": mentions})
        return {
            "method": SEGMENT_NOTES_METHOD,
            "basis": SEGMENT_NOTES_BASIS,
            "ticker": company.ticker,
            "segments": notes,
            "segments_without_note": without_note,
        }

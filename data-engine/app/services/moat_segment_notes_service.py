"""Nota de foso por segmento, solo cuando una claim lo nombra con extracto literal.

Fase 1 editorial: las claims NO tienen scope de segmento (no hay claim_scope
formal), asi que una nota por segmento SOLO existe cuando una evidencia
persistida lleva un ``quote`` (extracto literal) que nombra el segmento.
Mencionar el segmento en el statement de la claim NO basta: la nota cuelga
del extracto, que es lo que el lector puede verificar.

Solo entran claims VIVAS (la version vigente de la tesis y las sueltas sin
tesis, la regla de ``claim_scope.live_claims``): una claim de una version
superseded ya no genera nota.

El casado es de PALABRA COMPLETA: el SQL prefiltra con LIKE escapado y
Python verifica con limites de palabra ((?<!\\w)... (?!\\w), IGNORECASE),
para que el segmento "Other" no case con "Another" ni "US" con "business".

Los segmentos declarados se leen de los hechos por segmento del 10-K
(``FundamentalDriver`` con ``driver_key`` ``segment_*``), excluido
``consolidated``. Un segmento sin extracto que lo nombre aparece en
``segments_without_note``: se declara, nunca se inventa una nota.

Solo lectura, tenant-scoped, consultas agrupadas (sin N+1): 1 por segmentos,
1 por la version vigente, 1 por menciones y 1 por documentos, con un tope
fijo independiente del numero de segmentos. Nada aqui puntua ni reevalua.
"""

from __future__ import annotations

import re

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import (
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FundamentalDriver,
)
from app.services.claim_scope import latest_thesis_version

SEGMENT_NOTES_METHOD = "MOAT_SEGMENT_NOTES_V1"

SEGMENT_NOTES_BASIS = (
    "Nota por segmento SOLO cuando una evidencia persistida lleva un extracto "
    "literal (quote) que nombra el segmento con palabra completa; la mención "
    "en el statement no basta. Solo entran claims de la versión vigente de la "
    "tesis y las sueltas sin tesis (live_claims); las de versiones "
    "superseded no generan nota. Los segmentos sin extracto que los nombre se "
    "declaran en segments_without_note. As of = published_at de la fuente; "
    "sin fecha se declara."
)

NO_DATE_LABEL = "Sin fecha de publicación en la fuente."


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _segment_pattern(segment: str) -> re.Pattern:
    """Casado de palabra completa, sin distinción de mayúsculas.

    ``re.escape`` neutraliza la sintaxis regex del nombre y los límites
    ``(?<!\\w)`` / ``(?!\\w)`` evitan subcadenas: "Other" no casa "Another".
    """
    return re.compile(r"(?<!\w)" + re.escape(segment) + r"(?!\w)", re.IGNORECASE)


def segments_statement(db: Session, company: Company):
    """Segmentos declarados por el emisor (hechos segment_* del 10-K).

    Predicado de tenant EXPLICITO: defensa en profundidad sobre el loader
    criteria, igual que en moat_ranking / moat_durability. La barra del
    ``LIKE`` es exacta (escape): el ``_`` es literal, no comodín.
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


def mentions_statement(
    db: Session,
    company: Company,
    segments: list[str],
    *,
    thesis_version_id: int | None,
):
    """Evidencias con extracto literal, de claims VIVAS, en UNA consulta.

    Prefiltro SQL con LIKE escapado (OR acotado por segmento); el casado fino
    por palabra se verifica en Python. Version vigente = la regla de
    ``claim_scope.live_claims``: version actual o claims sin tesis.
    """
    if thesis_version_id is not None:
        live = or_(
            Claim.thesis_version_id.is_(None),
            Claim.thesis_version_id == thesis_version_id,
        )
    else:
        live = Claim.thesis_version_id.is_(None)
    quote_prefilter = or_(
        *[ClaimEvidence.quote.ilike(f"%{_escape_like(segment)}%", escape="\\") for segment in segments]
    )
    return (
        select(ClaimEvidence, Claim)
        .join(Claim, Claim.id == ClaimEvidence.claim_id)
        .where(
            Claim.company_id == company.id,
            ClaimEvidence.quote.isnot(None),
            quote_prefilter,
            live,
            *tenant_filters(db, ClaimEvidence, Claim),
        )
    )


def documents_statement(db: Session, document_ids: list[int]):
    """Los documentos de todas las menciones en UNA consulta (anti N+1)."""
    return select(Document).where(Document.id.in_(document_ids), *tenant_filters(db, Document))


class MoatSegmentNotesService:
    def segment_notes(self, db: Session, company: Company) -> dict:
        segments = [row[0] for row in db.execute(segments_statement(db, company)).all()]
        if not segments:
            return {
                "method": SEGMENT_NOTES_METHOD,
                "basis": SEGMENT_NOTES_BASIS,
                "ticker": company.ticker,
                "segments": [],
                "segments_without_note": [],
            }

        thesis = latest_thesis_version(db, company)
        thesis_version_id = thesis.id if thesis is not None else None
        rows = db.execute(
            mentions_statement(db, company, segments, thesis_version_id=thesis_version_id)
        ).all()

        patterns = {segment: _segment_pattern(segment) for segment in segments}
        mentions_by_segment: dict[str, list[tuple[ClaimEvidence, Claim]]] = {
            segment: [] for segment in segments
        }
        for evidence, claim in rows:
            quote = evidence.quote or ""
            for segment in segments:
                if patterns[segment].search(quote):
                    mentions_by_segment[segment].append((evidence, claim))

        doc_ids = sorted(
            {
                evidence.document_id
                for pairs in mentions_by_segment.values()
                for evidence, _claim in pairs
                if evidence.document_id
            }
        )
        documents = {doc.id: doc for doc in db.scalars(documents_statement(db, doc_ids))} if doc_ids else {}

        notes = []
        without_note = []
        for segment in segments:
            pairs = mentions_by_segment[segment]
            if not pairs:
                without_note.append(segment)
                continue
            mentions = []
            for evidence, claim in pairs:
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

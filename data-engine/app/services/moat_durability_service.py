"""Durabilidad y trayectoria del foso, claim por claim (solo lectura).

Para cada claim enlazada desde un ``MoatAssessment`` persistido (supporting o
contradicting), la ficha declara:

- por que aguanta: evidencia de apoyo (``SUPPORTING_RELATIONS``) con su tier y
  su fuente;
- por que estable (o no): ``trend`` y ``persistence`` LEIDOS de la valoracion
  persistida, nunca inventados (sin valoracion no hay trayectoria que contar);
- as of: ``documents.published_at`` de la fuente. Si la evidencia no tiene
  documento o el documento no tiene fecha, se declara "sin fecha" en vez de
  ocultarlo;
- riesgos: evidencia en contra (``CONTRADICTING_RELATIONS``: contradicts y
  supersedes), separada del apoyo. Una relacion que no es ni de apoyo ni de
  riesgo va a ``neutral_evidence``, declarada: nunca se cuela en el apoyo.

Nada aqui puntua ni reevalua: es una lectura trazable de lo persistido.
La frescura de la claim (``claims.last_reviewed_at``) es otro carril y no se
expone aqui.

Consultas con tope fijo (sin N+1): 1 por valoraciones, 1 por claims (IN), 1
por evidencia (IN sobre todas las claims), 1 por documentos (IN).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import Claim, ClaimEvidence, Company, Document, MoatAssessment
from app.valuation.moat_framework import CONTRADICTING_RELATIONS, SUPPORTING_RELATIONS

DURABILITY_METHOD = "MOAT_DURABILITY_V1"

NO_DATE_LABEL = "Sin fecha de publicación en la fuente."
NO_CLAIMS_NOTE = "Sin claims enlazadas en la valoración persistida de esta categoría."


def _evidence_card(evidence: ClaimEvidence, document: Document | None) -> dict:
    card = {
        "summary": evidence.summary,
        "source_tier": evidence.source_tier,
        "source_url": evidence.source_url,
        "source_title": document.title if document else None,
        "source_type": document.source_type if document else None,
        "as_of": document.published_at.isoformat() if document and document.published_at else None,
    }
    if card["as_of"] is None:
        card["as_of_note"] = NO_DATE_LABEL
    return card


def assessments_statement(db: Session, company: Company):
    """Valoraciones del tenant activo: predicado EXPLICITO (defensa en
    profundidad sobre el loader criteria, igual que en moat_ranking)."""
    return select(MoatAssessment).where(
        MoatAssessment.company_id == company.id,
        *tenant_filters(db, MoatAssessment),
    )


def claims_statement(db: Session, claim_ids: list[int]):
    return select(Claim).where(Claim.id.in_(claim_ids), *tenant_filters(db, Claim))


def evidence_statement(db: Session, claim_ids: list[int]):
    """Toda la evidencia de todas las claims en UNA consulta (anti N+1)."""
    return select(ClaimEvidence).where(
        ClaimEvidence.claim_id.in_(claim_ids), *tenant_filters(db, ClaimEvidence)
    )


def documents_statement(db: Session, document_ids: list[int]):
    return select(Document).where(Document.id.in_(document_ids), *tenant_filters(db, Document))


class MoatDurabilityService:
    def durability(self, db: Session, company: Company) -> dict:
        assessments = list(db.scalars(assessments_statement(db, company)))

        claim_ids = sorted(
            {
                claim_id
                for assessment in assessments
                for claim_id in (
                    list(assessment.supporting_claim_ids or [])
                    + list(assessment.contradicting_claim_ids or [])
                )
            }
        )
        claims = (
            {claim.id: claim for claim in db.scalars(claims_statement(db, claim_ids))} if claim_ids else {}
        )
        evidence_rows = list(db.scalars(evidence_statement(db, claim_ids))) if claim_ids else []
        document_ids = sorted({row.document_id for row in evidence_rows if row.document_id})
        documents = (
            {doc.id: doc for doc in db.scalars(documents_statement(db, document_ids))} if document_ids else {}
        )
        evidence_by_claim: dict[int, list[ClaimEvidence]] = {}
        for row in evidence_rows:
            evidence_by_claim.setdefault(row.claim_id, []).append(row)

        categories = []
        for assessment in sorted(assessments, key=lambda row: row.moat_type):
            supporting_ids = set(assessment.supporting_claim_ids or [])
            contradicting_ids = set(assessment.contradicting_claim_ids or [])
            claims_out = []
            for claim_id in sorted(supporting_ids | contradicting_ids):
                claim = claims.get(claim_id)
                if claim is None:
                    continue
                supports = []
                risks = []
                neutral = []
                for row in evidence_by_claim.get(claim.id, []):
                    card = _evidence_card(row, documents.get(row.document_id))
                    if row.evidence_type in SUPPORTING_RELATIONS:
                        supports.append(card)
                    elif row.evidence_type in CONTRADICTING_RELATIONS:
                        risks.append(card)
                    else:
                        neutral.append(card)
                claims_out.append(
                    {
                        "claim_id": claim.id,
                        "statement": claim.statement,
                        "status": claim.status,
                        "role": "supporting" if claim_id in supporting_ids else "contradicting",
                        "why_it_holds": supports,
                        "risks": risks,
                        "neutral_evidence": neutral,
                    }
                )
            categories.append(
                {
                    "moat_type": assessment.moat_type,
                    "trend": assessment.trend,
                    "persistence": assessment.persistence,
                    "status": assessment.status,
                    "claims": claims_out,
                }
            )
            if not claims_out:
                categories[-1]["claims_note"] = NO_CLAIMS_NOTE
        return {
            "method": DURABILITY_METHOD,
            "basis": (
                "Trayectoria (trend) y persistencia leídas de la valoración "
                "persistida; cada 'por qué aguanta' y cada riesgo es una "
                "evidencia persistida con su fuente y su fecha (as of = "
                "published_at de la fuente; sin fecha se declara)."
            ),
            "ticker": company.ticker,
            "categories": categories,
        }

"""Version fijada de tesis: foto oficial, «que cambio» y paquete privado.

Tres piezas sobre lo ya persistido, sin LLM ni proveedor nuevo:

1. Al generar una version se fotografian los hechos oficiales reportados
   (un solo tipo de dato oficial: FinancialFact is_reported de SEC/ESEF/CNMV).
2. La vista previa compara la foto de la version PUBLICADA con los hechos
   oficiales vivos: cambio de valor (material si supera la tolerancia de
   deriva ya existente), de periodo (periodo nuevo para la metrica) o de
   fuente (misma cifra, otra fuente oficial). Una traduccion del pasaje o un
   cambio cosmetico no toca el hecho y no avisa. Sin foto (versiones
   anteriores) se declara «no registrada»: no se reconstruye la base.
3. El paquete privado de una version publicada reutiliza la nota Obsidian y
   anade afirmaciones materiales estructuradas, referencias de fuentes
   (extracto solo si los derechos registrados lo permiten; el resto viaja
   como URL/identificador), comprobaciones y revision, con manifiesto
   SHA-256. Sin cartera, prompts, secretos ni corpus: solo filas de ESA
   version. La evidencia antigua ausente sale como «no registrada».
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models.entities import (
    AuditLog,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FinancialFact,
    SourceAudit,
    ThesisOfficialFactSnapshot,
    ThesisSection,
    ThesisVersion,
)
from app.services.claim_drift import DRIFT_TOLERANCE
from app.services.knowledge_rag.domain import is_public_rights
from app.services.obsidian_export import Note, Source, build_version_package_zip
from app.services.thesis_lean_seal import lean_seal_of, seal_sha256
from app.services.thesis_publication_gate import thesis_withheld_reasons

OFFICIAL_SOURCE_TYPES = ("SEC", "ESEF", "CNMV")
NOT_RECORDED = "no registrada"
_REVIEW_ACTIONS = ("thesis.approve", "thesis.reject")


def _official_facts(db: Session, company_id: int) -> list[FinancialFact]:
    return list(
        db.scalars(
            select(FinancialFact)
            .where(
                FinancialFact.company_id == company_id,
                FinancialFact.is_reported.is_(True),
                FinancialFact.source_type.in_(OFFICIAL_SOURCE_TYPES),
                *tenant_filters(db, FinancialFact),
            )
            .order_by(FinancialFact.metric, FinancialFact.period, FinancialFact.id)
        ).all()
    )


def snapshot_official_facts(db: Session, thesis: ThesisVersion) -> int:
    """Fotografia los hechos oficiales vivos para ESTA version. Idempotente.

    Se llama al generar (antes del commit de la version): la foto es la base
    que la tesis uso, no la del dia en que se apruebe.
    """
    existing = db.scalar(
        select(ThesisOfficialFactSnapshot.id)
        .where(ThesisOfficialFactSnapshot.thesis_version_id == thesis.id)
        .limit(1)
    )
    if existing is not None:
        return 0
    # Un hecho por clave: si la ingesta dejo duplicados con valores distintos
    # se conserva el mas reciente (created_at, id) y la vista previa comparara
    # contra ese; no se promedia ni se inventa una cifra de consenso.
    by_key: dict[tuple, FinancialFact] = {}
    for fact in _official_facts(db, thesis.company_id):
        key = (fact.metric, fact.period, fact.unit, fact.source_type)
        current = by_key.get(key)
        if current is None or (fact.created_at, fact.id) >= (
            current.created_at,
            current.id,
        ):
            by_key[key] = fact
    for fact in by_key.values():
        db.add(
            ThesisOfficialFactSnapshot(
                thesis_version_id=thesis.id,
                company_id=thesis.company_id,
                metric=fact.metric,
                period=fact.period,
                unit=fact.unit,
                value=fact.value,
                source_type=fact.source_type,
                source_id=fact.source_id,
                accession_number=fact.accession_number,
                filed=fact.filed,
            )
        )
    db.flush()
    return len(by_key)


def _relative_delta(before: float, after: float) -> float | None:
    base = max(abs(before), abs(after))
    if base == 0:
        return None
    return abs(before - after) / base


def _period_rank(period: str) -> tuple:
    # Orden lexicografico basta para los periodos persistidos (FY2025, 2025Q3,
    # 2025-12-31): todos ordenan igual como texto que como fecha dentro de
    # una misma metrica/unidad.
    return (period,)


def change_preview(db: Session, company: Company) -> dict:
    """«Que cambio y por que» frente a la version publicada, sin regenerar."""
    published = db.scalar(
        select(ThesisVersion)
        .where(
            ThesisVersion.company_id == company.id,
            ThesisVersion.status == "published",
            *tenant_filters(db, ThesisVersion),
        )
        .order_by(desc(ThesisVersion.version))
        .limit(1)
    )
    base: dict[str, Any] = {
        "ticker": company.ticker,
        "data_type": "official_reported_facts",
        "published_version_id": published.id if published else None,
        "published_version": published.version if published else None,
        "baseline": "no_published",
        "material_change": False,
        "changes": [],
        "affected_claims": [],
    }
    if published is None:
        return base
    snapshot = list(
        db.scalars(
            select(ThesisOfficialFactSnapshot).where(
                ThesisOfficialFactSnapshot.thesis_version_id == published.id,
                *tenant_filters(db, ThesisOfficialFactSnapshot),
            )
        ).all()
    )
    if not snapshot:
        # Version anterior a la foto: declararlo, nunca reconstruir la base
        # con los hechos de hoy (eso diria «sin cambios» sin haber mirado).
        return {**base, "baseline": "not_recorded"}
    base["baseline"] = "recorded"

    live: dict[tuple, FinancialFact] = {}
    for fact in _official_facts(db, company.id):
        key = (fact.metric, fact.period, fact.unit, fact.source_type)
        current = live.get(key)
        if current is None or (fact.created_at, fact.id) >= (
            current.created_at,
            current.id,
        ):
            live[key] = fact
    snap = {
        (row.metric, row.period, row.unit, row.source_type): row for row in snapshot
    }

    claims = list(
        db.scalars(
            select(Claim)
            .where(
                Claim.thesis_version_id == published.id,
                *tenant_filters(db, Claim),
            )
            .order_by(Claim.id)
        ).all()
    )
    evidence_docs: dict[int, set[int]] = {}
    if claims:
        for row in db.scalars(
            select(ClaimEvidence).where(
                ClaimEvidence.claim_id.in_([c.id for c in claims]),
                *tenant_filters(db, ClaimEvidence),
            )
        ).all():
            if row.document_id is not None:
                evidence_docs.setdefault(row.claim_id, set()).add(row.document_id)

    def affected(metric: str, period: str, unit: str, doc_ids: set) -> list[Claim]:
        out = []
        for claim in claims:
            meta = claim.metadata_ if isinstance(claim.metadata_, dict) else {}
            same_key = (
                meta.get("claim_metric") == metric
                and meta.get("claim_period") == period
                and meta.get("claim_unit") == unit
            )
            if same_key or (doc_ids & evidence_docs.get(claim.id, set())):
                out.append(claim)
        return out

    changes: list[dict] = []
    stale_ids: set[int] = set()
    affected_ids: set[int] = set()

    def record(kind: str, row: Any, before: Any, after: Any, material: bool,
               claims_hit: list[Claim], stale: bool) -> None:
        changes.append(
            {
                "kind": kind,
                "metric": row.metric,
                "period": row.period,
                "unit": row.unit,
                "source_type": row.source_type,
                "before": before,
                "after": after,
                "material": material,
                "affected_claim_ids": [c.id for c in claims_hit],
                "stale_claim_ids": [c.id for c in claims_hit] if stale else [],
            }
        )
        affected_ids.update(c.id for c in claims_hit)
        if stale:
            stale_ids.update(c.id for c in claims_hit)

    # Valor rectificado o fuente distinta para la misma clave.
    for key, row in sorted(snap.items()):
        fact = live.get(key)
        if fact is None:
            continue
        before, after = float(row.value), float(fact.value)
        delta = _relative_delta(before, after)
        docs = {d for d in (row.source_id, fact.source_id) if d is not None}
        hit = affected(row.metric, row.period, row.unit, docs)
        if delta is not None and delta > DRIFT_TOLERANCE:
            record("value", row, before, after, True, hit, stale=True)
        elif (row.source_id, row.accession_number) != (
            fact.source_id,
            fact.accession_number,
        ) and before == after:
            # Misma cifra, otra fuente oficial: se lista, no invalida.
            record(
                "source", row,
                row.accession_number or row.source_id,
                fact.accession_number or fact.source_id,
                False, hit, stale=False,
            )

    # Periodo nuevo: la metrica ya tiene un periodo posterior al fotografiado.
    snap_periods: dict[tuple, str] = {}
    for row in snapshot:
        key = (row.metric, row.unit, row.source_type)
        if _period_rank(row.period) > _period_rank(snap_periods.get(key, "")):
            snap_periods[key] = row.period
    live_periods: dict[tuple, FinancialFact] = {}
    for fact in live.values():
        key = (fact.metric, fact.unit, fact.source_type)
        current = live_periods.get(key)
        if current is None or _period_rank(fact.period) > _period_rank(
            current.period
        ):
            live_periods[key] = fact
    for key, fact in sorted(live_periods.items()):
        previous = snap_periods.get(key)
        if previous is None or _period_rank(fact.period) <= _period_rank(previous):
            continue
        docs = {fact.source_id} if fact.source_id is not None else set()
        hit = affected(fact.metric, previous, fact.unit, docs)
        record("period", fact, previous, fact.period, True, hit, stale=True)

    changes.sort(key=lambda c: (not c["material"], c["metric"], c["period"]))
    by_id = {c.id: c for c in claims}
    return {
        **base,
        "material_change": any(c["material"] for c in changes),
        "changes": changes,
        "affected_claims": [
            {
                "id": claim_id,
                "statement": by_id[claim_id].statement,
                "stale": claim_id in stale_ids,
            }
            for claim_id in sorted(affected_ids)
            if claim_id in by_id
        ],
    }


def review_by_version(
    db: Session, version_ids: list[int], *, tenant_id: int | None = None
) -> dict[int, dict]:
    """Ultima decision registrada por version: resultado y fecha, sin actor.

    El actor queda en el AuditLog interno; ni el historial ni los enlaces
    publicos lo exponen.
    """
    if not version_ids:
        return {}
    # tenant_id explicito solo para el enlace publico (sesion sin tenant,
    # tenant del enlace ya validado); el resto usa el de la sesion.
    if tenant_id is None:
        tenant_id = db.info.get("tenant_id")
    stmt = select(AuditLog).where(
        AuditLog.action.in_(_REVIEW_ACTIONS),
        AuditLog.resource_type == "thesis_version",
        AuditLog.resource_id.in_([str(v) for v in version_ids]),
    )
    # AuditLog no es TenantOwned: acotar a mano o un tenant lee la revision
    # de otro sobre el mismo id de version.
    stmt = stmt.where(
        AuditLog.tenant_id == tenant_id
        if tenant_id is not None
        else AuditLog.tenant_id.is_(None)
    )
    out: dict[int, dict] = {}
    for event in db.scalars(stmt.order_by(AuditLog.id)).all():
        after = event.after_state if isinstance(event.after_state, dict) else {}
        decided = event.created_at
        if decided is not None and decided.tzinfo is None:
            decided = decided.replace(tzinfo=UTC)
        out[int(event.resource_id)] = {
            "result": after.get("status") or NOT_RECORDED,
            "decided_at": decided.isoformat() if decided else NOT_RECORDED,
            "via": after.get("via") or NOT_RECORDED,
        }
    return out


def _iso(value: datetime | None) -> str:
    if value is None:
        return NOT_RECORDED
    moment = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return moment.astimezone(UTC).isoformat()


def _document_rights(document: Document | None) -> str:
    if document is None:
        return "unknown"
    meta = document.metadata_ if isinstance(document.metadata_, dict) else {}
    contract = meta.get("evidence_contract")
    if isinstance(contract, dict) and contract.get("rights"):
        return str(contract["rights"])
    return str(meta.get("rights") or "unknown")


def build_version_package(
    db: Session, company: Company, thesis: ThesisVersion
) -> bytes:
    """ZIP privado de UNA version publicada del tenant de la sesion.

    Lanza ValueError si la version no esta publicada o la puerta de
    publicacion la retiene hoy (mismo criterio que el resto de exports).
    """
    if thesis.status != "published":
        raise ValueError("Solo se empaqueta una version publicada")
    if thesis_withheld_reasons(db, [thesis])[thesis.id]:
        raise ValueError("La version esta archivada por la puerta de publicacion")

    claims = list(
        db.scalars(
            select(Claim)
            .where(Claim.thesis_version_id == thesis.id, *tenant_filters(db, Claim))
            .order_by(Claim.id)
        ).all()
    )
    evidence = (
        list(
            db.scalars(
                select(ClaimEvidence)
                .where(
                    ClaimEvidence.claim_id.in_([c.id for c in claims]),
                    *tenant_filters(db, ClaimEvidence),
                )
                .order_by(ClaimEvidence.id)
            ).all()
        )
        if claims
        else []
    )
    doc_ids = sorted({e.document_id for e in evidence if e.document_id})
    documents = (
        {
            d.id: d
            for d in db.scalars(
                select(Document).where(
                    Document.id.in_(doc_ids), *tenant_filters(db, Document)
                )
            ).all()
        }
        if doc_ids
        else {}
    )
    claim_by_id = {c.id: c for c in claims}
    evidence_by_claim: dict[int, list[ClaimEvidence]] = {}
    for row in evidence:
        evidence_by_claim.setdefault(row.claim_id, []).append(row)

    sources: list[dict] = []
    note_sources: list[Source] = []
    seen_sources: set[tuple] = set()
    for row in evidence:
        claim = claim_by_id[row.claim_id]
        meta = claim.metadata_ if isinstance(claim.metadata_, dict) else {}
        document = documents.get(row.document_id)
        rights = _document_rights(document)
        # Extracto solo con derechos registrados que permiten redistribuir;
        # en el resto, referencia (URL/identificador) y nada de texto.
        excerpt = row.quote if row.quote and is_public_rights(rights) else None
        url = row.source_url or (document.source_url if document else None)
        source = {
            "evidence_id": row.id,
            "claim_id": row.claim_id,
            "source_id": row.document_id,
            "url": url or None,
            "title": document.title if document else NOT_RECORDED,
            "source_type": document.source_type if document else NOT_RECORDED,
            "source_tier": row.source_tier or NOT_RECORDED,
            "period": meta.get("claim_period") or NOT_RECORDED,
            "published_at": _iso(document.published_at) if document else NOT_RECORDED,
            # Fecha de consulta registrada: cuando la evidencia quedo
            # vinculada a esta version; sin registro, no se reconstruye.
            "consulted_at": _iso(row.created_at),
            "document_sha256": (
                document.checksum if document and document.checksum else NOT_RECORDED
            ),
            "rights": rights,
            "excerpt": excerpt,
        }
        key = (source["evidence_id"],)
        if key not in seen_sources:
            seen_sources.add(key)
            sources.append(source)
        note_sources.append(
            Source(
                url=url or "",
                date=(
                    document.published_at.date().isoformat()
                    if document and document.published_at
                    else ""
                ),
                statement=claim.statement or "",
                tier=row.source_tier or "",
            )
        )

    claims_payload = []
    for claim in claims:
        meta = claim.metadata_ if isinstance(claim.metadata_, dict) else {}
        claims_payload.append(
            {
                "id": claim.id,
                "statement": claim.statement,
                "claim_type": claim.claim_type,
                "status": claim.status,
                "materiality_score": claim.materiality_score,
                "confidence": str(claim.confidence),
                "value": meta.get("claim_value", NOT_RECORDED),
                "metric": meta.get("claim_metric", NOT_RECORDED),
                "period": meta.get("claim_period", NOT_RECORDED),
                "unit": meta.get("claim_unit", NOT_RECORDED),
                "evidence_ids": [e.id for e in evidence_by_claim.get(claim.id, [])],
                "evidence": (
                    "registrada" if evidence_by_claim.get(claim.id) else NOT_RECORDED
                ),
            }
        )

    audits = list(
        db.scalars(
            select(SourceAudit)
            .where(
                SourceAudit.thesis_version_id == thesis.id,
                *tenant_filters(db, SourceAudit),
            )
            .order_by(SourceAudit.id)
        ).all()
    )
    seal = lean_seal_of(thesis)
    checks = {
        "source_audit": (
            [
                {
                    "passed": audit.passed,
                    "source_coverage_score": audit.source_coverage_score,
                    "unsupported_claims": audit.unsupported_claims,
                    "weak_claims": audit.weak_claims,
                    "data_conflicts": audit.data_conflicts,
                    "required_fixes": audit.required_fixes,
                    "checked_at": _iso(audit.created_at),
                }
                for audit in audits
            ]
            if audits
            else NOT_RECORDED
        ),
        "scores": {
            "data_confidence_score": thesis.data_confidence_score,
            "source_coverage_score": thesis.source_coverage_score,
            "red_team_score": thesis.red_team_score,
        },
        # Solo el hash del sello: aritmetica/logica verificadas, supuestos a
        # la vista; nunca «tesis verdadera».
        "lean_seal_sha256": seal_sha256(seal) if seal else NOT_RECORDED,
        "input_fingerprint": thesis.input_fingerprint or NOT_RECORDED,
    }
    review = review_by_version(db, [thesis.id]).get(
        thesis.id,
        {"result": NOT_RECORDED, "decided_at": NOT_RECORDED, "via": NOT_RECORDED},
    )
    review = {"version": thesis.version, **review}

    sections = list(
        db.scalars(
            select(ThesisSection)
            .where(
                ThesisSection.thesis_version_id == thesis.id,
                *tenant_filters(db, ThesisSection),
            )
            .order_by(ThesisSection.order_index, ThesisSection.id)
        ).all()
    )
    body = thesis.thesis_markdown or "\n\n".join(
        part
        for part in [
            thesis.executive_summary or "",
            *(
                f"## {section.title}\n\n{section.body}"
                for section in sections
                if section.body and section.section_key != "approval"
            ),
        ]
        if part
    )
    note = Note(
        title=f"Tesis {company.ticker} v{thesis.version}",
        version=thesis.version,
        date=local_today(thesis.updated_at).isoformat() if thesis.updated_at else "",
        status=thesis.status or "",
        body=body,
        sources=note_sources,
    )
    return build_version_package_zip(
        company.ticker,
        note,
        thesis_version_id=thesis.id,
        claims=claims_payload,
        sources=sources,
        checks=checks,
        review=review,
    )


__all__ = [
    "NOT_RECORDED",
    "OFFICIAL_SOURCE_TYPES",
    "build_version_package",
    "change_preview",
    "review_by_version",
    "snapshot_official_facts",
]

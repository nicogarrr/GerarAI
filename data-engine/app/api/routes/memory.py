import re
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, load_only, selectinload

from app.core.database import get_db
from app.models import (
    Claim,
    ClaimEvidence,
    Company,
    Document,
    DocumentChunk,
    MemoryItem,
    ResearchSession,
    ThesisChange,
    ThesisSection,
    ThesisVersion,
)
from app.schemas import (
    ClaimCreate,
    ClaimEvidenceCreate,
    ClaimEvidenceOut,
    ClaimOut,
    MemoryItemCreate,
    MemoryItemOut,
    ResearchSessionCreate,
    ResearchSessionOut,
    ThesisChangeCreate,
    ThesisChangeOut,
    ThesisSectionCreate,
    ThesisSectionOut,
)
from app.services.claim_scope import live_claims
from app.services.company_resolver import resolve_company
from app.services.filing_changes import normalized
from app.services.review_alert_service import ReviewAlertService
from app.services.review_copy import claim_status_label
from app.services.source_hierarchy_service import classify_source
from app.services.thesis_change_types import claim_change_type
from app.services.ticker_news_lane import is_law_firm_solicitation

router = APIRouter()

# Enums cerrados de memory-items (los schemas transportan str libre; la ruta
# es la que cierra el contrato con 400 fijo en vez de persistir basura).
MemoryScope = Literal["portfolio", "company"]
MemoryType = Literal["note", "chat_memory", "watch_item", "embedding"]
MemoryStatus = Literal["active", "archived", "consolidated"]
MemorySourceType = Literal["user", "chat"]
ResearchSessionStatus = Literal["open", "active", "closed", "archived"]

_MEMORY_SCOPES = {"portfolio", "company"}
_MEMORY_TYPES = {"note", "chat_memory", "watch_item", "embedding"}
_MEMORY_STATUSES = {"active", "archived", "consolidated"}
_MEMORY_SOURCE_TYPES = {"user", "chat"}
_RESEARCH_SESSION_STATUSES = {"open", "active", "closed", "archived"}
# Estados que el resto de la app entiende (chat, red team, revisiones,
# CLAIM_STATUS_LABELS). Cualquier otro salía «con estado desconocido».
_CLAIM_STATUSES = {"unverified", "supported", "contradicted", "superseded", "stale", "uncertain"}


def _require_enum(value: str, allowed: set[str], field: str) -> str:
    if value not in allowed:
        raise HTTPException(
            status_code=400, detail=f"Invalid memory {field}"
        )
    return value


def _require_own_rows(
    db: Session,
    model: type[Claim] | type[Document],
    ids: list[int],
    company_id: int | None,
    label: str,
) -> None:
    """Los ids llegan del cliente y se guardan en JSON sin FK: sin esta
    comprobación se aceptaban ids inexistentes o de otro usuario. El select va
    acotado por tenant; con empresa, la fila tiene que ser de esa empresa."""
    wanted = set(ids)
    if not wanted:
        return
    statement = select(model.id).where(model.id.in_(wanted))
    if company_id is not None:
        statement = statement.where(
            (model.company_id == company_id) | (model.company_id.is_(None))
        )
    found = set(db.scalars(statement).all())
    if wanted - found:
        raise HTTPException(status_code=404, detail=f"{label} not found")


def validate_memory_item_enums(
    *, scope: str, memory_type: str, status: str, source_type: str
) -> None:
    """Valida los enums cerrados; lanza 400 fijo con mensaje fijo."""
    _require_enum(scope, _MEMORY_SCOPES, "scope")
    _require_enum(memory_type, _MEMORY_TYPES, "memory_type")
    _require_enum(status, _MEMORY_STATUSES, "status")
    _require_enum(source_type, _MEMORY_SOURCE_TYPES, "source_type")


def _company_by_ticker(db: Session, ticker: str) -> Company:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company


def _resolve_company_id(db: Session, ticker: str | None, company_id: int | None) -> int | None:
    if ticker:
        return _company_by_ticker(db, ticker).id
    if company_id is None:
        return None
    company = db.get(Company, company_id)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return company.id


def _aware(value: datetime) -> datetime:
    # SQLite devuelve naive; Postgres, aware. Sin zona se asume UTC,
    # que es como se escriben (utcnow), nunca hora local.
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _matches_chunk(quote: str, chunk: DocumentChunk | None, document_id: int | None) -> bool:
    """Solo se normalizan saltos y espacios de la extracción, no cifras ni signos."""
    return (
        chunk is not None
        and chunk.document_id == document_id
        and normalized(quote) in normalized(chunk.text)
    )


def _evidence_url(
    document: Document | None, chunk_id: int | None, supplied: str | None
) -> str | None:
    """El título y el enlace del fragmento deben remitir al mismo documento."""
    url = document.source_url if document else None
    if chunk_id and url and not (supplied and supplied.startswith(f"{url}#")):
        return url
    return supplied or url


def _evidence_out(
    evidence: ClaimEvidence, document: Document | None, chunk: DocumentChunk | None
) -> ClaimEvidenceOut:
    """Evidencia con trazabilidad real y marca de núcleo.

    Núcleo solo con cita exacta + fecha de publicación del documento;
    cualquier otra pieza sale ``sin_verificar`` y fuera del núcleo, con
    lo que falta listado. La fecha sale del documento (o de la registrada
    al generarla, p. ej. el ``filed`` del filing), nunca de ``created_at``.
    """
    metadata = evidence.metadata_ if isinstance(evidence.metadata_, dict) else {}
    published_at = _aware(document.published_at) if document and document.published_at else None
    if published_at is None and metadata.get("document_published_at"):
        try:
            published_at = datetime.fromisoformat(str(metadata["document_published_at"]))
        except ValueError:
            published_at = None
    missing: list[str] = []
    quote = (evidence.quote or "").strip()
    if not quote or (
        evidence.document_chunk_id is not None
        and not _matches_chunk(quote, chunk, evidence.document_id)
    ):
        missing.append("cita_exacta")
    if published_at is None:
        missing.append("fecha_documento")
    core = not missing
    return ClaimEvidenceOut(
        id=evidence.id,
        claim_id=evidence.claim_id,
        document_id=evidence.document_id,
        document_chunk_id=evidence.document_chunk_id,
        source_url=_evidence_url(document, evidence.document_chunk_id, evidence.source_url),
        evidence_type=evidence.evidence_type,
        summary=evidence.summary,
        quote=evidence.quote,
        confidence=evidence.confidence,
        source_tier=evidence.source_tier,
        created_at=evidence.created_at,
        document_title=(document.title if document else metadata.get("document_title")),
        document_published_at=published_at,
        period=metadata.get("period"),
        currency=metadata.get("currency"),
        verification="verificada" if core else "sin_verificar",
        core=core,
        missing=missing,
    )


def _claim_out(
    claim: Claim, documents: dict[int, Document], chunks: dict[int, DocumentChunk]
) -> ClaimOut:
    return ClaimOut(
        id=claim.id,
        company_id=claim.company_id,
        thesis_version_id=claim.thesis_version_id,
        statement=claim.statement,
        claim_type=claim.claim_type,
        status=claim.status,
        confidence=claim.confidence,
        materiality_score=claim.materiality_score,
        source_quality=claim.source_quality,
        created_by=claim.created_by,
        last_reviewed_at=claim.last_reviewed_at,
        evidence=[
            _evidence_out(
                item,
                documents.get(item.document_id) if item.document_id else None,
                chunks.get(item.document_chunk_id) if item.document_chunk_id else None,
            )
            for item in (claim.evidence or [])
        ],
        created_at=claim.created_at,
    )


def _claims_out(db: Session, claims: list[Claim]) -> list[ClaimOut]:
    document_ids = {
        item.document_id
        for claim in claims
        for item in (claim.evidence or [])
        if item.document_id
    }
    documents = (
        {doc.id: doc for doc in db.scalars(select(Document).where(Document.id.in_(document_ids)))}
        if document_ids
        else {}
    )
    # Una sola lectura para los fragmentos citados de la página, no por evidencia.
    chunk_ids = {
        item.document_chunk_id
        for claim in claims
        for item in (claim.evidence or [])
        if item.document_chunk_id and item.quote
    }
    chunks = {}
    if chunk_ids:
        statement = (
            select(DocumentChunk)
            .options(load_only(DocumentChunk.document_id, DocumentChunk.text))
            .where(DocumentChunk.id.in_(chunk_ids))
        )
        chunks = {chunk.id: chunk for chunk in db.scalars(statement)}
    return [_claim_out(claim, documents, chunks) for claim in claims]


# Palabras, cifras y símbolos por separado: «5 €» y «5€» son la misma
# afirmación, pero «5 $» no. No inferimos el idioma de separadores decimales.
_CLAIM_TOKEN = re.compile(r"[^\W\d_]+|\d+|[.,](?=\d)|[^\w\s.,:;!?¿¡«»\"'“”‘’]")
_CLAIM_SIGNS = str.maketrans({"−": "-", "﹣": "-", "－": "-", "＋": "+", "﹢": "+"})


def _claim_statement_key(statement: str) -> str:
    text = unicodedata.normalize("NFC", statement).translate(_CLAIM_SIGNS)
    # GBp son peniques; bajar a minúsculas sin distinguirlos los haría libras.
    return " ".join(
        "gbx" if token == "GBp" else token.casefold()
        for token in _CLAIM_TOKEN.findall(text)
    )


@router.get("/claims", response_model=list[ClaimOut])
def list_claims(
    ticker: str | None = None,
    status: str | None = None,
    include_superseded: bool = False,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ClaimOut]:
    if status:
        _require_enum(status, _CLAIM_STATUSES, "claim status")
    if ticker:
        company = _company_by_ticker(db, ticker)
        if include_superseded or status == "superseded":
            statement = (
                select(Claim)
                .options(selectinload(Claim.evidence))
                .where(Claim.company_id == company.id)
            )
            if status:
                statement = statement.where(Claim.status == status)
            claims = list(
                db.scalars(statement.order_by(desc(Claim.created_at))).all()
            )
        else:
            # Solo las afirmaciones vivas (última versión + manuales sin
            # tesis): antes salían las de todas las versiones y la ficha
            # enseñaba 100 afirmaciones = 5 datos x 20 versiones (ASTS).
            claims = live_claims(db, company)
            if status:
                claims = [claim for claim in claims if claim.status == status]
        # Dedup por texto normalizado: la misma afirmación repetida cuenta
        # una vez, quedándose con la copia con más evidencia (y más nueva).
        best: dict[str, Claim] = {}
        order: list[str] = []
        for claim in claims:
            key = _claim_statement_key(claim.statement)
            current = best.get(key)
            if current is None:
                best[key] = claim
                order.append(key)
            elif (len(claim.evidence or []), claim.id) > (
                len(current.evidence or []),
                current.id,
            ):
                best[key] = claim
        deduped = [best[key] for key in order]
        start = (page - 1) * limit
        return _claims_out(db, deduped[start : start + limit])
    statement = select(Claim).options(selectinload(Claim.evidence))
    if status:
        statement = statement.where(Claim.status == status)
    claims = list(
        db.scalars(
            statement.order_by(desc(Claim.created_at))
            .offset((page - 1) * limit)
            .limit(limit)
        ).all()
    )
    return _claims_out(db, claims)


@router.post("/claims", response_model=ClaimOut)
def create_claim(payload: ClaimCreate, db: Session = Depends(get_db)) -> Claim:
    _require_enum(payload.status, _CLAIM_STATUSES, "claim status")
    company_id = _resolve_company_id(db, payload.ticker, payload.company_id)
    thesis = db.get(ThesisVersion, payload.thesis_version_id) if payload.thesis_version_id else None
    if payload.thesis_version_id and thesis is None:
        raise HTTPException(status_code=404, detail="Thesis version not found")
    if thesis is not None:
        # Una afirmacion de A anclada a la tesis de B mezclaba ambas empresas
        # al contradecirla (el cambio de tesis iba a A con la version de B).
        if company_id is not None and thesis.company_id != company_id:
            raise HTTPException(
                status_code=422, detail="Thesis version belongs to another company"
            )
        company_id = thesis.company_id

    claim = Claim(
        company_id=company_id,
        thesis_version_id=payload.thesis_version_id,
        statement=payload.statement,
        claim_type=payload.claim_type,
        status=payload.status,
        confidence=payload.confidence,
        materiality_score=payload.materiality_score,
        source_quality=payload.source_quality,
        created_by=payload.created_by,
    )
    db.add(claim)
    db.commit()
    db.refresh(claim)
    return claim


@router.get("/claims/{claim_id}", response_model=ClaimOut)
def get_claim(claim_id: int, db: Session = Depends(get_db)) -> ClaimOut:
    claim = db.scalar(
        select(Claim).options(selectinload(Claim.evidence)).where(Claim.id == claim_id)
    )
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    return _claims_out(db, [claim])[0]


@router.post("/claims/{claim_id}/evidence", response_model=ClaimEvidenceOut)
def add_claim_evidence(
    claim_id: int, payload: ClaimEvidenceCreate, db: Session = Depends(get_db)
) -> ClaimEvidenceOut:
    claim = db.get(Claim, claim_id)
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    document = db.get(Document, payload.document_id) if payload.document_id else None
    if payload.document_id and not document:
        raise HTTPException(status_code=404, detail="Document not found")
    chunk = None
    if payload.document_chunk_id:
        chunk = db.get(DocumentChunk, payload.document_chunk_id)
        if not chunk:
            raise HTTPException(status_code=404, detail="Document chunk not found")
        if payload.document_id and chunk.document_id != payload.document_id:
            raise HTTPException(status_code=400, detail="Document chunk does not belong to document")
        if payload.document_id is None:
            payload.document_id = chunk.document_id
            document = db.get(Document, chunk.document_id)
            if not document:
                raise HTTPException(status_code=404, detail="Document not found")

        quote = (payload.quote or "").strip()
        if quote and not _matches_chunk(quote, chunk, payload.document_id):
            raise HTTPException(status_code=422, detail="Quote does not match document chunk")

    source_tier = classify_source(
        document.source_type if document else "manual",
        document.source_url if document else payload.source_url,
    ).key

    # Núcleo solo con cita exacta + fecha de publicación del documento;
    # sin eso la pieza queda marcada sin verificar y fuera del núcleo.
    missing: list[str] = []
    if not (payload.quote or "").strip():
        missing.append("cita_exacta")
    if document is None or document.published_at is None:
        missing.append("fecha_documento")
    core = not missing
    evidence = ClaimEvidence(
        claim_id=claim.id,
        document_id=payload.document_id,
        document_chunk_id=payload.document_chunk_id,
        source_url=(
            _evidence_url(document, payload.document_chunk_id, payload.source_url)
            if chunk else payload.source_url
        ),
        evidence_type=payload.evidence_type,
        summary=payload.summary,
        quote=payload.quote,
        confidence=payload.confidence,
        source_tier=source_tier,
        metadata_={
            "source_tier_assigned_by": "backend",
            "verification": "verificada" if core else "sin_verificar",
            "core": core,
            "missing": missing,
            "document_title": document.title if document else None,
            "document_published_at": (
                document.published_at.isoformat()
                if document and document.published_at
                else None
            ),
        },
    )
    relation_status = {
        "contradicts": "contradicted",
        "supersedes": "superseded",
        "uncertain": "uncertain",
    }.get(payload.evidence_type)
    if relation_status:
        claim.status = relation_status
        change = ThesisChange(
            company_id=claim.company_id,
            from_version_id=claim.thesis_version_id,
            to_version_id=claim.thesis_version_id,
            change_type=claim_change_type(relation_status),
            impact_direction=(
                "negative" if relation_status == "contradicted" else "mixed"
            ),
            materiality_score=claim.materiality_score,
            summary=(
                f"La evidencia clasificó la afirmación como "
                f"{claim_status_label(relation_status)}: {claim.statement[:220]}"
            ),
            affected_claim_ids=[claim.id],
            affected_metrics=[],
            requires_review=True,
        )
        db.add(change)
        db.flush()
        ReviewAlertService().create_from_change(
            db,
            change,
            claim_id=claim.id,
            metadata={"manual_evidence": True, "source_tier": source_tier},
        )
    elif (
        payload.evidence_type == "supports"
        and core
        and claim.status in {
            "unverified",
            "uncertain",
        }
    ):
        # Solo la evidencia núcleo (cita exacta + fecha) respalda la
        # afirmación; una pieza sin verificar no la promueve.
        claim.status = "supported"
    claim.last_reviewed_at = datetime.now(UTC)

    db.add(evidence)
    db.commit()
    db.refresh(evidence)
    return _evidence_out(evidence, document, chunk)


# «Qué ha cambiado» solo muestra cambios con relación fiable con la tesis.
_NO_RELIABLE_RELATION_MARKERS = (
    # Prefijos persistidos por el motor cuando NO encontro relacion (legacy y actual).
    "No structural thesis node matched with sufficient confidence.",
    "No stored thesis is available for semantic impact mapping.",
)


def _change_dedupe_key(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()[:200]


def _visible_thesis_changes(rows: list[ThesisChange], limit: int) -> list[ThesisChange]:
    """Filtra el feed de cambios: sin captacion de despachos, sin tarjetas sin
    relacion con la tesis y sin el mismo cambio repetido por ingesta multiple."""
    visible: list[ThesisChange] = []
    seen: set[str] = set()
    for row in rows:
        summary = row.summary or ""
        if is_law_firm_solicitation(summary):
            continue
        if any(marker in summary for marker in _NO_RELIABLE_RELATION_MARKERS):
            continue
        if not (row.affected_claim_ids or []) and not (row.affected_metrics or []):
            # Un resultado procesado sin supuesto afectado tambien es
            # informacion («el dato no basta»): ocultarlo dejaba al usuario
            # sin saber que llego un resultado sin conclusion.
            if getattr(row, "change_type", None) != "earnings_update":
                continue
        key = _change_dedupe_key(summary)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        visible.append(row)
        if len(visible) >= limit:
            break
    return visible


# Relacion afirmacion -> tipo de evidencia que la produjo (espejo de
# claim_intelligence_service.apply_suggestion).
_EVIDENCE_TYPE_BY_CHANGE = {
    "claim_supported": "supports",
    "claim_contradiction": "contradicts",
    "claim_superseded": "supersedes",
    "claim_stale": "context",
    "claim_uncertain": "uncertain",
    "earnings_update": None,  # cualquier relacion del resultado
}


def _change_evidence(db: Session, changes: list[ThesisChange]) -> dict[int, list[dict]]:
    """Cita exacta y fuente de cada cambio, desde ClaimEvidence.

    shortcut: ThesisChange no guarda el id de la evidencia que lo creo, asi
    que se empareja por afirmacion afectada + tipo de relacion + cercania
    temporal (la evidencia y el cambio nacen en la misma transaccion).
    Fuera de una ventana de 1 h no se adjunta nada: mejor sin enlace que
    enlazar la prueba de otro suceso. Revisar si se anade evidence_ids a
    thesis_changes con migracion.
    """
    claim_ids = sorted({cid for c in changes for cid in (c.affected_claim_ids or [])})
    if not claim_ids:
        return {}
    claims = {c.id: c for c in db.scalars(select(Claim).where(Claim.id.in_(claim_ids))).all()}
    rows = db.scalars(
        select(ClaimEvidence)
        .where(ClaimEvidence.claim_id.in_(claim_ids))
        .order_by(ClaimEvidence.created_at)
    ).all()
    by_claim: dict[int, list[ClaimEvidence]] = {}
    for row in rows:
        by_claim.setdefault(row.claim_id, []).append(row)

    out: dict[int, list[dict]] = {}
    for change in changes:
        if change.change_type not in _EVIDENCE_TYPE_BY_CHANGE:
            continue
        wanted = _EVIDENCE_TYPE_BY_CHANGE[change.change_type]
        picked: list[dict] = []
        for claim_id in change.affected_claim_ids or []:
            claim = claims.get(claim_id)
            if claim is None:
                continue
            candidates = [
                e for e in by_claim.get(claim_id, [])
                if (wanted is None or e.evidence_type == wanted)
                and e.created_at is not None and change.created_at is not None
                and abs(_aware(e.created_at) - _aware(change.created_at)) <= timedelta(hours=1)
            ]
            if not candidates:
                continue
            # La mas cercana al cambio: es la que nacio con el.
            evidence = min(candidates, key=lambda e: abs(_aware(e.created_at) - _aware(change.created_at)))
            picked.append({
                "claim_id": claim_id,
                "claim_statement": claim.statement,
                "claim_status": claim.status,
                "evidence_type": evidence.evidence_type,
                "quote": evidence.quote,
                "source_url": evidence.source_url,
                "created_at": evidence.created_at,
            })
        if picked:
            out[change.id] = picked
    return out


@router.get("/thesis/{ticker}/changes", response_model=list[ThesisChangeOut])
def list_thesis_changes(
    ticker: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict]:
    company = _company_by_ticker(db, ticker)
    # Sobremuestreo x4: el filtro de visibilidad descarta duplicados y tarjetas
    # sin relacion, y el limite debe aplicar a lo que la UI realmente muestra.
    rows = list(
        db.scalars(
            select(ThesisChange)
            .where(ThesisChange.company_id == company.id)
            .order_by(desc(ThesisChange.created_at))
            .limit(limit * 4)
        ).all()
    )
    visible = _visible_thesis_changes(rows, limit)
    evidence = _change_evidence(db, visible)
    return [
        {
            "id": c.id, "company_id": c.company_id,
            "from_version_id": c.from_version_id, "to_version_id": c.to_version_id,
            "change_type": c.change_type, "impact_direction": c.impact_direction,
            "materiality_score": c.materiality_score, "summary": c.summary,
            "affected_claim_ids": c.affected_claim_ids or [],
            "affected_metrics": c.affected_metrics or [],
            "requires_review": c.requires_review,
            "created_at": c.created_at, "updated_at": c.updated_at,
            "evidence": evidence.get(c.id, []),
        }
        for c in visible
    ]


@router.post("/thesis/changes", response_model=ThesisChangeOut)
def create_thesis_change(payload: ThesisChangeCreate, db: Session = Depends(get_db)) -> ThesisChange:
    company_id = _resolve_company_id(db, payload.ticker, payload.company_id)
    for version_id, label in (
        (payload.from_version_id, "From"), (payload.to_version_id, "To"),
    ):
        if not version_id:
            continue
        version = db.get(ThesisVersion, version_id)
        if version is None:
            raise HTTPException(status_code=404, detail=f"{label} thesis version not found")
        # Mismo criterio que create_claim: no se mezcla la tesis de otra empresa.
        if company_id is not None and version.company_id != company_id:
            raise HTTPException(
                status_code=422, detail="Thesis version belongs to another company"
            )
        company_id = version.company_id
    # Igual que las sesiones de investigación: un id inexistente o de otra
    # empresa salía en «Qué ha cambiado» y tapaba el aviso de contradicción.
    _require_own_rows(db, Claim, payload.affected_claim_ids, company_id, "Claim")

    change = ThesisChange(
        company_id=company_id,
        from_version_id=payload.from_version_id,
        to_version_id=payload.to_version_id,
        change_type=payload.change_type,
        impact_direction=payload.impact_direction,
        materiality_score=payload.materiality_score,
        summary=payload.summary,
        affected_claim_ids=payload.affected_claim_ids,
        affected_metrics=payload.affected_metrics,
        requires_review=payload.requires_review,
    )
    db.add(change)
    db.commit()
    db.refresh(change)
    return change


@router.get("/thesis/{ticker}/sections", response_model=list[ThesisSectionOut])
def list_thesis_sections(ticker: str, db: Session = Depends(get_db)) -> list[ThesisSection]:
    company = _company_by_ticker(db, ticker)
    latest = db.scalar(
        select(ThesisVersion)
        .where(ThesisVersion.company_id == company.id)
        .order_by(desc(ThesisVersion.version))
    )
    if not latest:
        raise HTTPException(status_code=404, detail="No thesis for ticker")
    return list(
        db.scalars(
            select(ThesisSection)
            .where(ThesisSection.thesis_version_id == latest.id)
            .order_by(ThesisSection.order_index, ThesisSection.section_key)
        ).all()
    )


_SYSTEM_THESIS_SECTION_KEYS = frozenset({"approval", "thesis_debate"})


@router.post(
    "/thesis/{ticker}/versions/{thesis_version_id}/sections",
    response_model=ThesisSectionOut,
)
def upsert_thesis_section(
    ticker: str,
    thesis_version_id: int,
    payload: ThesisSectionCreate,
    db: Session = Depends(get_db),
) -> ThesisSection:
    company = _company_by_ticker(db, ticker)
    thesis = db.scalar(
        select(ThesisVersion).where(
            ThesisVersion.id == thesis_version_id,
            ThesisVersion.company_id == company.id,
        )
    )
    if not thesis:
        raise HTTPException(status_code=404, detail="Thesis version not found")
    if (thesis.status or "").strip().lower() == "published":
        raise HTTPException(
            status_code=409,
            detail="Una tesis publicada es inmutable; sus secciones no se editan a mano.",
        )
    normalized_key = payload.section_key.strip().lower()
    if normalized_key in _SYSTEM_THESIS_SECTION_KEYS or normalized_key.startswith("narrative_"):
        raise HTTPException(
            status_code=409,
            detail="Esta sección pertenece al motor de tesis y no admite edición manual.",
        )

    section = db.scalar(
        select(ThesisSection).where(
            ThesisSection.thesis_version_id == thesis.id,
            ThesisSection.section_key == payload.section_key,
        )
    )
    if not section:
        section = ThesisSection(
            thesis_version_id=thesis.id,
            company_id=company.id,
            section_key=payload.section_key,
        )
        db.add(section)

    section.title = payload.title
    section.body = payload.body
    section.status = payload.status
    section.order_index = payload.order_index
    section.confidence = payload.confidence

    db.commit()
    db.refresh(section)
    return section


@router.get("/research-sessions", response_model=list[ResearchSessionOut])
def list_research_sessions(
    ticker: str | None = None,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[ResearchSession]:
    if status:
        _require_enum(status, _RESEARCH_SESSION_STATUSES, "session status")
    statement = select(ResearchSession)
    if ticker:
        company = _company_by_ticker(db, ticker)
        statement = statement.where(ResearchSession.company_id == company.id)
    if status:
        statement = statement.where(ResearchSession.status == status)
    return list(db.scalars(statement.order_by(desc(ResearchSession.created_at)).limit(limit)).all())


@router.post("/research-sessions", response_model=ResearchSessionOut)
def create_research_session(
    payload: ResearchSessionCreate, db: Session = Depends(get_db)
) -> ResearchSession:
    _require_enum(payload.status, _RESEARCH_SESSION_STATUSES, "session status")
    company_id = _resolve_company_id(db, payload.ticker, payload.company_id)
    _require_own_rows(db, Claim, payload.claim_ids, company_id, "Claim")
    _require_own_rows(db, Document, payload.source_ids, company_id, "Source document")
    session = ResearchSession(
        company_id=company_id,
        title=payload.title,
        question=payload.question,
        status=payload.status,
        summary=payload.summary,
        source_ids=payload.source_ids,
        claim_ids=payload.claim_ids,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


@router.get("/memory-items", response_model=list[MemoryItemOut])
def list_memory_items(
    ticker: str | None = None,
    scope: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[MemoryItem]:
    if scope is not None:
        _require_enum(scope, _MEMORY_SCOPES, "scope")
    statement = select(MemoryItem)
    if ticker:
        company = _company_by_ticker(db, ticker)
        statement = statement.where(MemoryItem.company_id == company.id)
    if scope:
        statement = statement.where(MemoryItem.scope == scope)
    return list(db.scalars(statement.order_by(desc(MemoryItem.created_at)).limit(limit)).all())


@router.post("/memory-items", response_model=MemoryItemOut)
def create_memory_item(payload: MemoryItemCreate, db: Session = Depends(get_db)) -> MemoryItem:
    validate_memory_item_enums(
        scope=payload.scope,
        memory_type=payload.memory_type,
        status=payload.status,
        source_type=payload.source_type,
    )
    company_id = _resolve_company_id(db, payload.ticker, payload.company_id)
    # El chat trae, para cualquier empresa, sus notas y TODAS las de ámbito
    # «portfolio»: una nota de ACME guardada con el ámbito por defecto salía en
    # el chat de BETA. Con empresa, la nota es de empresa (como «recuerda …»);
    # «company» sin empresa no aparecería en ningún sitio.
    scope = "company" if company_id is not None else payload.scope
    if scope == "company" and company_id is None:
        raise HTTPException(status_code=400, detail="Company scope requires a company")
    session = db.get(ResearchSession, payload.research_session_id) if payload.research_session_id else None
    if payload.research_session_id and not session:
        raise HTTPException(status_code=404, detail="Research session not found")
    # Una nota de una empresa no puede colgarse de la sesión de otra (aparecía
    # en ella). Igual que _require_own_rows: la sesión sin empresa vale para todo.
    if (
        session is not None
        and company_id is not None
        and session.company_id is not None
        and session.company_id != company_id
    ):
        raise HTTPException(status_code=404, detail="Research session not found")

    item = MemoryItem(
        company_id=company_id,
        research_session_id=payload.research_session_id,
        scope=scope,
        memory_type=payload.memory_type,
        importance=payload.importance,
        content=payload.content,
        status=payload.status,
        source_type=payload.source_type,
        source_id=payload.source_id,
    )
    db.add(item)
    db.flush()
    if session:
        session.memory_item_ids = [*session.memory_item_ids, item.id]
    db.commit()
    db.refresh(item)
    return item

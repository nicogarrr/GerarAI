import logging
from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.download_responses import download_responses
from app.core.database import get_db
from app.core.local_date import local_today
from app.core.new_account_quota import enforce_new_account_thesis_quota
from app.core.tenancy import session_tenant_id
from app.core.ui_errors import ui_error
from app.models import Claim, ClaimEvidence, ThesisDiff, ThesisSection, ThesisVersion
from app.schemas import ThesisGenerateRequest, ThesisGraphOut, ThesisOut
from app.schemas.api import (
    ThesisAudioStatusOut,
    ThesisChangePreviewOut,
    ThesisHistoryOut,
    ThesisJobStatusOut,
    ThesisLatestJobOut,
    not_blank,
)
from app.services import thesis_audio_service
from app.services.company_resolver import resolve_company
from app.services.driver_assumption_service import DriverAssumptionService, driver_assumption_payload
from app.services.expert_team.view import ExpertThesisOut
from app.services.provenance import Coverage, SourceKind, provenance
from app.services.thesis_approval_service import (
    DECISION_APPROVE,
    DECISION_REJECT,
    apply_approval_decision,
)
from app.services.thesis_epub_service import (
    EpubSection,
    ThesisEpubData,
    build_thesis_epub,
)
from app.services.thesis_graph_service import ThesisGraphService
from app.services.thesis_memo import build_memo_markdown, narrative_markdown_lines
from app.services.thesis_pdf_service import export_thesis_pdf_for_ticker, sanitize_pdf_filename
from app.services.thesis_publication_gate import (
    archived_thesis_notice,
    thesis_withheld_reason,
    thesis_withheld_reasons,
    withhold_thesis_payload,
)
from app.services.thesis_service import (
    ThesisService,
    engine_stale,
    latest_inputs_provenance,
    latest_missing_inputs,
)
from app.services.thesis_version_pin import (
    build_version_package,
    change_preview,
    review_by_version,
)

router = APIRouter()
# Enlace publico: se monta en main.py FUERA de private_dependencies. El token
# de la URL es la unica identidad; el resto de /api/thesis exige firma.
public_router = APIRouter()

_logger = logging.getLogger(__name__)


def _unknown_ticker(exc: Exception) -> bool:
    return "unknown ticker" in str(exc).lower()


def _safe_generate_error(exc: Exception) -> HTTPException:
    """Códigos fijos sin filtrar internos: ticker desconocido → 404 fijo,
    resto ValueError → 400 genérico, inesperado → 500 genérico. La causa
    real queda en el log con una referencia opaca."""
    if isinstance(exc, ValueError) and _unknown_ticker(exc):
        return HTTPException(status_code=404, detail="Company not found")
    # Sin tesis persistida no es un error de generacion: el contrato del
    # workspace es 404 para que el front pinte el estado vacio honesto.
    if isinstance(exc, ValueError) and str(exc).startswith("No thesis exists"):
        return HTTPException(status_code=404, detail="Thesis not found")
    ref = uuid4().hex[:8]
    _logger.exception("thesis generation failed (ref=%s)", ref)
    if isinstance(exc, ValueError):
        return HTTPException(
            status_code=400, detail=f"Thesis generation failed (ref {ref})"
        )
    return HTTPException(
        status_code=500, detail=f"Thesis generation failed (ref {ref})"
    )


@router.post("/generate", response_model=ThesisOut, dependencies=[Depends(enforce_new_account_thesis_quota)])
def generate_thesis(payload: ThesisGenerateRequest, db: Session = Depends(get_db)) -> dict:
    try:
        thesis = ThesisService().generate(db, payload.ticker, payload.force_new_version)
    except Exception as exc:
        raise _safe_generate_error(exc) from exc
    out = withhold_thesis_payload(ThesisOut.model_validate(thesis).model_dump(), thesis, thesis_withheld_reason(db, thesis))
    out["missing_inputs"] = latest_missing_inputs(db, thesis.company_id)
    out["inputs_provenance"] = latest_inputs_provenance(
        db, thesis.company_id, thesis.valuation_basis
    )
    return out



@router.post("/{ticker}/infer-inputs")
async def infer_thesis_inputs(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Inferencia cerebro: el LLM estima los inputs pendientes de la fórmula.

    Lee solo extractos ya ingeridos de la empresa (cada uno con URL https) y
    guarda cada estimación como input declarado ``method='infer'`` →
    ``status='estimado'`` con su base. Lo que no tiene base suficiente sigue
    pendiente: nunca se inventa. La tesis queda lista para regenerarse.
    """

    def _infer() -> dict:
        from app.services.async_bridge import run_from_any_context
        from app.services.declared_input_inference_service import (
            DeclaredInferenceError,
            DeclaredInferenceQuotaExceeded,
            infer_declared_inputs,
        )

        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        if db.info.get("tenant_id") is None:
            raise HTTPException(status_code=403, detail="Tenant context required")
        try:
            return run_from_any_context(infer_declared_inputs(db, company))
        except DeclaredInferenceQuotaExceeded as exc:
            db.rollback()
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except DeclaredInferenceError as exc:
            db.rollback()
            status = {
                "tenant_requerido": 403,
                "sin_formula": 422,
                "llm_deshabilitado": 503,
                "presupuesto_agotado": 503,
            }.get(exc.reason, 422)
            raise HTTPException(status_code=status, detail=f"Inferencia no ejecutada: {exc.reason}") from exc

    # SQLAlchemy y el LLM son síncronos: todo corre en un hilo del pool y la
    # corutina del servicio puentea con run_from_any_context (mismo patrón que
    # /companies/{ticker}/inferred-inputs/llm).
    return await run_in_threadpool(_infer)


class ThesisHumanInput(BaseModel):
    """Explicit human assumptions, never promoted to sourced financial facts."""

    driver_key: Annotated[str, not_blank()] = Field(min_length=1, max_length=160)
    fiscal_year: int = Field(ge=1900, le=2200)
    scenario: Literal["bear", "base", "bull"] = "base"
    value: Decimal = Field(allow_inf_nan=False)
    source: Annotated[str, not_blank()] = Field(min_length=1, max_length=240)
    confidence: Decimal = Field(default=Decimal("1"), ge=0, le=1)
    rationale: Annotated[str, not_blank()] = Field(min_length=1, max_length=5000)


class ThesisInputsRequest(BaseModel):
    inputs: list[ThesisHumanInput] = Field(min_length=1, max_length=30)


@router.post("/{ticker}/inputs", status_code=201)
def submit_thesis_inputs(
    ticker: str, payload: ThesisInputsRequest, db: Session = Depends(get_db)
) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    if db.info.get("tenant_id") is None:
        raise HTTPException(status_code=403, detail="Tenant context required")
    rows = []
    # A bad later input must not leave earlier assumptions committed.
    try:
        with db.begin_nested():
            for item in payload.inputs:
                version = DriverAssumptionService().create(
                    db, company, **item.model_dump(), user_override=True, commit=False
                )
                rows.append(driver_assumption_payload(version, driver_key=item.driver_key))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Unknown driver; build the company model first") from exc
    db.commit()
    return {
        "ticker": company.ticker,
        "inputs": rows,
        "provenance_label": "supuesto",
        "requires_regeneration": True,
    }

def _epub_citations(db: Session, claims: list[Claim]) -> list[str]:
    """Citas del EPUB con provenance real (source_id + locator).

    Cada cita conserva el statement pero siempre lleva su localizador:
    claim -> evidence -> document/document_chunk (+ tier y URL cuando
    existen). Sin evidencia vinculada se declara explicitamente en vez
    de inventar una fuente.
    """
    live = [c for c in claims if c.statement]
    if not live:
        return []
    evidence = list(
        db.scalars(
            select(ClaimEvidence).where(
                ClaimEvidence.claim_id.in_([c.id for c in live])
            )
        ).all()
    )
    by_claim: dict[int, list[ClaimEvidence]] = {}
    for row in evidence:
        by_claim.setdefault(row.claim_id, []).append(row)
    citations: list[str] = []
    for claim in live:
        rows = by_claim.get(claim.id, [])
        if not rows:
            citations.append(f"{claim.statement} [claim:{claim.id} · sin evidencia vinculada]")
            continue
        for row in rows:
            locator = f"evidence:{row.id}"
            if row.document_id is not None:
                locator += f" · doc:{row.document_id}"
            if row.document_chunk_id is not None:
                locator += f" · chunk:{row.document_chunk_id}"
            if row.source_url:
                locator += f" · {row.source_url}"
            verification = " · afirmación sin verificar" if claim.status == "unverified" else ""
            citations.append(
                f"{claim.statement} [claim:{claim.id} → {locator} · {row.evidence_type} · {row.source_tier}{verification}]"
            )
    return citations


@router.get("/{ticker}/epub", response_class=Response, responses=download_responses("application/epub+zip"))
def thesis_epub(ticker: str, db: Session = Depends(get_db), published: bool = Query(False)) -> Response:
    """Descarga la última tesis como EPUB (e-reader/Kindle).

    Con published=1, exporta solo la última publicada, como el memo para PDF.
    404 limpio si no hay una versión que cumpla la selección.
    """
    company = resolve_company(db, ticker)
    detail = "No published thesis for ticker" if published else "No thesis for ticker"
    if company is None:
        raise HTTPException(status_code=404, detail=detail)
    query = select(ThesisVersion).where(ThesisVersion.company_id == company.id)
    if published:
        query = query.where(ThesisVersion.status == "published")
    thesis = db.scalar(query.order_by(desc(ThesisVersion.version)).limit(1))
    if thesis is None:
        raise HTTPException(status_code=404, detail=detail)
    sections = db.scalars(
        select(ThesisSection)
        .where(ThesisSection.thesis_version_id == thesis.id)
        .order_by(ThesisSection.order_index)
    ).all()
    claims = db.scalars(
        select(Claim).where(Claim.thesis_version_id == thesis.id)
    ).all()
    reason = thesis_withheld_reason(db, thesis)
    epub_sections = []
    if not reason:
        if thesis.status == "published":
            narrative = narrative_markdown_lines(thesis.narrative_sections, heading="#")
            if narrative:
                epub_sections.append(EpubSection(title="Análisis narrativo", body="\n".join(narrative)))
        epub_sections.extend(EpubSection(title=s.title, body=s.body or "") for s in sections)
    data = ThesisEpubData(
        ticker=company.ticker,
        company_name=company.name or "",
        version=thesis.version,
        rating="insufficient_data" if reason else thesis.rating or "watch",
        status=thesis.status or "draft",
        generated_on=local_today(thesis.created_at).isoformat() if thesis.created_at else "",
        executive_summary=archived_thesis_notice(thesis, reason) if reason else thesis.executive_summary or "",
        sections=epub_sections,
        citations=[] if reason else _epub_citations(db, list(claims)),
    )
    content = build_thesis_epub(data)
    # Mismo saneado que el PDF: el ticker va a una cabecera Content-Disposition.
    filename = f"gerarai-thesis-{sanitize_pdf_filename(company.ticker)}-v{thesis.version}.epub"
    return Response(
        content=content,
        media_type="application/epub+zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            **({"X-Thesis-Export-Selection": "published"} if published else {}),
        },
    )


@router.get("/{ticker}/lean", response_class=Response, responses=download_responses("text/plain"))
def thesis_lean_file(
    ticker: str, db: Session = Depends(get_db), sha256: str | None = None,
) -> Response:
    """Descarga el fichero Lean 4 sellado de la última tesis del ticker.

    Solo existe si la versión lleva sello persistido
    (``valuation_basis["lean_seal"]``, Fase 1 tras flag): sin sello, 404
    honesto, nunca un .lean generado al vuelo sin compilar. Si el sello no
    guarda el fuente, se regenera desde la versión persistida y se exige
    que su SHA-256 coincida con el sellado; si la tesis cambió tras el
    sello, 409 en vez de servir un fichero distinto del verificado.
    """
    import hashlib

    from app.services.thesis_lean_seal import (
        lean_seal_of,
        seal_lean_version,
        seal_sha256,
        seal_source,
    )

    company = resolve_company(db, ticker)
    thesis = (
        db.scalar(
            select(ThesisVersion)
            .where(ThesisVersion.company_id == company.id)
            .order_by(desc(ThesisVersion.version))
            .limit(1)
        )
        if company
        else None
    )
    seal = lean_seal_of(thesis, for_download=True) if thesis is not None else None
    if company is None or thesis is None or seal is None:
        raise HTTPException(
            status_code=404,
            detail="No hay sello Lean 4 para la última tesis de este ticker",
        )
    if thesis_withheld_reason(db, thesis):
        raise HTTPException(
            status_code=404,
            detail="No hay sello Lean 4 para la última tesis de este ticker",
        )
    # Una ficha abierta antes de una nueva publicación no debe descargar
    # otra prueba. Sin el parámetro sigue disponible la ruta histórica.
    if sha256 is not None and sha256.lower() != seal_sha256(seal):
        raise HTTPException(status_code=409, detail="El sello solicitado no es el de la última tesis")
    source = seal_source(seal) if seal.get("proof_schema", 1) == 1 else None
    if source is None:
        try:
            from app.services import thesis_lean

            source = thesis_lean.regenerate_sealed_source(thesis, company.ticker, seal)
        except Exception as exc:
            raise HTTPException(
                status_code=409,
                detail="El sello Lean existe pero el fichero no se puede regenerar",
            ) from exc
    if not source:
        raise HTTPException(
            status_code=409,
            detail="El sello Lean existe pero el fichero no se puede regenerar",
        )
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if digest != seal_sha256(seal):
        raise HTTPException(
            status_code=409,
            detail=(
                "La tesis cambió tras el sello Lean: el fichero regenerado "
                "no coincide con el SHA-256 sellado"
            ),
        )
    filename = f"gerarai-tesis-{sanitize_pdf_filename(company.ticker)}-v{thesis.version}.lean"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Lean-Sha256": digest,
    }
    lean_version = seal_lean_version(seal)
    if lean_version:
        headers["X-Lean-Version"] = lean_version
    return Response(content=source, media_type="text/plain; charset=utf-8", headers=headers)


@router.get("/{ticker}/pdf", response_class=Response, responses=download_responses("application/pdf"))
def thesis_pdf(ticker: str, db: Session = Depends(get_db)) -> Response:
    """Descarga la última tesis como PDF con diseño profesional y branding GerarAI.

    404 limpio cuando no hay tesis: nunca se genera un documento vacío.
    """
    try:
        content, filename = export_thesis_pdf_for_ticker(db, ticker)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _vote_call(fn, db: Session, ticker: str) -> dict:
    from app.services import thesis_votes

    try:
        return getattr(thesis_votes, fn)(db, ticker)
    except thesis_votes.VoteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


def _comment_call(fn: str, db: Session, *args) -> dict:
    from app.services import thesis_comments

    try:
        return getattr(thesis_comments, fn)(db, *args)
    except thesis_comments.VoteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


class CommentIn(BaseModel):
    body: str = Field(max_length=2000)


class ReportIn(BaseModel):
    reason: str = Field(max_length=20)


class ModerateIn(BaseModel):
    action: str = Field(max_length=20)



def _social_call(fn: str, db: Session, *args) -> dict:
    from app.services import thesis_social

    try:
        return getattr(thesis_social, fn)(db, *args)
    except thesis_social.VoteError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


class CollectionIn(BaseModel):
    name: str = Field(max_length=200)
    description: str = Field(default="", max_length=1000)
    visibility: str = Field(default="private", max_length=20)


class CollectionItemIn(BaseModel):
    collection_id: int


class ProposalIn(BaseModel):
    title: str = Field(max_length=300)
    body: str = Field(max_length=4000)
    section_key: str | None = Field(default=None, max_length=80)


class ProposalDecisionIn(BaseModel):
    action: str = Field(max_length=20)
    note: str = Field(default="", max_length=1000)


# Social de tesis (colecciones, suscripciones/notificaciones, fork,
# propuestas, likes): rutas fijas antes que /{ticker}/... .
@router.get("/social/overview")
def thesis_social_overview(db: Session = Depends(get_db)) -> dict:
    return _social_call("social_overview", db)


@router.get("/social/collections")
def thesis_social_collections(db: Session = Depends(get_db)) -> dict:
    return _social_call("list_collections", db)


@router.post("/social/collections", status_code=201)
def thesis_social_collection_create(payload: CollectionIn, db: Session = Depends(get_db)) -> dict:
    return _social_call("create_collection", db, payload.name, payload.description, payload.visibility)


@router.delete("/social/collections/{collection_id}")
def thesis_social_collection_delete(collection_id: int, db: Session = Depends(get_db)) -> dict:
    return _social_call("delete_collection", db, collection_id)


@router.get("/social/notifications")
def thesis_social_notifications(db: Session = Depends(get_db)) -> dict:
    return _social_call("list_notifications", db)


@router.post("/social/notifications/read")
def thesis_social_notifications_read(db: Session = Depends(get_db)) -> dict:
    return _social_call("mark_notifications_read", db)


@router.post("/social/notifications/{notification_id}/read")
def thesis_social_notification_read(notification_id: int, db: Session = Depends(get_db)) -> dict:
    return _social_call("mark_notifications_read", db, notification_id)


@router.post("/proposals/{proposal_id}/decision")
def thesis_proposal_decision(proposal_id: int, payload: ProposalDecisionIn,
                             db: Session = Depends(get_db)) -> dict:
    return _social_call("decide_proposal", db, proposal_id, payload.action, payload.note)


@router.post("/comments/{comment_id}/like")
def thesis_comment_like(comment_id: int, db: Session = Depends(get_db)) -> dict:
    return _social_call("toggle_comment_like", db, comment_id)


@router.get("/{ticker}/social")
def thesis_social_state(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _social_call("social_state", db, ticker)


@router.post("/{ticker}/social/collection-item")
def thesis_social_collection_add(ticker: str, payload: CollectionItemIn,
                                 db: Session = Depends(get_db)) -> dict:
    return _social_call("add_to_collection", db, ticker, payload.collection_id)


@router.delete("/{ticker}/social/collection-item/{collection_id}")
def thesis_social_collection_remove(ticker: str, collection_id: int,
                                    db: Session = Depends(get_db)) -> dict:
    return _social_call("remove_from_collection", db, ticker, collection_id)


@router.put("/{ticker}/social/subscription")
def thesis_social_subscribe(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _social_call("subscribe", db, ticker)


@router.delete("/{ticker}/social/subscription")
def thesis_social_unsubscribe(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _social_call("unsubscribe", db, ticker)


@router.post("/{ticker}/social/fork", status_code=201)
def thesis_social_fork(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _social_call("fork_thesis", db, ticker)


@router.post("/{ticker}/social/proposals", status_code=201)
def thesis_social_proposal_create(ticker: str, payload: ProposalIn,
                                  db: Session = Depends(get_db)) -> dict:
    return _social_call("create_proposal", db, ticker, payload.title, payload.body, payload.section_key)


# Rutas fijas antes que /{ticker}/...: «comments» no es un ticker.
@router.get("/comments/review")
def thesis_comments_review(db: Session = Depends(get_db)) -> dict:
    return _comment_call("review_queue", db)


@router.post("/comments/{comment_id}/report")
def thesis_comment_report(comment_id: int, payload: ReportIn, db: Session = Depends(get_db)) -> dict:
    return _comment_call("report_comment", db, comment_id, payload.reason)


@router.post("/comments/{comment_id}/moderate")
def thesis_comment_moderate(comment_id: int, payload: ModerateIn, db: Session = Depends(get_db)) -> dict:
    return _comment_call("moderate", db, comment_id, payload.action)


@router.post("/comments/{comment_id}/follow")
def thesis_comment_follow(comment_id: int, db: Session = Depends(get_db)) -> dict:
    return _comment_call("follow_comment_author", db, comment_id)


@router.delete("/comments/{comment_id}/follow")
def thesis_comment_unfollow(comment_id: int, db: Session = Depends(get_db)) -> dict:
    return _comment_call("unfollow_comment_author", db, comment_id)


@router.get("/{ticker}/comments")
def thesis_comments_list(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _comment_call("list_comments", db, ticker)


@router.post("/{ticker}/comment", status_code=201)
def thesis_comment_create(ticker: str, payload: CommentIn, db: Session = Depends(get_db)) -> dict:
    return _comment_call("create_comment", db, ticker, payload.body)


@router.patch("/{ticker}/comment")
def thesis_comment_edit(ticker: str, payload: CommentIn, db: Session = Depends(get_db)) -> dict:
    return _comment_call("edit_comment", db, ticker, payload.body)


@router.delete("/{ticker}/comment")
def thesis_comment_delete(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _comment_call("delete_comment", db, ticker)


@router.get("/{ticker}/votes")
def thesis_votes_summary(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _vote_call("read_votes", db, ticker)


@router.put("/{ticker}/vote")
def thesis_vote_put(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _vote_call("cast_vote", db, ticker)


@router.delete("/{ticker}/vote")
def thesis_vote_delete(ticker: str, db: Session = Depends(get_db)) -> dict:
    return _vote_call("remove_vote", db, ticker)


@router.get("/{ticker}/share")
def thesis_share_state(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Estado del enlace publico activo de la empresa (nunca devuelve el token)."""
    from app.services import thesis_share_service

    company = resolve_company(db, ticker)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return thesis_share_service.link_state(db, company.id)


@router.post("/{ticker}/share", status_code=201)
def thesis_share_create(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Crea un enlace publico para la ultima tesis publicada de la empresa.

    Solo admite tesis `published` que hoy pasen la puerta de publicacion. Al
    crear uno nuevo se revocan los anteriores de la misma empresa: el token en
    claro se muestra una unica vez.
    """
    from app.services import thesis_share_service

    thesis = ThesisService().latest_published(db, ticker)
    if thesis is None:
        raise HTTPException(status_code=404, detail="No published thesis for ticker")
    if thesis_withheld_reason(db, thesis):
        raise HTTPException(status_code=409, detail="Thesis is not publishable")
    token, link = thesis_share_service.create_link(db, thesis)
    return {
        "token": token,
        "path": f"/t/{token}",
        "created_at": link.created_at,
    }


@router.delete("/{ticker}/share")
def thesis_share_revoke(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Revoca todos los enlaces publicos de la empresa (idempotente)."""
    from app.services import thesis_share_service

    company = resolve_company(db, ticker)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return {"revoked": thesis_share_service.revoke_for_company(db, company.id)}


@public_router.get("/share/{token}")
def public_thesis_share(token: str) -> dict:
    """Tesis publica por token: sin identidad firmada, con limite por IP.

    Abre su propia sesion porque el token resuelve el tenant. Responde 404
    identico para token desconocido, revocado o no publicable.
    """
    from app.core.database import SessionLocal
    from app.services.thesis_share_service import public_payload

    db = SessionLocal()
    try:
        payload = public_payload(db, token)
    finally:
        db.close()
    if payload is None:
        raise ui_error(404, "thesis_share_not_found")
    return payload


@router.get("/{ticker}/latest", response_model=ThesisOut)
def latest_thesis(ticker: str, db: Session = Depends(get_db)) -> dict:
    service = ThesisService()
    thesis = service.latest(db, ticker)
    shared = False
    if thesis is None:
        # Solo sin ninguna version propia se sirve la publicada por otro
        # tenant en solo lectura. Antes bastaba no tener publicada propia:
        # un borrador propio quedaba tapado por la compartida, la ficha
        # ocultaba Aprobar/Rechazar (shared) y el borrador no se podia
        # publicar nunca desde la UI. La cartera, watchlist, notas y
        # alertas no se comparten.
        shared_thesis = service.latest_shared_published(db, ticker)
        if shared_thesis is not None:
            thesis = shared_thesis
            shared = True
    if not thesis:
        raise HTTPException(status_code=404, detail="No thesis for ticker")
    # Senal de frescura: hay datos mas nuevos que esta version (hechos,
    # precios, noticias o documentos) -> conviene regenerar la tesis.
    latest_data_at = service.data_freshness(db, thesis.company_id, as_of=thesis.updated_at)
    stale = latest_data_at is not None and latest_data_at > thesis.updated_at
    payload = withhold_thesis_payload(
        ThesisOut.model_validate(thesis).model_dump(),
        thesis,
        None if shared else thesis_withheld_reason(db, thesis),
    )
    payload["shared"] = shared
    payload["stale"] = stale
    payload["latest_data_at"] = latest_data_at
    # Motor de valoracion: avisa si el codigo del motor cambio desde que se
    # genero esta version (None = tesis anterior a esta señal, sin afirmar).
    payload["engine_stale"] = engine_stale(thesis.valuation_basis)
    payload["engine_version"] = (thesis.valuation_basis or {}).get("engine_version")
    payload["missing_inputs"] = [] if shared else latest_missing_inputs(db, thesis.company_id)
    payload["inputs_provenance"] = (
        [] if shared else latest_inputs_provenance(db, thesis.company_id, thesis.valuation_basis)
    )
    return payload


@router.get("/{ticker}/latest-published", response_model=ThesisOut | None)
def latest_published_thesis(ticker: str, db: Session = Depends(get_db)) -> dict | None:
    """Última tesis publicada del espacio actual, sin paginar borradores."""
    tenant_id = session_tenant_id(db)
    if tenant_id is None:
        raise HTTPException(status_code=403, detail="Workspace unavailable")
    company = resolve_company(db, ticker)
    if company is None:
        return None
    thesis = db.scalar(
        select(ThesisVersion)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.company_id == company.id,
            ThesisVersion.status == "published",
        )
        .order_by(desc(ThesisVersion.version))
        .limit(1)
    )
    if thesis is None:
        return None
    return withhold_thesis_payload(
        ThesisOut.model_validate(thesis).model_dump(), thesis, thesis_withheld_reason(db, thesis),
    )


@router.get("/{ticker}/experts", response_model=ExpertThesisOut | None)
def latest_expert_thesis(
    ticker: str,
    db: Session = Depends(get_db),
    run: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> ExpertThesisOut | None:
    """Última tesis guardada del equipo de expertos y un historial corto de las anteriores (404 sin flag).

    Con ``?run=N`` abre entera esa corrida anterior (solo las tuyas, de este
    ticker y completadas; si no, 404) y el historial trae las demás.
    """
    from app.core.config import get_settings
    from app.core.i18n import current_language
    from app.services.expert_team import view as expert_view

    if not get_settings().expert_team_enabled:
        raise HTTPException(status_code=404, detail="Expert team is off")
    # /run y /job ya usan el símbolo del catálogo. Conservar el símbolo
    # literal para informes históricos si la empresa dejó de estar en él.
    company = resolve_company(db, ticker)
    symbol = company.ticker if company is not None else ticker
    found = expert_view.expert_thesis_runs(db, symbol, expert_view.HISTORY_LIMIT + 1)
    if run is not None:
        chosen = expert_view.expert_thesis_run(db, symbol, run)
        if chosen is None:
            raise HTTPException(status_code=404, detail="Expert thesis run not found")
        others = [item for item in found if item[0].id != run][: expert_view.HISTORY_LIMIT]
        is_latest = bool(found) and found[0][0].id == run
        return expert_view.thesis_view(chosen[0], chosen[1], current_language(), others, is_latest=is_latest)
    if not found:
        return None
    (latest, result), earlier = found[0], found[1:]
    return expert_view.thesis_view(latest, result, current_language(), earlier)


@router.post("/{ticker}/experts/run", status_code=202)
def run_expert_team(ticker: str, db: Session = Depends(get_db)) -> dict:
    """«Generar con expertos»: encola el panel en segundo plano (404 sin flag).

    Antes el panel solo se podía leer: nada en la UI disparaba
    ExpertTeamThesisWorkflow y en producción no constaba ni una corrida
    (A21). Una corrida activa del mismo tenant y ticker se reutiliza.
    """
    from app.core.config import get_settings
    from app.services.expert_team import job as expert_job

    if not get_settings().expert_team_enabled:
        raise HTTPException(status_code=404, detail="Expert team is off")
    company = resolve_company(db, ticker)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    run, created = expert_job.enqueue(db, company.ticker)
    return {"job": expert_job.job_payload(run), "created": created}


@router.get("/{ticker}/experts/job")
def latest_expert_team_job(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Estado honesto de la última corrida del panel (sin ETA; 404 sin flag)."""
    from app.core.config import get_settings
    from app.services.expert_team import job as expert_job

    if not get_settings().expert_team_enabled:
        raise HTTPException(status_code=404, detail="Expert team is off")
    company = resolve_company(db, ticker)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    return {"job": expert_job.job_payload(expert_job.latest_run(db, company.ticker))}


@router.get("/{ticker}/versions", response_model=list[ThesisOut])
def thesis_versions(
    ticker: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    published_version_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> list[dict]:
    company = resolve_company(db, ticker)
    if not company:
        if published_version_id is not None:
            return []
        raise HTTPException(status_code=404, detail="Company not found")
    statement = select(ThesisVersion).where(ThesisVersion.company_id == company.id)
    if published_version_id is not None:
        # Lectura fijada desde Fuentes. Antes de paginar y sin fallback a la
        # última, la compartida ni un borrador de igual número de versión.
        tenant_id = session_tenant_id(db)
        if tenant_id is None:
            return []
        statement = statement.where(
            ThesisVersion.id == published_version_id,
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.status == "published",
        )
    versions = list(
        db.scalars(
            statement.order_by(desc(ThesisVersion.version))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    reasons = thesis_withheld_reasons(db, versions)
    if published_version_id is not None and any(reasons.values()):
        # Misma respuesta que si no existiera; ni siquiera los metadatos
        # archivados son necesarios para leer una tesis retenida.
        return []
    return [withhold_thesis_payload(ThesisOut.model_validate(row).model_dump(), row, reasons[row.id])
            for row in versions]


@router.get("/{ticker}/history", response_model=ThesisHistoryOut,
                    response_model_exclude_unset=True)
def thesis_history(ticker: str, db: Session = Depends(get_db)) -> dict:
    """Historial de versiones/aprobaciones: que cambio, cuando y con que resultado.

    Solo lectura de lo persistido (versions + diffs + auditoria de la
    decision). La revision muestra version, resultado y fecha; el actor
    queda en el registro interno y no sale ni aqui ni en enlaces publicos.
    """
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    # count = total real de versiones, no len(items): la lista va topada a
    # 50 y la ficha enseñaba «50 versiones» junto a una última v75 (ASTS,
    # auditoría 15-dic-2026). La lista sigue topada; el total no.
    total_versions = db.scalar(
        select(func.count()).select_from(ThesisVersion)
        .where(ThesisVersion.company_id == company.id)
    ) or 0
    versions = list(
        db.scalars(
            select(ThesisVersion)
            .where(ThesisVersion.company_id == company.id)
            .order_by(desc(ThesisVersion.version))
            .limit(51)
        ).all()
    )
    # La version 51 solo sirve de anterior para derivar el diff de la 50.
    previous_by_id = {
        version.id: versions[index + 1] if index + 1 < len(versions) else None
        for index, version in enumerate(versions)
    }
    versions = versions[:50]
    diffs = {
        diff.to_version_id: diff
        for diff in db.scalars(
            select(ThesisDiff).where(ThesisDiff.company_id == company.id)
        ).all()
        if diff.to_version_id is not None
    }
    # Histórico del valor razonable: cada versión declara su valor esperado
    # y escenarios tal como quedaron persistidos, y el cambio frente a la
    # anterior. Es un archivo fechado por versión, no análisis actual: la
    # puerta de publicación no borra la cifra histórica (sin ella no hay
    # histórico que explicar), pero viaja como withheld_reason para que la
    # ficha la rotule archivada cuando el modelo vigente no la respalda.
    reviews = review_by_version(db, [v.id for v in versions])
    withheld = thesis_withheld_reasons(db, versions + [
        v for v in previous_by_id.values() if v is not None
    ])
    items = []
    for version in versions:
        diff = diffs.get(version.id)
        reason = withheld.get(version.id)
        previous = previous_by_id.get(version.id)
        change_pct = (
            _pct_change(previous.expected_value, version.expected_value)
            if previous is not None
            else None
        )
        if diff:
            diff_payload = {
                "change_summary": diff.change_summary,
                "affected_assumptions": diff.affected_assumptions,
                "rating_changed": diff.rating_changed,
                "created_at": diff.created_at.isoformat(),
                "fair_value_change_pct": change_pct,
            }
        else:
            derived = derived_thesis_diff(previous, version)
            diff_payload = (
                {**derived, "fair_value_change_pct": change_pct}
                if derived is not None
                else None
            )
        items.append(
            {
                "id": version.id,
                "version": version.version,
                "status": version.status,
                "rating": version.rating,
                "red_team_score": version.red_team_score,
                "data_confidence_score": version.data_confidence_score,
                "created_at": version.created_at.isoformat(),
                "updated_at": version.updated_at.isoformat(),
                "valuation": {
                    "expected_value": _as_float(version.expected_value),
                    "bear_value": _as_float(version.bear_value),
                    "base_value": _as_float(version.base_value),
                    "bull_value": _as_float(version.bull_value),
                    "current_price": _as_float(version.current_price),
                    "margin_of_safety": _guarded_history_margin(version),
                    "currency": company.currency,
                    "valuation_basis": version.valuation_basis,
                    "withheld_reason": reason,
                },
                "diff": diff_payload,
                "review": reviews.get(version.id),
            }
        )
    latest_at = versions[0].created_at.isoformat() if versions else None
    return {
        "ticker": company.ticker,
        "count": total_versions,
        "history": items,
        "data_as_of": latest_at,
        "provenance": provenance(
            "Base de datos de GerarAI",
            SourceKind.INTERNAL,
            coverage=Coverage.OK if versions else Coverage.UNAVAILABLE,
            note="Historial calculado desde versiones y diffs persistidos; sin actores inventados.",
        ),
    }


def _as_float(value) -> float | None:
    return float(value) if value is not None else None


def _guarded_history_margin(version) -> float | None:
    """Margen del historial: fuera de banda 0,2x-5x no sale la cifra cruda."""
    from app.valuation.margin_convention import guarded_stored_margin

    margin, _reason = guarded_stored_margin(_as_float(version.margin_of_safety))
    return margin


def _pct_change(old, new) -> float | None:
    if old in (None, 0) or new is None:
        return None
    return (float(new) - float(old)) / abs(float(old)) * 100


def derived_thesis_diff(previous, current) -> dict | None:
    """Diff determinista entre dos versiones consecutivas (nada lo persiste hoy).

    Solo compara campos guardados: calificacion, escenarios y puntuaciones. Sin
    version anterior no hay diff (primera version)."""
    if previous is None:
        return None
    parts: list[str] = []
    rating_changed = previous.rating != current.rating
    if rating_changed:
        parts.append("cambia la calificación")
    for label, old, new in (
        ("valor esperado", getattr(previous, "expected_value", None),
         getattr(current, "expected_value", None)),
        ("bajista", previous.bear_value, current.bear_value),
        ("base", previous.base_value, current.base_value),
        ("alcista", previous.bull_value, current.bull_value),
    ):
        change = _pct_change(old, new)
        if change is not None and abs(change) >= 0.5:
            prefix = "" if label == "valor esperado" else "escenario "
            parts.append(f"{prefix}{label} {change:+.1f} %".replace(".", ","))
    for label, old, new in (
        ("confianza de datos", previous.data_confidence_score, current.data_confidence_score),
        ("cobertura de fuentes", previous.source_coverage_score, current.source_coverage_score),
        ("red team", previous.red_team_score, current.red_team_score),
    ):
        if old != new:
            parts.append(f"{label} {old} → {new}")
    summary = (
        "Cambios frente a la versión anterior: " + "; ".join(parts) + "."
        if parts
        else "Sin cambios materiales (±0,5 %) en calificación, valor esperado, escenarios ni puntuaciones frente a la versión anterior."
    )
    return {
        "change_summary": summary,
        "affected_assumptions": [],
        "rating_changed": rating_changed,
        "created_at": current.created_at.isoformat(),
        "derived": True,
    }


@router.get("/{ticker}/memo.md", response_class=PlainTextResponse)
def thesis_memo(
    ticker: str,
    published: bool = Query(False),
    draft: bool = Query(False),
    pdf: bool = Query(False),
    db: Session = Depends(get_db),
    draft_version: Annotated[int | None, Query(ge=1, le=2_147_483_647)] = None,
) -> PlainTextResponse:
    """Memo Markdown descargable de la ultima tesis persistida.

    Con ``published=1`` la version es la ultima PUBLICADA (regla vigente: un
    borrador no enseña cifras ni margen); sin el parametro se conserva el
    comportamiento historico (ultima version, sea cual sea su estado).
    ``draft=1`` devuelve la version de borrador sin veredicto, hipotesis,
    resumen, valoracion ni secciones (ver ``build_memo_markdown``).
    La descarga es del propio usuario: lleva su posición y peso en cartera
    y la última corrida del grupo de expertos (anexo vivo fechado, borrador).
    ``pdf=1`` añade además los metadatos estructurados de portada que consume
    el maquetador PDF del frontend (no van en el .md que descarga el usuario).
    """
    service = ThesisService()
    company = None
    if draft_version is not None:
        if not draft or published:
            raise HTTPException(status_code=400, detail="draft_version requires draft mode")
        tenant_id = session_tenant_id(db)
        company = resolve_company(db, ticker) if tenant_id is not None else None
        thesis = db.scalar(
            select(ThesisVersion).where(
                ThesisVersion.tenant_id == tenant_id,
                ThesisVersion.company_id == company.id,
                ThesisVersion.version == draft_version,
            )
        ) if company else None
        if not thesis:
            raise HTTPException(status_code=404, detail="Draft version not found")
        if thesis.status == "published":
            raise HTTPException(status_code=409, detail="Requested version is no longer a draft")
    elif published:
        company = resolve_company(db, ticker)
        thesis = (
            db.scalar(
                select(ThesisVersion)
                .where(
                    ThesisVersion.company_id == company.id,
                    ThesisVersion.status == "published",
                )
                .order_by(desc(ThesisVersion.version))
                .limit(1)
            )
            if company
            else None
        )
        if thesis is None:
            raise HTTPException(status_code=404, detail="No published thesis for ticker")
    else:
        thesis = service.latest(db, ticker)
    if not thesis:
        raise HTTPException(status_code=404, detail="No thesis for ticker")
    company = company or resolve_company(db, ticker)
    latest_data_at = service.data_freshness(db, thesis.company_id, as_of=thesis.updated_at)
    stale = latest_data_at is not None and latest_data_at > thesis.updated_at
    from app.core.i18n import generation_language

    # Idioma guardado / de la peticion (Ajustes): andamiaje del memo en ingles.
    language = generation_language(db)
    markdown = build_memo_markdown(
        db, company, thesis, stale=stale, latest_data_at=latest_data_at, draft=draft,
        language=language, engine_stale=engine_stale(getattr(thesis, "valuation_basis", None)),
        include_position=True, include_expert_panel=True, pdf_metadata=pdf,
    )
    prefix = "thesis" if language == "en" else "tesis"
    headers = {"Content-Disposition": f'attachment; filename="{prefix}-{company.ticker.lower()}-v{thesis.version}.md"'}
    if draft_version is not None:
        headers["X-Thesis-Draft-Version"] = str(thesis.version)
    return PlainTextResponse(markdown, media_type="text/markdown; charset=utf-8", headers=headers)


def _audio_context(db: Session, ticker: str, version: int | None = None) -> tuple[str, str]:
    """(key, texto hablable) de la version que corresponde locutar.

    Por defecto suena la ultima tesis PUBLICADA vigente: un borrador nunca
    se locuta solo por ser la ultima version (v13 borrador no tapa a v11
    publicada). Sin publicada hay 404. Con ``version=N`` se pide una version
    concreta; si no esta publicada se mantiene el modo borrador del memo
    (sin veredicto ni cifras).
    """
    service = ThesisService()
    if version is None:
        thesis = service.latest_published(db, ticker)
        if not thesis:
            raise HTTPException(status_code=404, detail="No published thesis for ticker")
    else:
        thesis = service.by_version(db, ticker, version)
        if not thesis:
            raise HTTPException(status_code=404, detail=f"No thesis version {version} for ticker")
    company = resolve_company(db, ticker)
    latest_data_at = service.data_freshness(db, thesis.company_id, as_of=thesis.updated_at)
    stale = latest_data_at is not None and latest_data_at > thesis.updated_at
    # Un borrador no puede locutar veredicto, margen de seguridad ni valoracion:
    # mismo modo borrador que memo.md?draft=1.
    is_draft = (thesis.status or "draft") != "published"
    markdown = build_memo_markdown(
        db, company, thesis, stale=stale, latest_data_at=latest_data_at, draft=is_draft,
        engine_stale=engine_stale(getattr(thesis, "valuation_basis", None)),
    )
    text = thesis_audio_service.memo_to_speech_text(markdown, ticker=company.ticker, version=thesis.version)
    key = thesis_audio_service.audio_key(
        company.ticker,
        thesis.version,
        tenant_id=thesis.tenant_id,
        draft=is_draft,
        data_day=thesis_audio_service.data_day(latest_data_at),
    )
    # Never serve a previously cached narration of the archived valuation.
    if thesis_withheld_reason(db, thesis):
        key += "-withheld-v1"
    return key, text


@router.get("/{ticker}/audio/status", response_model=ThesisAudioStatusOut,
                    response_model_exclude_unset=True)
def thesis_audio_status(
    ticker: str,
    version: int | None = Query(None, ge=1),
    db: Session = Depends(get_db),
) -> dict:
    """Estado del audio: ready | pending | missing | unavailable | error.

    Por defecto, de la ultima tesis PUBLICADA; si no hay ninguna devuelve
    ``missing`` (no 404) para que la ficha muestre «sin audio» en vez de un
    error. ``?version=N`` consulta una version concreta (404 si no existe).
    """
    try:
        key, _ = _audio_context(db, ticker, version)
    except HTTPException as exc:
        if version is None and exc.status_code == 404:
            return {"state": "missing", "key": None}
        raise
    return {**thesis_audio_service.status_info(key), "key": key}


@router.post("/{ticker}/audio", status_code=202)
def thesis_audio_generate(
    ticker: str,
    version: int | None = Query(None, ge=1),
    db: Session = Depends(get_db),
) -> dict:
    """Encola la generacion (idempotente); si ya esta listo devuelve ready.

    Por defecto genera la ultima PUBLICADA (404 si no hay: nunca se locuta
    un borrador por omision). ``?version=N`` genera esa version; una no
    publicada suena en modo borrador, sin veredicto ni cifras.
    """
    key, text = _audio_context(db, ticker, version)
    current = thesis_audio_service.status(key)
    if current in ("ready", "pending"):
        # Una sintesis a la vez por tesis: no se reencola mientras haya una en curso.
        return {"state": current, "key": key}
    state = thesis_audio_service.start(key, text)
    if state == "unavailable":
        raise HTTPException(status_code=503, detail="Servicio de audio no disponible")
    return {"state": state, "key": key}


@router.get("/{ticker}/audio", response_class=Response, responses=download_responses("audio/mpeg"))
def thesis_audio(
    ticker: str,
    version: int | None = Query(None, ge=1),
    db: Session = Depends(get_db),
) -> Response:
    """El mp3 cacheado; 404 si aun no esta generado o la version no existe.

    Misma seleccion que POST: ultima PUBLICADA por defecto, ``?version=N``
    para una concreta.
    """
    key, _ = _audio_context(db, ticker, version)
    data = thesis_audio_service.fetch_mp3(key)
    if data is None:
        raise HTTPException(status_code=404, detail="Audio no generado")
    return Response(
        content=data,
        media_type="audio/mpeg",
        headers={"Cache-Control": "private, max-age=3600", "Content-Disposition": f'inline; filename="{key}.mp3"'},
    )


@router.get("/{ticker}/graph", response_model=ThesisGraphOut)
def thesis_graph(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        thesis, nodes, edges = ThesisGraphService().read(db, company)
    except ValueError as exc:
        if _unknown_ticker(exc):
            raise HTTPException(status_code=404, detail="Company not found") from exc
        raise _safe_generate_error(exc) from exc
    return {
        "ticker": company.ticker,
        "thesis_version_id": thesis.id,
        "nodes": nodes,
        "edges": edges,
    }


@router.post("/{ticker}/graph/refresh", response_model=ThesisGraphOut)
def refresh_thesis_graph(ticker: str, db: Session = Depends(get_db)) -> dict:
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    try:
        thesis, nodes, edges = ThesisGraphService().build(db, company)
    except ValueError as exc:
        if _unknown_ticker(exc):
            raise HTTPException(status_code=404, detail="Company not found") from exc
        raise _safe_generate_error(exc) from exc
    return {
        "ticker": company.ticker,
        "thesis_version_id": thesis.id,
        "nodes": nodes,
        "edges": edges,
    }


@router.post("/{ticker}/debate")
async def debate_thesis_endpoint(
    ticker: str,
    db: Session = Depends(get_db),
    thesis_version_id: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
) -> dict:
    """Debate bull/bear sobre la última tesis y persiste el veredicto.

    Sin LLM gratuito se devuelve 503, nunca se persiste un debate inventado.
    Si el upsert falla, se devuelve el debate con persisted=False.
    """
    from app.services.thesis_debate_service import debate_thesis

    # Lecturas sqlalchemy sincronas fuera del event loop (el debate LLM si
    # es async real y se queda awaitado).
    thesis = await run_in_threadpool(ThesisService().latest, db, ticker)
    if not thesis:
        raise HTTPException(status_code=404, detail="No thesis for ticker")
    if thesis_version_id is not None and thesis.id != thesis_version_id:
        raise HTTPException(status_code=409, detail="Displayed thesis version is stale")
    reason = await run_in_threadpool(thesis_withheld_reason, db, thesis)
    if reason:
        raise HTTPException(status_code=409, detail=archived_thesis_notice(thesis, reason))
    company = await run_in_threadpool(resolve_company, db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    import asyncio

    from app.llm.errors import LLMError
    from app.llm.free_interactive import FreeLLMUnavailable, create_free_interactive_provider
    from app.services.budget import BudgetExceededError

    try:
        # One deadline for bull, bear, judge and output-guard retries together.
        result = await asyncio.wait_for(debate_thesis(
            company.ticker,
            thesis.thesis_markdown or thesis.executive_summary or "",
            provider=create_free_interactive_provider(),
            use_jev=False,  # Jev is metered, not part of the zero-cost chain.
            strict_provider=True,
            db=db,
        ), timeout=45)
    except FreeLLMUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except TimeoutError:
        raise ui_error(503, "debate_timeout") from None
    except BudgetExceededError:
        raise ui_error(503, "llm_budget_exhausted") from None
    except (LLMError, ValueError):
        raise ui_error(503, "debate_invalid_response") from None
    def _persist_verdict() -> bool:
        try:
            section = db.scalar(
                select(ThesisSection).where(
                    ThesisSection.thesis_version_id == thesis.id,
                    ThesisSection.section_key == "thesis_debate",
                )
            )
            if section is None:
                section = ThesisSection(
                    thesis_version_id=thesis.id,
                    company_id=company.id,
                    section_key="thesis_debate",
                    title="Thesis debate (bull vs bear)",
                    status="published",
                    order_index=999,
                )
                db.add(section)
            section.body = f"VEREDICTO: {result['verdict']} | {result['verdict_rationale']}"
            section.metadata_ = {
                "bull_case": result["bull_case"],
                "bear_case": result["bear_case"],
                "verdict": result["verdict"],
                "verdict_rationale": result["verdict_rationale"],
                "llm_calls": result["llm_calls"],
                "degraded": result["degraded"],
                "model": result["model"],
            }
            db.commit()
            return True
        except Exception:  # noqa: BLE001 — el debate ya existe; persistir es best-effort
            db.rollback()
            return False

    # El upsert del veredicto es escritura sqlalchemy sincrona: hilo del pool.
    persisted = await run_in_threadpool(_persist_verdict)
    return {
        "ticker": company.ticker,
        "thesis_version_id": thesis.id,
        "persisted": persisted,
        **result,
    }


class ThesisApproveRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    # Version exacta que la UI estaba mostrando: sin ella no hay aprobacion
    # (422), nunca se sustituye por «la ultima que exista al llegar».
    thesis_version_id: int = Field(gt=0)
    actor: str = Field(default="user", min_length=1, max_length=160)


class InvalidationRuleIn(BaseModel):
    metric: str = Field(..., max_length=130)
    operator: Literal[">", "<", ">=", "<=", "==", "!="]
    threshold: float | str
    description: str | None = Field(default=None, max_length=300)


class InvalidationRulesRequest(BaseModel):
    rules: list[InvalidationRuleIn] = Field(default_factory=list, max_length=20)


@router.put("/{ticker}/invalidation-rules")
def set_invalidation_rules(
    ticker: str, payload: InvalidationRulesRequest, db: Session = Depends(get_db)
) -> dict:
    """Guarda los criterios MEDIBLES de invalidacion en la ultima tesis.

    Cada criterio (metrica, operador, umbral) queda vigilado por el evaluador
    de alertas: cuando se cumple, llega un aviso. Lista vacia = sin criterios
    (las reglas de aviso derivadas se desactivan). Los criterios se conservan
    al regenerar la tesis.
    """
    from app.services.thesis_invalidation_rules import (
        describe_rule,
        normalize_rules,
        sync_thesis_rules,
    )

    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    thesis = db.scalar(
        select(ThesisVersion)
        .where(ThesisVersion.company_id == company.id)
        .order_by(desc(ThesisVersion.version))
        .limit(1)
    )
    if thesis is None:
        raise HTTPException(status_code=404, detail="No thesis for ticker")
    try:
        rules = normalize_rules([rule.model_dump() for rule in payload.rules])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    thesis.invalidation_rules = rules or None
    # Guardar incluso [] es una decision manual: no volver a derivar reglas
    # en la siguiente regeneracion. No inferir autoria de la descripcion.
    thesis.valuation_basis = {
        **(thesis.valuation_basis or {}), "invalidation_rules_origin": "user",
    }
    db.flush()
    alert_rules = sync_thesis_rules(db, company)
    db.commit()
    return {
        "ticker": company.ticker,
        "thesis_version_id": thesis.id,
        "version": thesis.version,
        "invalidation_rules": [{**rule, "label": describe_rule(rule)} for rule in rules],
        "alert_rule_ids": [rule.id for rule in alert_rules],
    }


@router.post("/{ticker}/approve")
def approve_thesis(ticker: str, payload: ThesisApproveRequest, db: Session = Depends(get_db)) -> dict:
    """Aprueba o rechaza la version exacta que la UI estaba viendo.

    El cuerpo trae el id de esa version y la transicion lo comprueba: si
    entre abrirla y confirmar entro una version nueva, la vista quedo
    superada y se devuelve 409 sin publicar otra version ni registrar
    auditoria de aprobacion. Hay que revisar la nueva y confirmar sobre
    ella. El actor de la auditoria es el principal autenticado, nunca el
    cuerpo.
    """
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    thesis = db.scalar(
        select(ThesisVersion).where(
            ThesisVersion.id == payload.thesis_version_id,
            ThesisVersion.company_id == company.id,
        )
    )
    if thesis is None:
        raise HTTPException(status_code=404, detail="No thesis for ticker")
    latest = db.scalar(
        select(ThesisVersion)
        .where(ThesisVersion.company_id == company.id)
        .order_by(desc(ThesisVersion.version))
        .limit(1)
    )
    if latest is not None and latest.id != thesis.id:
        raise HTTPException(
            status_code=409,
            detail=(
                f"thesis v{thesis.version} is stale: v{latest.version} exists. "
                "Review the current version before deciding."
            ),
        )
    # Delegate to the same transition function the Telegram poller uses. The
    # route used to assign `thesis.status = payload.decision` directly, with no
    # state check and a different vocabulary, so an `insufficient_data` or
    # `draft_failed_audit` version could be marked approved while its own memo
    # said "NO VALUATION".
    side_effects: dict = {}
    try:
        thesis = apply_approval_decision(
            db,
            thesis.id,
            DECISION_APPROVE if payload.decision == "approved" else DECISION_REJECT,
            via="api",
            out=side_effects,
            # Identidad del principal autenticado (get_db), no payload.actor.
            actor=str(db.info["user_id"]) if db.info.get("user_id") else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.refresh(thesis)
    _logger.info(
        "thesis %s v%s %s by actor=%s", company.ticker, thesis.version, payload.decision, payload.actor
    )
    return {
        "ticker": company.ticker,
        "thesis_version_id": thesis.id,
        "version": thesis.version,
        "status": thesis.status,
        "decision": payload.decision,
        "actor": payload.actor,
        "approved_at": thesis.updated_at.isoformat(),
        "telegram_auto_approval": "future",
        # Resultado real del indexado en la Biblioteca (RAG): indexed /
        # unchanged / removed / none / failed. Nunca inventado por la UI.
        "knowledge_sync": side_effects.get("knowledge_sync"),
        # Sello Lean 4 (Fase 1, tras flag): sealed con el sello persistido o
        # not_sealed con el motivo; None con el flag apagado.
        "lean_seal": side_effects.get("lean_seal"),
        "provenance": provenance(
            "Base de datos de GerarAI",
            SourceKind.INTERNAL,
            coverage=Coverage.OK,
            note="Transicion de estado manual; sin aprobacion automatica por Telegram.",
        ),
    }


@router.get("/{ticker}/change-preview", response_model=ThesisChangePreviewOut)
def thesis_change_preview(ticker: str, db: Session = Depends(get_db)) -> dict:
    """«Que cambio y por que» frente a la publicada, antes de regenerar.

    Compara la foto de hechos oficiales de la version publicada con los
    hechos oficiales vivos (valor/periodo/fuente) y lista las afirmaciones
    afectadas u obsoletas. Determinista, sin LLM. Sin foto registrada lo
    declara; no reconstruye la base con datos actuales.
    """
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return change_preview(db, company)


@router.get("/{ticker}/versions/{thesis_version_id}/package.zip", response_class=Response, responses=download_responses("application/zip"))
def thesis_version_package(
    ticker: str, thesis_version_id: int, db: Session = Depends(get_db)
) -> Response:
    """Paquete privado verificable fijado a una version publicada.

    Solo la version pedida y solo del tenant de la sesion: otro usuario
    recibe 404, igual que si no existiera. ZIP determinista con manifiesto
    SHA-256 (ver obsidian_export.build_version_package_zip).
    """
    company = resolve_company(db, ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    thesis = db.scalar(
        select(ThesisVersion).where(
            ThesisVersion.id == thesis_version_id,
            ThesisVersion.company_id == company.id,
        )
    )
    if thesis is None:
        raise HTTPException(status_code=404, detail="No thesis for ticker")
    try:
        content = build_version_package(db, company, thesis)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="gerarai-tesis-{company.ticker}'
                f'-v{thesis.version}-paquete.zip"'
            ),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/generate-async", status_code=202, dependencies=[Depends(enforce_new_account_thesis_quota)])
def generate_thesis_async(payload: ThesisGenerateRequest, db: Session = Depends(get_db)) -> dict:
    """Enqueue background thesis generation (durable job envelope).

    Returns 202 with the job state; poll GET /api/thesis/jobs/{id} for honest
    phase progress. Re-posting the same ticker+force while active returns the
    existing job (idempotent).
    """
    from app.services.thesis_job_service import enqueue_generation, job_payload

    run, _created = enqueue_generation(
        db, payload.ticker, payload.force_new_version, payload.request_id
    )
    return job_payload(run)


@router.get("/jobs/{run_id}", response_model=ThesisJobStatusOut)
def thesis_job_status(run_id: int, db: Session = Depends(get_db)) -> dict:
    from app.models.entities import WorkflowRun
    from app.services.thesis_job_service import WORKFLOW_NAME, job_payload

    run = db.get(WorkflowRun, run_id)
    if run is None or run.workflow_name != WORKFLOW_NAME:
        raise HTTPException(status_code=404, detail="Job not found")
    return job_payload(run)


@router.get("/jobs", response_model=ThesisLatestJobOut)
def latest_thesis_job(ticker: str = Query(min_length=1, max_length=20), db: Session = Depends(get_db)) -> dict:
    """Recover the user's latest active/completed generation after navigation."""
    from app.services.thesis_job_service import job_payload, latest_generation

    run = latest_generation(db, ticker, active_only=True) or latest_generation(db, ticker)
    return {"job": job_payload(run) if run is not None else None}

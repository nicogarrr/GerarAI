import logging
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field, HttpUrl, TypeAdapter, ValidationError, field_validator
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.download_responses import download_responses
from app.core.database import get_db
from app.core.errors import safe_detail
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import (
    Company,
    InvestmentPrinciple,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
    ProcessingJob,
    ThesisVersion,
)
from app.schemas import ChatPageContext
from app.services.brain_service import resolve_page_context
from app.services.document_ingestion_service import MAX_DOCUMENT_BYTES, DocumentOCRBusy
from app.services.knowledge_library_service import (
    KNOWLEDGE_DOCUMENT_TYPES,
    KnowledgeCollectionExistsError,
    KnowledgeLibraryService,
    KnowledgeUploadDuplicateError,
    normalize_knowledge_ticker,
)
from app.services.retrieval_diagnostics import log_route_outcome

router = APIRouter()

_logger = logging.getLogger(__name__)

KnowledgeLanguage = Literal["en", "es"]

_source_url_adapter: TypeAdapter[HttpUrl] = TypeAdapter(HttpUrl)


def _ref_error(status_code: int, message: str, exc: Exception) -> HTTPException:
    """Error genérico con referencia logueada (sin filtrar internos)."""
    ref = uuid4().hex[:8]
    _logger.exception("%s (ref=%s)", message, ref)
    return HTTPException(status_code=status_code, detail=f"{message} (ref {ref})")


def validate_upload_metadata(
    *, document_type: str, language: str, source_url: str | None
) -> tuple[str, str, str | None]:
    """Whitelist de ingesta: tipo cerrado, idioma cerrado, URL válida.

    Lanza ``ValueError`` con mensaje fijo (apto para 400) en cualquier
    rechazo; nunca incluye el valor ofensivo completo.
    """
    if document_type not in KNOWLEDGE_DOCUMENT_TYPES:
        raise ValueError("Unsupported knowledge document type")
    normalized_language = (language or "").strip().lower()
    if normalized_language not in ("en", "es"):
        raise ValueError("Unsupported knowledge language")
    validated_url: str | None = None
    if source_url:
        try:
            validated_url = str(_source_url_adapter.validate_python(source_url.strip()))
        except ValidationError as exc:
            raise ValueError("Invalid knowledge source_url") from exc
        # La cota se mide sobre la URL FINAL: la normalizacion ALARGA
        # ('/' final, IDN -> punycode) y HttpUrl solo corta en 2083, asi que
        # una entrada de <=1000 chars puede guardar >1000 y romper el INSERT
        # de KnowledgeDocument.source_url (String(1000)) en Postgres.
        if len(validated_url) > 1000:
            raise ValueError("Invalid knowledge source_url")
    return document_type, normalized_language, validated_url


class LibraryQuestion(BaseModel):
    model: Literal["hy4-flash-free"] | None = None
    question: str = Field(min_length=3, max_length=1200)
    scope: Literal["letters", "library"] = "letters"
    author: str | None = Field(default=None, max_length=240)
    document_id: int | None = Field(default=None, ge=1)
    collection_id: int | None = Field(default=None, ge=1)
    # Filtro por empresa (W-G7): solo doctrina de documentos enlazados a
    # este ticker. Se normaliza (strip + upper) antes de recuperar.
    ticker: str | None = Field(default=None, max_length=32)
    mode: Literal["respuesta", "analisis"] = "respuesta"
    page: ChatPageContext | None = None


@router.post("/chat")
async def chat_library(payload: LibraryQuestion, db: Session = Depends(get_db)) -> dict:
    # La recuperación SQL/vector va en un hilo. La sesión solo se usa allí hasta terminar.
    from app.services.async_bridge import run_from_any_context
    from app.services.knowledge_chat import ask_library

    fields = payload.model_dump()
    page_context = await run_in_threadpool(resolve_page_context, db, payload.page)
    fields.pop("page", None)
    model = fields.pop("model", None)
    # El ticker llega como texto libre del panel; normalizarlo aqui (no en
    # el LLM ni en el frontend) es la unica validacion que necesita.
    fields["ticker"] = normalize_knowledge_ticker(fields.get("ticker"))
    def work():
        if not model:
            return run_from_any_context(ask_library(db, **fields))
        from app.core.config import get_settings
        from app.llm.errors import ProviderDisabledError
        from app.llm.hy4 import NOTICE, blocked, create_hy4_provider, selection_scope
        try:
            with selection_scope(True):
                result = run_from_any_context(ask_library(db, **fields, provider=create_hy4_provider(get_settings())))
                if blocked():
                    raise ProviderDisabledError(NOTICE)
                return result
        except ProviderDisabledError:
            return {"status": "sin_datos", "kind": "doctrina", "mode": payload.mode,
                    "retrieval": "solo_texto", "answers": [], "message": NOTICE}
    result = await run_in_threadpool(work)
    # Eco del contexto de página resuelto en servidor (pastilla "Viendo X").
    result["context"] = page_context.echo() if page_context else None
    status = result.get("status")
    state = {"ok": "synthesized", "sin_datos": "no_evidence", "fragmentos": "fragments"}.get(
        status if isinstance(status, str) else "", "unknown",
    )
    analysis = result.get("analysis")
    selected = len(result.get("answers") or [])
    if isinstance(analysis, dict):
        entries = [*(analysis.get("tesis") or []), analysis.get("error"), *(analysis.get("modelos") or [])]
        selected = sum(isinstance(item, dict) and bool(item.get("citation")) for item in entries)
    log_route_outcome("library", state, selected)
    return result


class CollectionCreate(BaseModel):
    name: str = Field(min_length=2, max_length=240)
    description: str = Field(default="", max_length=4000)
    collection_type: str = Field(default="custom", min_length=2, max_length=80)


class PrincipleAction(BaseModel):
    action: str = Field(pattern="^(approve|reject|merge)$")
    actor: str = Field(default="user", min_length=1, max_length=160)
    canonical_principle_id: int | None = Field(default=None, ge=1)


class PrincipleRevision(BaseModel):
    principle: str | None = Field(default=None, min_length=3)
    category: str | None = Field(default=None, min_length=1, max_length=120)
    application_conditions: list[str] | None = None
    exceptions: list[str] | None = None
    applies_to_company_ids: list[int] | None = None
    exact_fragment: str | None = Field(default=None, min_length=1)
    page_number: int | None = Field(default=None, ge=1)
    author: str | None = Field(default=None, max_length=240)
    confidence: float | None = Field(default=None, ge=0, le=1)
    actor: str = Field(default="user", min_length=1, max_length=160)

    @field_validator("principle", "category", "exact_fragment", mode="before")
    @classmethod
    def _strip_before_length(cls, value: Any) -> Any:
        # La longitud mínima se mide sin espacios: «     » pasaba min_length y
        # acababa en 409 (principio) o guardado vacío (categoría, fragmento).
        return value.strip() if isinstance(value, str) else value


def _collection(collection: KnowledgeCollection) -> dict:
    return {
        "id": collection.id,
        "name": collection.name,
        "slug": collection.slug,
        "description": collection.description,
        "collection_type": collection.collection_type,
        "metadata": collection.metadata_,
    }


def _principle(principle: InvestmentPrinciple) -> dict:
    return {
        "id": principle.id,
        "knowledge_document_id": principle.knowledge_document_id,
        "knowledge_chunk_id": principle.knowledge_chunk_id,
        "collection_id": principle.collection_id,
        "principle": principle.principle,
        "principle_fingerprint": principle.principle_fingerprint,
        "semantic_duplicate_of_id": principle.semantic_duplicate_of_id,
        "canonical_principle_id": principle.canonical_principle_id,
        "version": principle.version,
        "superseded_by_id": principle.superseded_by_id,
        "category": principle.category,
        "application_conditions": principle.application_conditions,
        "exceptions": principle.exceptions,
        "applies_to_company_ids": principle.applies_to_company_ids,
        "exact_fragment": principle.exact_fragment,
        "page_number": principle.page_number,
        "author": principle.author,
        "confidence": principle.confidence,
        "status": principle.status,
        "approved_by": principle.approved_by,
        "approved_at": principle.approved_at,
        "metadata": principle.metadata_,
    }


def _job(job: ProcessingJob) -> dict:
    return {
        "id": job.id,
        "job_type": job.job_type,
        "entity_type": job.entity_type,
        "entity_id": job.entity_id,
        "status": job.status,
        "progress_current": job.progress_current,
        "progress_total": job.progress_total,
        "result": job.result,
        "error": job.error,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


@router.post("/corpus/ingest-async", status_code=202)
def ingest_corpus_async(db: Session = Depends(get_db)) -> dict:
    """Encola la primera descarga del corpus libre de cartas para este tenant.

    Responde de inmediato (202): el actor `ingest_letters_corpus` descarga e
    ingiere los PDFs publicos (Numantia, Buffett, Azvalor, Magallanes) con el
    contexto de tenant del solicitante. Idempotente por dedupe SHA-256.
    """
    from app.workers.dramatiq_app import ingest_letters_corpus

    message = ingest_letters_corpus.send(
        tenant_id=db.info.get("tenant_id"),
        user_id=db.info.get("user_id"),
    )
    return {"status": "queued", "broker_message_id": str(message.message_id)}


def _parse_backfill_exclude(raw: str) -> set[tuple[str, int]]:
    """``knowledge:12,document:3`` -> pares (tipo, id); basura se ignora.

    Acotado a 500 pares: es el estado de una pasada de drenaje en la UI,
    no un filtro general. Solo aparta documentos del propio tenant (la
    seleccion ya va acotada a el), asi que un id ajeno no hace nada.
    """
    excluded: set[tuple[str, int]] = set()
    for part in raw.split(",")[:500]:
        kind, sep, ident = part.strip().partition(":")
        if sep and kind in ("knowledge", "document") and ident.isdigit():
            excluded.add((kind, int(ident)))
    return excluded


@router.post("/index/backfill-missing")
def backfill_missing_index(
    limit_documents: int = Query(default=10, ge=1, le=50),
    limit_chunks: int = Query(default=300, ge=1, le=1000),
    exclude: str = Query(default="", max_length=8000),
    db: Session = Depends(get_db),
) -> dict:
    """Indexa un lote seguro de fragmentos pendientes del tenant.

    El aviso de Biblioteca («N fragmentos pendientes») era un callejon:
    la unica salida era el script de operador
    ``reindex_tenant_vectors.py --missing-only``. Esto expone la misma
    reparacion (``RAGIndex.backfill_missing_documents``: no borra el
    indice, ids deterministas, acotada al tenant de la sesion) en un
    lote acotado por documentos y por fragmentos a re-embeber, para que
    una peticion no embeba miles de fragmentos de golpe. Repetir la
    llamada sigue donde quedo; sin pendientes es un no-op con conteos.
    Los documentos sin texto no tienen fragmentos: no los toca ni los
    cuenta como reparados. ``exclude`` lleva los que ya fallaron en esta
    pasada para que no encabecen cada lote y tapen a los de detras; la
    respuesta devuelve sus ids (``error_document_ids``) para acumularlos.
    """
    if session_tenant_id(db) is None:
        raise HTTPException(status_code=409, detail="Tenant context is required")
    from app.services.rag import RAGIndex

    try:
        result = RAGIndex().backfill_missing_documents(
            db,
            limit_documents=limit_documents,
            limit_chunks=limit_chunks,
            exclude=_parse_backfill_exclude(exclude),
        )
    except Exception as exc:
        raise _ref_error(503, "Library index backfill is unavailable", exc) from exc
    errors = result.get("errors") or []
    return {
        "documents_indexed": int(result.get("documents_indexed") or 0),
        "chunks_indexed": int(result.get("chunks_indexed") or 0),
        "batch_documents": int(result.get("batch_documents") or 0),
        "batch_chunks": int(result.get("batch_chunks") or 0),
        "chunks_missing_before": int(result.get("chunks_missing_before") or 0),
        "chunks_missing_after": int(result.get("chunks_missing_after") or 0),
        # Solo Biblioteca (sin filings): es el denominador del progreso
        # que pinta la pantalla de Biblioteca.
        "knowledge_chunks_missing_before": int(
            result.get("knowledge_chunks_missing_before") or 0
        ),
        "knowledge_chunks_missing_after": int(
            result.get("knowledge_chunks_missing_after") or 0
        ),
        "already_running": bool(result.get("already_running")),
        "documents_missing": int(result.get("knowledge_documents_missing") or 0)
        + int(result.get("documents_missing") or 0),
        # Solo el conteo: el detalle puede llevar host/puerto de Qdrant.
        # Los ids son del propio tenant y la UI los necesita para apartar
        # los que fallan en el siguiente lote de la misma pasada.
        "errors": len(errors),
        "error_document_ids": [
            f"knowledge:{error['knowledge_document_id']}"
            if "knowledge_document_id" in error
            else f"document:{error['document_id']}"
            for error in errors
            if isinstance(error, dict)
            and ("knowledge_document_id" in error or "document_id" in error)
        ],
    }

@router.post("/collections/defaults")
def install_default_collections(db: Session = Depends(get_db)) -> list[dict]:
    return [
        _collection(collection)
        for collection in KnowledgeLibraryService().ensure_default_collections(db)
    ]


@router.get("/collections")
def list_collections(db: Session = Depends(get_db)) -> list[dict]:
    return [
        _collection(collection)
        for collection in db.scalars(
            select(KnowledgeCollection).order_by(KnowledgeCollection.name)
        ).all()
    ]


@router.post("/collections")
def create_collection(payload: CollectionCreate, db: Session = Depends(get_db)) -> dict:
    try:
        return _collection(
            KnowledgeLibraryService().create_collection(
                db,
                name=payload.name,
                description=payload.description,
                collection_type=payload.collection_type,
            )
        )
    except KnowledgeCollectionExistsError as exc:
        # 409 fijo: el nombre ya existe. Sin filtrar internos.
        raise HTTPException(
            status_code=409, detail="Knowledge collection already exists"
        ) from exc
    except ValueError as exc:
        # «!!» o «日本株» no dan slug: antes salia el 409 «ya existe» sin existir.
        raise HTTPException(
            status_code=422, detail="Collection name must contain letters or numbers"
        ) from exc


async def _read_upload_limited(file: UploadFile) -> bytes:
    content = bytearray()
    while chunk := await file.read(1024 * 1024):
        content.extend(chunk)
        if len(content) > MAX_DOCUMENT_BYTES:
            raise ValueError("Document exceeds 15MB local ingestion limit")
    return bytes(content)


@router.get("/documents")
def list_documents(
    collection_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
    document_type: str | None = None,
    status: str | None = None,
    ticker: Annotated[str | None, Query(max_length=32)] = None,
    db: Session = Depends(get_db),
) -> list[dict]:
    return KnowledgeLibraryService.list_documents(
        db, collection_id=collection_id, limit=limit, offset=offset,
        document_type=document_type, status=status, ticker=ticker,
    )


class DocumentTickerUpdate(BaseModel):
    """Ticker de la empresa a la que se refiere el documento; ``null`` lo quita."""

    ticker: str | None = Field(default=None, max_length=32)


def _own_document_or_none(db: Session, document_id: int) -> KnowledgeDocument | None:
    """Devuelve el documento solo si pertenece al tenant activo (resiste identity_map)."""
    doc = db.get(KnowledgeDocument, document_id)
    if doc is None:
        return None
    tenant = session_tenant_id(db)
    doc_tenant = getattr(doc, "tenant_id", None)
    if tenant is not None and isinstance(doc_tenant, int) and doc_tenant != tenant:
        return None
    return doc


@router.patch("/documents/{document_id}")
def update_document_ticker(
    document_id: int, payload: DocumentTickerUpdate, db: Session = Depends(get_db)
) -> dict:
    # Aislado por tenant (nunca permite editar ticker sobre documentos compartidos).
    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    try:
        return KnowledgeLibraryService.set_document_ticker(db, document, payload.ticker)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _document_type_filter(raw: str | None) -> tuple[str, ...] | None:
    """Tipos separados por comas (p. ej. own_thesis,third_party_thesis).

    Solo claves con forma de tipo conocido: cualquier otra cosa se
    descarta en vez de llegar a la consulta como texto libre.
    """
    if not raw:
        return None
    types = tuple(
        part.strip() for part in raw.split(",")
        if part.strip().replace("_", "").isalnum() and len(part.strip()) <= 80
    )[:10]
    return types or None


@router.get("/documents/page")
def documents_page(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    document_type: Annotated[str | None, Query(max_length=200)] = None,
    language: Annotated[str | None, Query(max_length=20)] = None,
    db: Session = Depends(get_db),
) -> dict:
    # Filtro por tipo/idioma en servidor sobre TODA la biblioteca: el
    # filtro anterior solo miraba la página visible de 20 y decía «sin
    # resultados» habiendo libros en la página siguiente. `total` es el
    # total filtrado (paginación) y `library_total` el de la biblioteca
    # entera (cifra principal); colecciones e indexación no se filtran.
    document_types = _document_type_filter(document_type)
    lang = language.strip().lower() if language and language.strip() else None
    # Aggregates require explicit tenant predicates, unlike ORM entity loads.
    library_total = db.scalar(select(func.count()).select_from(KnowledgeDocument)
                      .where(*tenant_filters(db, KnowledgeDocument))) or 0
    if library_total == 0 and session_tenant_id(db) is not None:
        return KnowledgeLibraryService.shared_documents_page(
            db, limit=limit, offset=offset,
            document_types=document_types, language=lang,
        )
    filters = KnowledgeLibraryService._document_filters(
        document_types=document_types, language=lang,
    )
    total = db.scalar(
        select(func.count()).select_from(KnowledgeDocument)
        .where(*tenant_filters(db, KnowledgeDocument), *filters)
    ) or 0
    counts = db.execute(
        select(KnowledgeDocument.collection_id, func.count())
        .where(*tenant_filters(db, KnowledgeDocument))
        .group_by(KnowledgeDocument.collection_id)
    ).all()
    return {
        "items": KnowledgeLibraryService.list_documents(
            db, limit=limit, offset=offset,
            document_types=document_types, language=lang,
        ),
        "total": total,
        "library_total": library_total,
        "collection_counts": {str(key): count for key, count in counts if key is not None},
        "index_totals": KnowledgeLibraryService.library_index_totals(db),
    }


@router.get("/documents/search")
def search_documents(
    q: Annotated[str, Query(max_length=200)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    document_type: Annotated[str | None, Query(max_length=200)] = None,
    language: Annotated[str | None, Query(max_length=20)] = None,
    db: Session = Depends(get_db),
) -> dict:
    """Búsqueda de la Biblioteca por título, autor, ticker o texto de los fragmentos (sólo del tenant)."""
    return KnowledgeLibraryService.search_documents(
        db, q, limit=limit, offset=offset,
        document_types=_document_type_filter(document_type),
        language=language.strip().lower() if language and language.strip() else None,
    )


@router.get("/documents/{document_id}")
def get_document(document_id: int, db: Session = Depends(get_db)) -> dict:
    document = KnowledgeLibraryService.get_document(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return document


@router.post("/documents/upload")
async def upload_document(
    title: str = Form(..., min_length=2, max_length=500),
    document_type: str = Form(...),
    collection_id: int | None = Form(default=None),
    author: str | None = Form(default=None, max_length=240),
    source_url: str | None = Form(default=None),
    publication_date: date | None = Form(default=None),
    language: str = Form(default="en", max_length=20),
    ticker: str | None = Form(default=None, max_length=32),
    version_of_document_id: int | None = Form(default=None),
    visibility: str = Form(default="tenant_private", max_length=20),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict:
    try:
        validated_type, validated_language, validated_url = validate_upload_metadata(
            document_type=document_type, language=language, source_url=source_url
        )
        validated_ticker = normalize_knowledge_ticker(ticker)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        content = await _read_upload_limited(file)
        # La ingesta es sync y hace llamadas LLM (segundos): en un hilo del
        # pool para no bloquear el event loop mientras tanto.
        return await run_in_threadpool(
            KnowledgeLibraryService().ingest_bytes,
            db,
            title=title,
            document_type=validated_type,
            collection_id=collection_id,
            author=author,
            source_url=validated_url,
            publication_date=publication_date,
            language=validated_language,
            ticker=validated_ticker,
            version_of_document_id=version_of_document_id,
            visibility=visibility.strip().lower() or "tenant_private",
            reject_duplicate=True,
            content=content,
            filename=file.filename or "knowledge-document.bin",
            content_type=file.content_type,
            queue_verified_index=True,
        )
    except KnowledgeUploadDuplicateError as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc
    except DocumentOCRBusy as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "120"}) from exc
    except ValueError as exc:
        raise _ref_error(400, "Knowledge upload rejected", exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Knowledge ingestion failed") from exc


@router.get("/documents/{document_id}/download", response_class=Response, responses=download_responses("application/octet-stream"))
def download_document(document_id: int, db: Session = Depends(get_db)) -> Response:
    """Original privado: solo el tenant dueno, nunca documentos compartidos."""
    from app.services.document_store import DocumentStore

    document = _own_document_or_none(db, document_id)
    if document is None or not document.storage_uri:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    content = DocumentStore().get_bytes(
        document.storage_uri, tenant_id=session_tenant_id(db)
    )
    if content is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    meta = document.metadata_ or {}
    filename = str(meta.get("filename") or f"documento-{document.id}").replace('"', "")
    media_type = str(meta.get("content_type") or "application/octet-stream")
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/documents/{document_id}/versions")
def document_versions(document_id: int, db: Session = Depends(get_db)) -> list[dict]:
    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return KnowledgeLibraryService.list_versions(db, document)


class VisibilityUpdate(BaseModel):
    visibility: str = Field(max_length=20)
    # Precio declarado PREPARADO (sin cobro ni Stripe): solo se guarda.
    price_cents: int | None = Field(default=None, ge=1, le=100_000)


@router.patch("/documents/{document_id}/visibility")
def update_document_visibility(
    document_id: int, payload: VisibilityUpdate, db: Session = Depends(get_db)
) -> dict:
    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    try:
        return KnowledgeLibraryService.set_visibility(
            db, document,
            visibility=payload.visibility.strip().lower(),
            price_cents=payload.price_cents,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class CommunityLibraryThesesOut(BaseModel):
    items: list[dict[str, Any]]
    total: int


@router.get("/community/theses", response_model=CommunityLibraryThesesOut)
def community_theses(
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ticker: Annotated[str | None, Query(max_length=32)] = None,
    db: Session = Depends(get_db),
) -> dict:
    return KnowledgeLibraryService.community_theses_page(
        db, limit=limit, ticker=normalize_knowledge_ticker(ticker) if ticker else None
    )


class AdoptRequest(BaseModel):
    fork: bool = False
    subscribe: bool = True


@router.post("/documents/{document_id}/adopt")
def adopt_document(
    document_id: int, payload: AdoptRequest, db: Session = Depends(get_db)
) -> dict:
    try:
        return KnowledgeLibraryService().adopt_document(
            db, document_id, fork=payload.fork, subscribe=payload.subscribe
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/documents/{document_id}/subscription")
def document_subscription(document_id: int, db: Session = Depends(get_db)) -> dict:
    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return KnowledgeLibraryService.subscription_status(db, document)


@router.post("/documents/{document_id}/subscription/sync")
def sync_document_subscription(document_id: int, db: Session = Depends(get_db)) -> dict:
    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return KnowledgeLibraryService().sync_subscription(db, document)


@router.post("/documents/{document_id}/review")
def review_document(document_id: int, db: Session = Depends(get_db)) -> dict:
    """El Cerebro contrasta la tesis subida (PER citado, noticias que la
    pueden invalidar) y devuelve hallazgos con fuente; no reescribe nada."""
    from app.services.uploaded_thesis_review import review_uploaded_thesis

    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return review_uploaded_thesis(db, document)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: int, db: Session = Depends(get_db)) -> Response:
    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    KnowledgeLibraryService.delete_document(db, document)
    return Response(status_code=204)


@router.delete("/collections/{collection_id}", status_code=204)
def delete_collection(collection_id: int, db: Session = Depends(get_db)) -> Response:
    # Mismo aislamiento que delete_document: db.get va con el filtro de
    # tenant de la sesion; una coleccion de otro tenant responde 404.
    collection = db.get(KnowledgeCollection, collection_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Knowledge collection not found")
    documents = db.scalar(
        select(func.count())
        .select_from(KnowledgeDocument)
        .where(
            KnowledgeDocument.collection_id == collection.id,
            *tenant_filters(db, KnowledgeDocument),
        )
    )
    if documents:
        # 409 fijo: solo se borran colecciones vacias. Con documentos hay
        # que borrar antes cada documento desde la propia biblioteca.
        raise HTTPException(status_code=409, detail="Knowledge collection is not empty")
    KnowledgeLibraryService.delete_collection(db, collection)
    return Response(status_code=204)


@router.get("/documents/{document_id}/chunks")
def document_chunks(
    document_id: int,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[dict]:
    if _own_document_or_none(db, document_id) is None:
        shared = KnowledgeLibraryService.get_shared_document_chunks(
            db, document_id, limit=limit, offset=offset
        )
        if shared is None:
            raise HTTPException(status_code=404, detail="Knowledge document not found")
        return shared
    return [
        {
            "id": chunk.id,
            "knowledge_document_id": chunk.knowledge_document_id,
            "chunk_index": chunk.chunk_index,
            "content": chunk.content,
            "page_number": chunk.page_number,
            "section_title": chunk.section_title,
            "token_count": chunk.token_count,
            "source_locator": chunk.source_locator,
            "metadata": chunk.metadata_,
        }
        for chunk in db.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_document_id == document_id)
            .order_by(KnowledgeChunk.chunk_index)
            .offset(offset)
            .limit(limit)
        ).all()
    ]


@router.post("/documents/{document_id}/extract-principles")
def extract_principles(
    document_id: int,
    db: Session = Depends(get_db),
) -> dict:
    document = _own_document_or_none(db, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    active = db.scalar(
        select(ProcessingJob)
        .where(
            ProcessingJob.job_type == "knowledge_principle_extraction",
            ProcessingJob.entity_type == "knowledge_document",
            ProcessingJob.entity_id == document_id,
            ProcessingJob.status.in_(["queued", "running"]),
        )
        .order_by(desc(ProcessingJob.created_at))
    )
    if active:
        return _job(active)
    job = ProcessingJob(
        job_type="knowledge_principle_extraction",
        entity_type="knowledge_document",
        entity_id=document.id,
        status="queued",
        result={},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    try:
        from app.workers.dramatiq_app import extract_knowledge_principles

        message = extract_knowledge_principles.send(
            job.id,
            tenant_id=db.info.get("tenant_id"),
            user_id=db.info.get("user_id"),
        )
        job.result = {"broker_message_id": str(message.message_id)}
        db.commit()
        db.refresh(job)
        return _job(job)
    except Exception as exc:
        job.status = "failed"
        # El texto del broker (host, puerto, credenciales de la URL de Redis)
        # se queda en el log; job.error se persiste y lo devuelve tal cual
        # GET /api/knowledge/jobs/{id}.
        safe_detail(exc, 503)
        job.error = f"Queue dispatch failed: {type(exc).__name__}"
        db.commit()
        raise HTTPException(
            status_code=503,
            detail={"message": "Principle extraction queue is unavailable", "job_id": job.id},
        ) from exc


@router.get("/jobs")
def list_jobs(
    document_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    statement = select(ProcessingJob).where(
        ProcessingJob.job_type == "knowledge_principle_extraction"
    )
    if document_id is not None:
        statement = statement.where(ProcessingJob.entity_id == document_id)
    return [
        _job(job)
        for job in db.scalars(
            statement.order_by(desc(ProcessingJob.created_at), desc(ProcessingJob.id)).limit(limit)
        ).all()
    ]


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = db.get(ProcessingJob, job_id)
    if job is None or job.job_type != "knowledge_principle_extraction":
        raise HTTPException(status_code=404, detail="Processing job not found")
    return _job(job)


@router.get("/thesis-sync/failed")
def list_failed_thesis_syncs(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Sincronizaciones tesis -> Biblioteca que fallaron (W-G7).

    Solo las fallidas y solo del tenant: el panel de /knowledge las lista
    con su reintento. Los exitos no crean fila, asi que no hay nada que
    filtrar mas alla del estado.
    """
    from app.services.thesis_knowledge_sync import THESIS_KNOWLEDGE_SYNC_JOB_TYPE

    return [
        _job(job)
        for job in db.scalars(
            select(ProcessingJob)
            .where(
                ProcessingJob.job_type == THESIS_KNOWLEDGE_SYNC_JOB_TYPE,
                ProcessingJob.status == "failed",
            )
            .order_by(desc(ProcessingJob.created_at), desc(ProcessingJob.id))
            .limit(limit)
        ).all()
    ]


@router.post("/thesis-sync/{job_id}/retry")
def retry_failed_thesis_sync(job_id: int, db: Session = Depends(get_db)) -> dict:
    """Reintenta una sincronizacion tesis -> Biblioteca fallida (W-G7).

    Re-ejecuta el mismo sync con el ticker, la version de tesis y el flag
    de publicacion que guardo el intento fallido, y actualiza ESA fila
    (completada si el reintento indexa, fallida con el nuevo error si no).
    Si la empresa o la tesis ya no existen, 404 y la fila sigue fallida.
    """
    from app.services.thesis_knowledge_sync import (
        THESIS_KNOWLEDGE_SYNC_JOB_TYPE,
        sync_thesis_knowledge,
    )

    job = db.get(ProcessingJob, job_id)
    if job is None or job.job_type != THESIS_KNOWLEDGE_SYNC_JOB_TYPE:
        raise HTTPException(status_code=404, detail="Thesis sync job not found")
    if job.status != "failed":
        # Solo se reintenta lo fallido: re-ejecutar un trabajo completado
        # re-indexaria una tesis ya sincronizada sin necesidad.
        raise HTTPException(
            status_code=409,
            detail="Only failed thesis sync jobs can be retried",
        )
    result = job.result or {}
    ticker = result.get("ticker")
    thesis_version_id = result.get("thesis_version_id")
    if not isinstance(ticker, str) or not ticker or not isinstance(thesis_version_id, int):
        raise HTTPException(status_code=404, detail="Thesis sync job has no thesis reference")
    company = db.scalar(select(Company).where(Company.ticker == ticker))
    thesis = db.get(ThesisVersion, thesis_version_id)
    if company is None or thesis is None:
        raise HTTPException(status_code=404, detail="Thesis or company no longer exists")
    published = bool(result.get("published"))
    job.started_at = datetime.now(UTC)
    outcome = sync_thesis_knowledge(db, company, thesis, published=published)
    job.completed_at = datetime.now(UTC)
    if outcome.get("status") == "failed":
        job.status = "failed"
        job.error = outcome.get("error") or "sync failed"
    else:
        job.status = "completed"
        job.error = None
    job.result = {
        **result,
        "document_id": outcome.get("document_id"),
        "retry_status": outcome.get("status"),
        "retried_at": job.completed_at.isoformat(),
    }
    db.commit()
    db.refresh(job)
    return _job(job)


@router.get("/principles/page")
def principles_page(
    status: str | None = Query(default=None),
    collection_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
) -> dict:
    """Cola de revisión de principios, con resumen accionable.

    Re-test 2026-12-20: 3.194 pendientes en 64 páginas sin forma de saber
    cuántos son duplicados semánticos ya marcados ni de revisar por
    colección/fuente; cada duplicado ocupaba su tarjeta como si fuera un
    principio nuevo. El resumen cuenta sobre TODA la cola filtrada por
    estado (no solo la página): duplicados marcados, grupos canónicos
    distintos y recuento por colección. Nada se auto-aprueba ni se oculta:
    ``total`` sigue contando cada principio y el filtro por colección
    solo acota la página. En ``proposed`` el orden agrupa por identidad
    canónica (``canonical_principle_id``/``semantic_duplicate_of_id``)
    para que los duplicados caigan contiguos y la UI pueda plegarlos
    bajo un desplegable contable; el resto de estados conserva recencia.
    """
    tenant = tenant_filters(db, InvestmentPrinciple)
    statement = select(InvestmentPrinciple).where(*tenant)
    count = select(func.count()).select_from(InvestmentPrinciple).where(*tenant)
    # Resumen y chips por colección: mismo estado, sin el filtro de
    # colección (si lo llevara, elegir una colección borraría las demás
    # opciones y sus conteos dejarían de cuadrar con la cola entera).
    summary_filters = list(tenant)
    if status:
        statement = statement.where(InvestmentPrinciple.status == status)
        count = count.where(InvestmentPrinciple.status == status)
        summary_filters.append(InvestmentPrinciple.status == status)
    if collection_id is not None:
        statement = statement.where(InvestmentPrinciple.collection_id == collection_id)
        count = count.where(InvestmentPrinciple.collection_id == collection_id)
    group_key = func.coalesce(
        InvestmentPrinciple.canonical_principle_id,
        InvestmentPrinciple.semantic_duplicate_of_id,
    )
    if status == "proposed":
        statement = statement.order_by(
            desc(func.coalesce(group_key, InvestmentPrinciple.id)),
            desc(InvestmentPrinciple.created_at),
            desc(InvestmentPrinciple.id),
        )
    else:
        statement = statement.order_by(
            desc(InvestmentPrinciple.created_at), desc(InvestmentPrinciple.id)
        )
    collection_counts = db.execute(
        select(InvestmentPrinciple.collection_id, func.count())
        .where(*summary_filters)
        .group_by(InvestmentPrinciple.collection_id)
    ).all()
    return {
        "items": [_principle(item) for item in db.scalars(
            statement.limit(limit).offset(offset)
        ).all()],
        "total": db.scalar(count) or 0,
        "proposed_total": db.scalar(select(func.count()).select_from(InvestmentPrinciple)
                                    .where(InvestmentPrinciple.status == "proposed",
                                           *tenant)) or 0,
        "queue_summary": {
            "semantic_duplicate_total": db.scalar(
                select(func.count()).select_from(InvestmentPrinciple).where(
                    *summary_filters,
                    InvestmentPrinciple.semantic_duplicate_of_id.is_not(None),
                )
            ) or 0,
            "duplicate_group_total": db.scalar(
                select(func.count(func.distinct(group_key)))
                .select_from(InvestmentPrinciple)
                .where(*summary_filters, group_key.is_not(None))
            ) or 0,
            "collection_counts": {
                str(key): int(value)
                for key, value in collection_counts if key is not None
            },
            "without_collection_total": sum(
                int(value) for key, value in collection_counts if key is None
            ),
        },
    }


@router.get("/principles")
def list_principles(
    status: str | None = Query(default=None),
    collection_id: int | None = Query(default=None),
    ticker: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Principios, opcionalmente solo de documentos enlazados a un ticker
    (W-G7: «qué dice la doctrina sobre esta empresa» en la ficha)."""
    statement = select(InvestmentPrinciple)
    if status:
        statement = statement.where(InvestmentPrinciple.status == status)
    if collection_id is not None:
        statement = statement.where(InvestmentPrinciple.collection_id == collection_id)
    if ticker:
        normalized = normalize_knowledge_ticker(ticker)
        if normalized is None:
            return []
        statement = statement.join(
            KnowledgeDocument,
            KnowledgeDocument.id == InvestmentPrinciple.knowledge_document_id,
        ).where(KnowledgeDocument.ticker == normalized)
    return [
        _principle(principle)
        for principle in db.scalars(
            statement.order_by(desc(InvestmentPrinciple.created_at)).limit(limit)
        ).all()
    ]


@router.post("/principles/{principle_id}/action")
def action_principle(
    principle_id: int,
    payload: PrincipleAction,
    db: Session = Depends(get_db),
) -> dict:
    principle = db.get(InvestmentPrinciple, principle_id)
    if principle is None:
        raise HTTPException(status_code=404, detail="Investment principle not found")
    try:
        if payload.action == "merge":
            canonical = db.get(InvestmentPrinciple, payload.canonical_principle_id)
            if canonical is None:
                raise ValueError("Canonical principle was not found")
            return _principle(
                KnowledgeLibraryService().merge_principle(
                    db,
                    principle,
                    canonical=canonical,
                    actor=payload.actor,
                )
            )
        return _principle(
            KnowledgeLibraryService().decide_principle(
                db,
                principle,
                action=payload.action,
                actor=payload.actor,
            )
        )
    except ValueError as exc:
        raise _ref_error(409, "Principle action conflict", exc) from exc


@router.put("/principles/{principle_id}")
def revise_principle(
    principle_id: int,
    payload: PrincipleRevision,
    db: Session = Depends(get_db),
) -> dict:
    principle = db.get(InvestmentPrinciple, principle_id)
    if principle is None:
        raise HTTPException(status_code=404, detail="Investment principle not found")
    changes = payload.model_dump(exclude={"actor"}, exclude_none=True)
    if not changes:
        raise HTTPException(status_code=400, detail="At least one revision field is required")
    if "applies_to_company_ids" in changes:
        # Antes se guardaba cualquier id (0, negativos, empresas inexistentes).
        company_ids = list(dict.fromkeys(changes["applies_to_company_ids"]))
        known = set(db.scalars(select(Company.id).where(Company.id.in_(company_ids))))
        missing = [item for item in company_ids if item not in known]
        if missing:
            raise HTTPException(status_code=422, detail=f"Unknown company ids: {missing}")
        changes["applies_to_company_ids"] = company_ids
    try:
        return _principle(
            KnowledgeLibraryService().revise_principle(
                db,
                principle,
                changes=changes,
                actor=payload.actor,
            )
        )
    except ValueError as exc:
        raise _ref_error(409, "Principle revision conflict", exc) from exc

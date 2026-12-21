from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import case, delete, desc, exists, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id, tenant_filters
from app.llm import LLMProvider, LLMRequest, Message, ResponseFormat
from app.llm.chat_provider import create_background_llm_provider
from app.llm.errors import ProviderDisabledError
from app.llm.json import parse_json_response
from app.models import (
    Company,
    InvestmentCaseStudy,
    InvestmentPrinciple,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
)
from app.services.budget import BudgetController
from app.services.document_ingestion_service import (
    MAX_DOCUMENT_BYTES,
    SUPPORTED_EXTENSIONS,
    DocumentIngestionService,
    _extension,
)
from app.services.document_store import DocumentStore
from app.services.evidence_contract import build_ingestion_evidence

DEFAULT_KNOWLEDGE_COLLECTIONS = (
    "Buffett & Munger",
    "Howard Marks",
    "Fundsmith",
    "Numantia",
    "Capital Allocation",
    "Cyclicals",
    "Compounders",
    "Pre-revenue",
    "Space Industry",
    "Personal Mistakes",
)

KNOWLEDGE_DOCUMENT_TYPES = {
    "fund_letter",
    "book",
    "article",
    "paper",
    "sector_report",
    "personal_note",
    "third_party_thesis",
    "own_thesis",
    "historical_case",
    "personal_postmortem",
}

# Serie numerada en el título («Tesis ACME, parte 2», «Libro (3/5)»): las
# partes se leen en orden ascendente, no por fecha de ingesta (la parte 4
# se ingiere después de la 1 y la lista salía 4-3-2-1).
_SERIES_PART_RE = re.compile(
    r"\b(?:parte|part|volumen|volume|vol|tomo|cap[ií]tulo|chapter)\.?\s*[-#:]?\s*(\d{1,3})\b"
    r"|\((\d{1,3})\s*/\s*\d{1,3}\)",
    re.IGNORECASE,
)

PRIVATE_KNOWLEDGE_DOCUMENT_TYPES = frozenset({"own_thesis", "personal_note", "personal_postmortem"})
PUBLIC_KNOWLEDGE_DOCUMENT_TYPES = frozenset({
    "fund_letter",
    "book",
    "article",
    "paper",
    "sector_report",
    "third_party_thesis",
    "historical_case",
})

# Tesis de la comunidad de pago: PREPARADO tras flag, sin cobro. Aunque el
# flag se encienda, aqui no hay Stripe ni cargo alguno: solo se guarda el
# precio declarado por el autor y el estado honesto «preparado_sin_cobro»
# hasta que exista pasarela y marco legal (fuera de este frente).
def paid_theses_enabled() -> bool:
    return os.getenv("GERARAI_PAID_THESES_ENABLED") == "1"


def upload_meta(document: KnowledgeDocument) -> dict[str, Any]:
    meta = getattr(document, "metadata_", None)
    upload = meta.get("upload") if isinstance(meta, dict) else None
    return upload if isinstance(upload, dict) else {}


def document_visibility(document: KnowledgeDocument) -> str:
    meta = getattr(document, "metadata_", None)
    raw = str(meta.get("visibility") or "").strip().lower() if isinstance(meta, dict) else ""
    return "community" if raw == "community" else "tenant_private"


def _is_synced_thesis(document: KnowledgeDocument) -> bool:
    meta = getattr(document, "metadata_", None)
    return isinstance(meta, dict) and meta.get("auto") == "thesis"


# Frescura visible (W-G7). La fecha de ingesta NO es una columna nueva: la
# fila KnowledgeDocument se crea dentro de ingest_bytes, asi que created_at
# ES la fecha de ingesta; document_dict la expone como ingested_at para que
# la UI no tenga que adivinarlo. El nº de chunks y los indexados en Qdrant
# se cuentan desde KnowledgeChunk (qdrant_point_id no nulo <=> punto
# insertado por RAGIndex.ingest_knowledge_document); no se cachean en
# metadata, porque un reindex posterior dejaria el dato obsoleto. Ese es el
# indice de busqueda que responde hoy (RAGIndex, coleccion
# portfolio_research_documents salvo override): el RAG de conocimiento v2
# (knowledge_rag, e5-large + reranker) es un sistema aparte, apagado por
# defecto, y estas cifras NO lo describen.
# Desactualizado: solo los tipos sensibles al tiempo (cartas, informes,
# articulos, tesis) cuya fecha de referencia (publicacion, o ingesta si no
# la hay) tiene mas de 5 anos. Libros, papers, notas y casos historicos son
# doctrina atemporal y nunca se marcan por edad.
STALE_DOCUMENT_TYPES = frozenset({
    "fund_letter",
    "sector_report",
    "article",
    "third_party_thesis",
    "own_thesis",
})
STALE_AFTER_DAYS = 1825  # 5 anos


def _rag_collection_name() -> str | None:
    """Coleccion Qdrant del indice de busqueda que responde (RAGIndex). Fail-closed: None si no se lee la config."""
    try:
        from app.services.rag import RAGIndex

        return RAGIndex()._collection()
    except Exception:
        return None


def document_freshness(document: KnowledgeDocument, *, today: date | None = None) -> dict[str, Any]:
    """Frescura pura de un documento: fecha de ingesta y distintivo de desactualizado.

    La fecha de referencia es la de publicacion cuando existe; si no, la de
    ingesta (created_at). Nunca se inventa una fecha de publicacion.
    """
    created = document.created_at.date() if document.created_at is not None else None
    reference = document.publication_date or created
    stale = bool(
        document.document_type in STALE_DOCUMENT_TYPES
        and reference is not None
        and (today or date.today()) - reference > timedelta(days=STALE_AFTER_DAYS)
    )
    return {
        "ingested_at": document.created_at,
        "stale": stale,
        "stale_reference_date": reference,
    }


def document_display_status(
    status: str | None,
    chunk_count: int | None,
    rag_indexed_chunks: int | None,
) -> str:
    """Estado visible honesto: «lista» solo si todo el texto es buscable.

    El ``status`` persistido (``ready``) significa «texto extraido y
    fragmentado»: lo usan el lector y la extraccion de principios, y no se
    toca. Pero pintar «lista» con 0 de 998 fragmentos buscables (auditoria
    2026-12-14, Howard Marks) o con 0 fragmentos es falso: el documento no
    se puede encontrar en la busqueda. Este derivado es solo de lectura:
    sin texto -> ``no_text``; nada indexado -> ``not_searchable``; una
    parte -> ``partially_searchable``; conteos sin calcular ->
    ``index_unknown`` (nunca se inventa un cero ni un «lista»).
    """
    if status != "ready":
        return status or "pending"
    if chunk_count is None or rag_indexed_chunks is None:
        return "index_unknown"
    if chunk_count <= 0:
        return "no_text"
    if rag_indexed_chunks <= 0:
        return "not_searchable"
    if rag_indexed_chunks < chunk_count:
        return "partially_searchable"
    return "ready"


def pending_chunk_count(
    chunk_count: int | None, rag_indexed_chunks: int | None
) -> int | None:
    """Fragmentos aun no buscables; None si los conteos no se calcularon."""
    if chunk_count is None or rag_indexed_chunks is None:
        return None
    return max(chunk_count - rag_indexed_chunks, 0)


def is_publicly_shareable_knowledge_doc(document: KnowledgeDocument) -> bool:
    """True SOLO si el documento es público y redistribuible de forma explícita.

    Nunca comparte tipos privados (`own_thesis`, `personal_note`,
    `personal_postmortem`), documentos marcados `visibility="tenant_private"`,
    ni libros o cartas subidos por usuarios sin flag explícito ``public is True``
    acompañado de licencia/permiso declarado (``public_license`` o ``license``).
    """
    doc_type = str(getattr(document, "document_type", "") or "").strip()
    meta = getattr(document, "metadata_", None)
    if not isinstance(meta, dict):
        return False
    # Una versión superada no se comparte: al publicar la v2 (o al volver
    # la tesis a privada/de pago) la v1 conservaba visibility=community y
    # seguía leyéndose gratis en Biblioteca y en el RAG de otros tenants.
    if upload_meta(document).get("is_latest") is False:
        return False
    # Tesis propia compartida a proposito por su autor (repo publico):
    # solo con visibilidad community explicita; el resto de tipos privados
    # (notas, postmortems) nunca salen del tenant.
    community_own_thesis = (
        doc_type == "own_thesis"
        and str(meta.get("visibility") or "").strip().lower() == "community"
    )
    if not community_own_thesis and (
        doc_type in PRIVATE_KNOWLEDGE_DOCUMENT_TYPES
        or doc_type not in PUBLIC_KNOWLEDGE_DOCUMENT_TYPES
    ):
        return False
    if str(meta.get("visibility") or "").strip().lower() == "tenant_private":
        return False
    # Tesis de pago (precio declarado, cobro preparado): visible en el
    # feed de Comunidad con resumen y precio, pero el texto completo no
    # se comparte por Biblioteca/RAG/chat ni se adopta gratis. Sin esto,
    # compartir desde Biblioteca con precio era leerla y adoptarla gratis
    # (la vía de Comunidad sí cerraba el paywall).
    monetization = meta.get("monetization")
    if isinstance(monetization, dict):
        price = monetization.get("price_cents")
        if isinstance(price, int) and price > 0:
            return False
    if meta.get("public") is not True:
        return False
    raw_license = meta.get("public_license") if isinstance(meta.get("public_license"), str) else meta.get("license")
    return isinstance(raw_license, str) and bool(raw_license.strip())

from app.services.prompt_registry import get_prompt

PRINCIPLE_PROMPT_VERSION = get_prompt("investment_principles", allow_remote=False).version
PRINCIPLE_BATCH_MAX_CHARS = 24_000
PRINCIPLE_BATCH_MAX_CHUNKS = 12


# Forma de ticker aceptada en la biblioteca: letras/digitos y los separadores
# de clase o mercado habituales (BRK-B, SAN.MC, CGEO.L, ^GSPC, BTC-USD).
_KNOWLEDGE_TICKER_RE = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,31}$")


def normalize_knowledge_ticker(value: str | None) -> str | None:
    """Ticker opcional de un documento: strip + upper; vacio -> ``None``.

    Lanza ``ValueError`` (mensaje fijo, apto para 400) si no tiene forma de
    ticker: con espacios, simbolos raros o mas de 32 caracteres.
    """
    if value is None:
        return None
    normalized = value.strip().upper()
    if not normalized:
        return None
    if not _KNOWLEDGE_TICKER_RE.fullmatch(normalized) or not re.search(r"[A-Z0-9]", normalized):
        raise ValueError("El ticker no es válido (ej.: AAPL, BRK-B, SAN.MC)")
    return normalized


class KnowledgeCollectionExistsError(ValueError):
    """Ya hay una coleccion con ese nombre (mismo slug) en el tenant."""


class KnowledgeUploadDuplicateError(ValueError):
    """El formulario no puede cambiar un documento existente al volver a subirlo."""

    def __init__(self, document: KnowledgeDocument) -> None:
        super().__init__("Knowledge document already exists")
        self.detail = {
            "code": "knowledge_upload_duplicate",
            "knowledge_document_id": document.id,
            "visibility": document_visibility(document),
            "price_cents": _thesis_price_cents(document),
        }


def _slug(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not normalized:
        raise ValueError("Collection name must contain letters or numbers")
    return normalized[:160]


def _compact(value: str) -> str:
    return " ".join(value.lower().split())


logger = logging.getLogger("gerarai.knowledge_library")


def extraction_diagnostic(
    exc: Exception,
    *,
    response: Any,
    batch_index: int,
    batch_count: int,
    source_chars: int,
    max_tokens: int,
) -> dict[str, Any]:
    """Datos medidos de una salida inválida del modelo, acotados y sin texto del
    documento ni de la respuesta: solo tamaños, motivo de corte y contadores."""
    usage = getattr(response, "usage", None)
    text = getattr(response, "text", "") or ""
    return {
        "error_type": type(exc).__name__,
        "batch_index": batch_index,
        "batch_count": batch_count,
        "finish_reason": getattr(response, "finish_reason", None),
        "degraded": bool(getattr(response, "degraded", False)),
        "response_chars": len(text) if isinstance(text, str) else None,
        "output_tokens": getattr(usage, "output_tokens", None),
        "max_tokens": max_tokens,
        "source_chars": source_chars,
    }


def extraction_error_message(exc: Exception) -> str:
    """Error de extracción legible para la UI: los fallos del modelo (timeout,
    caída, cuota) se explican en español natural en vez del `ProviderTransportError: ...`
    técnico en inglés. El detalle técnico queda en el log del actor."""
    diagnostic = getattr(exc, "diagnostic", None)
    if isinstance(diagnostic, dict):
        reason = diagnostic.get("finish_reason") or "desconocido"
        return (
            "El modelo respondió, pero la salida no fue válida "
            f"(lote {diagnostic.get('batch_index')}/{diagnostic.get('batch_count')}, "
            f"motivo de corte: {reason}). Divide el documento o vuelve a intentarlo."
        )
    from app.llm.errors import LLMError

    if isinstance(exc, LLMError):
        return (
            "El modelo de lenguaje no respondió o no está disponible ahora mismo. "
            "Vuelve a intentarlo en unos minutos."
        )
    # Se guarda en el documento y la UI lo enseña: sin redactar, un error de
    # httpx traía la URL del proveedor con ?apikey= tal cual.
    from app.core.errors import redact_secrets

    return redact_secrets(f"{type(exc).__name__}: {exc}")[:500]


# Tope de documentos por tenant en la biblioteca (vector 28 del pentest:
# sin el, un usuario firmado sube 15MB por request hasta llenar el disco).
# 5.000 docs x 15MB = 75GB en el peor caso; acotado y ajustable aqui.
# Los duplicados por checksum no cuentan: devuelven "duplicate" antes.
MAX_TENANT_DOCUMENTS = 5_000


def _thesis_price_cents(document: KnowledgeDocument) -> int | None:
    monetization = (document.metadata_ or {}).get("monetization")
    if isinstance(monetization, dict):
        price = monetization.get("price_cents")
        if isinstance(price, int) and price > 0:
            return price
    return None


def _thesis_summary(db: Session, document: KnowledgeDocument) -> str:
    """Resumen del feed desde el primer fragmento (sin inventar texto)."""
    chunk = db.scalar(
        select(KnowledgeChunk.content).where(
            KnowledgeChunk.knowledge_document_id == document.id
        ).order_by(KnowledgeChunk.chunk_index).limit(1)
        .execution_options(include_all_tenants=True))
    text = " ".join((chunk or "").split())
    return text if len(text) <= 280 else text[:279].rstrip() + "…"


def _public_library_fork_origin(db: Session, document: KnowledgeDocument) -> tuple[int | None, str | None]:
    """Resuelve linaje privado a una publicación que se pueda citar ahora."""
    from app.models.community_thesis import CommunityThesisPublication

    lineage = (document.metadata_ or {}).get("forked_from")
    if not isinstance(lineage, dict):
        return None, None
    source_id = lineage.get("document_id")
    if type(source_id) is not int or source_id < 1 or source_id == document.id:
        return None, None
    source = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == source_id)
                       .execution_options(include_all_tenants=True, populate_existing=True))
    if source is None or source.tenant_id == document.tenant_id or source.document_type != "own_thesis":
        return None, None
    # Si se actualizó el origen, su publicación apunta a la versión actual
    # del mismo grupo. El grupo se lee del documento de origen, no de la copia.
    group = upload_meta(source).get("version_group_id")
    matches = KnowledgeDocument.id == source.id
    if type(group) is int:
        matches = or_(matches, KnowledgeDocument.metadata_["version_group_id"].as_integer() == group)
    rows = db.execute(
        select(CommunityThesisPublication.id, CommunityThesisPublication.author_username, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeDocument.id == CommunityThesisPublication.document_id)
        .where(CommunityThesisPublication.visibility == "public",
               CommunityThesisPublication.tenant_id == source.tenant_id,
               KnowledgeDocument.tenant_id == source.tenant_id,
               KnowledgeDocument.document_type == "own_thesis", matches)
        .limit(2).execution_options(include_all_tenants=True, populate_existing=True)
    ).all()
    if len(rows) != 1 or not is_publicly_shareable_knowledge_doc(rows[0][2]):
        return None, None
    return rows[0][0], rows[0][1]


def _sync_community_publication(
    db: Session, document: KnowledgeDocument, *,
    visibility: str, price_cents: int | None,
    predecessor_id: int | None = None,
) -> None:
    """Unifica Biblioteca y Comunidad: una sola tesis, una sola publicación.

    Compartir una tesis propia desde Biblioteca crea/actualiza su
    publicación de Comunidad (pública o de pago según precio; privada al
    retirar), y una nueva versión mueve la publicación al documento nuevo.
    Sin esto había dos sistemas: la de Biblioteca no salía en el feed con
    comentarios/correcciones y la de Comunidad salía duplicada abajo.
    Solo actúa con identidad de sesión (usuario + nombre público para
    publicar); en procesos internos sin sesión no inventa autor.
    """
    if document.document_type != "own_thesis":
        return
    from app.models.community_thesis import CommunityThesisPublication

    user_id = db.info.get("user_id")
    tenant_id = session_tenant_id(db)
    username = db.info.get("username")
    pub_visibility = (
        "private" if visibility != "community"
        else "paid" if price_cents else "public"
    )
    if not user_id or tenant_id is None or document.tenant_id != tenant_id:
        return
    document_ids = [document.id]
    if predecessor_id is not None and predecessor_id != document.id:
        document_ids.append(predecessor_id)
    pub = db.scalar(
        select(CommunityThesisPublication).where(
            CommunityThesisPublication.document_id.in_(document_ids),
            CommunityThesisPublication.tenant_id == tenant_id
        ).execution_options(include_all_tenants=True)
    )
    if pub is None:
        if pub_visibility == "private":
            return
        if not username:
            raise ValueError(
                "Elige un nombre público en Comunidad antes de compartir tu tesis.")
        origin_id, origin_author = _public_library_fork_origin(db, document)
        pub = CommunityThesisPublication(
            user_id=str(user_id), author_username=username,
            document_id=document.id, title=document.title[:400],
            ticker=document.ticker, summary=_thesis_summary(db, document) if pub_visibility == "public" else "",
            visibility=pub_visibility,
            price_cents=price_cents if pub_visibility == "paid" else None,
            paywall_status="prepared_no_charge",
            version=upload_meta(document).get("version") or 1,
            published_at=datetime.now(UTC),
            forked_from_publication_id=origin_id, forked_from_author=origin_author,
        )
        db.add(pub)
        return
    # Solo el autor mueve su publicación; un documento adoptado/forkeado
    # de otro no secuestra la publicación original.
    if pub.user_id != str(user_id):
        return
    if pub_visibility != "private" and pub.forked_from_publication_id is None:
        origin_id, origin_author = _public_library_fork_origin(db, document)
        if origin_id is not None:
            pub.forked_from_publication_id, pub.forked_from_author = origin_id, origin_author
    pub.document_id = document.id
    if not pub.summary and pub_visibility == "public":
        pub.summary = _thesis_summary(db, document)
    pub.title = document.title[:400]
    pub.ticker = document.ticker
    pub.author_username = username or pub.author_username
    pub.visibility = pub_visibility
    pub.price_cents = price_cents if pub_visibility == "paid" else None
    version = upload_meta(document).get("version")
    if isinstance(version, int) and version > pub.version:
        pub.version = version
    if pub_visibility != "private" and pub.published_at is None:
        pub.published_at = datetime.now(UTC)


def _review_corrections_chunk(source: KnowledgeDocument) -> str | None:
    """Hallazgos de la revisión del Cerebro como fragmento de la copia.

    Adoptar/sincronizar sin ellos dejaba al Cerebro del adoptante
    repitiendo el error ya corregido (la vía de Comunidad ya los viaja).
    """
    review = (source.metadata_ or {}).get("review")
    findings = review.get("findings") if isinstance(review, dict) else None
    if not isinstance(findings, list) or not findings:
        return None
    lines = ["Correcciones del Cerebro sobre esta tesis adoptada:"]
    for finding in findings:
        if not isinstance(finding, dict) or not finding.get("message"):
            continue
        line = f"- {finding['message']}"
        source_info = finding.get("source")
        if isinstance(source_info, dict) and source_info.get("url"):
            line += f" Fuente: {source_info['url']}"
        lines.append(line)
    return "\n".join(lines) if len(lines) > 1 else None


class KnowledgeLibraryService:
    def __init__(self, provider: LLMProvider | None = None) -> None:
        self.provider = provider or create_background_llm_provider()
        self.parser = DocumentIngestionService()

    def ensure_default_collections(self, db: Session) -> list[KnowledgeCollection]:
        existing = {
            collection.slug: collection
            for collection in db.scalars(select(KnowledgeCollection)).all()
        }
        for name in DEFAULT_KNOWLEDGE_COLLECTIONS:
            slug = _slug(name)
            if slug not in existing:
                collection = KnowledgeCollection(
                    name=name,
                    slug=slug,
                    description=f"Canonical GerarAI collection for {name}.",
                    collection_type="system",
                    metadata_={"default": True},
                )
                db.add(collection)
                existing[slug] = collection
        db.commit()
        return list(
            db.scalars(select(KnowledgeCollection).order_by(KnowledgeCollection.name)).all()
        )

    def create_collection(
        self,
        db: Session,
        *,
        name: str,
        description: str = "",
        collection_type: str = "custom",
    ) -> KnowledgeCollection:
        slug = _slug(name)
        if db.scalar(select(KnowledgeCollection).where(KnowledgeCollection.slug == slug)):
            raise KnowledgeCollectionExistsError(f"Knowledge collection {name!r} already exists")
        collection = KnowledgeCollection(
            name=name.strip(),
            slug=slug,
            description=description.strip(),
            collection_type=collection_type.strip() or "custom",
            metadata_={},
        )
        db.add(collection)
        db.commit()
        db.refresh(collection)
        return collection

    def ingest_bytes(
        self,
        db: Session,
        *,
        title: str,
        content: bytes,
        filename: str,
        document_type: str,
        collection_id: int | None = None,
        author: str | None = None,
        source_url: str | None = None,
        publication_date: date | None = None,
        language: str = "en",
        content_type: str | None = None,
        ticker: str | None = None,
        extra_metadata: dict[str, Any] | None = None,
        version_of_document_id: int | None = None,
        visibility: str = "tenant_private",
        price_cents: int | None = None,
        reject_duplicate: bool = False,
        queue_verified_index: bool = False,
    ) -> dict[str, Any]:
        normalized_ticker = normalize_knowledge_ticker(ticker)
        if not content:
            raise ValueError("Knowledge document is empty")
        if len(content) > MAX_DOCUMENT_BYTES:
            raise ValueError("Knowledge document exceeds 15MB local ingestion limit")
        if document_type not in KNOWLEDGE_DOCUMENT_TYPES:
            raise ValueError(f"Unsupported knowledge document type: {document_type}")
        collection = db.get(KnowledgeCollection, collection_id) if collection_id else None
        if collection_id and collection is None:
            raise ValueError("Knowledge collection not found")

        if visibility not in ("tenant_private", "community"):
            raise ValueError("Unsupported knowledge visibility")
        if visibility == "community" and document_type != "own_thesis":
            # Solo la tesis PROPIA se comparte: un libro o carta de terceros
            # subido por un usuario no se redistribuye a la comunidad.
            raise ValueError("Solo una tesis propia puede compartirse con la comunidad")
        if price_cents is not None and not (0 < price_cents <= 100_000):
            raise ValueError("El precio declarado no es valido")
        if visibility == "community" and not db.info.get("username"):
            raise ValueError(
                "Elige un nombre público en Comunidad antes de compartir tu tesis.")
        # Versionado tipo repo: version explicita (version_of_document_id,
        # solo documentos del propio tenant) o automatica al re-subir el
        # mismo titulo+tipo+ticker. La version anterior se conserva; el
        # Cerebro cita la ultima (sus puntos vectoriales se retiran).
        predecessor: KnowledgeDocument | None = None
        if version_of_document_id is not None:
            predecessor = db.scalar(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.id == version_of_document_id,
                    *tenant_filters(db, KnowledgeDocument),
                )
            )
            if predecessor is None:
                raise ValueError("Knowledge document to version not found")
        else:
            candidates = db.scalars(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.document_type == document_type,
                    *tenant_filters(db, KnowledgeDocument),
                )
                .order_by(desc(KnowledgeDocument.created_at), desc(KnowledgeDocument.id))
                .limit(50)
            ).all()
            wanted_title = _compact(title)
            for candidate in candidates:
                if _is_synced_thesis(candidate):
                    continue
                if _compact(candidate.title) != wanted_title:
                    continue
                if (candidate.ticker or None) != normalized_ticker:
                    continue
                if upload_meta(candidate).get("is_latest") is False:
                    continue
                predecessor = candidate
                break
        predecessor_id = predecessor.id if predecessor else None
        predecessor_upload = upload_meta(predecessor) if predecessor else {}
        predecessor_version = predecessor_upload.get("version")
        predecessor_version = predecessor_version if isinstance(predecessor_version, int) else (1 if predecessor else 0)
        version_group_id = predecessor_upload.get("version_group_id")
        version_group_id = version_group_id if isinstance(version_group_id, int) else predecessor_id
        if predecessor is not None and document_visibility(predecessor) == "community":
            # Nueva version de una tesis publica: sigue publica para que los
            # suscriptores reciban la actualizacion (salvo vuelta a privada
            # explicita desde la UI de visibilidad despues de subir).
            visibility = "community"
            if price_cents is None:
                # El precio también se hereda: sin esto la v2 de una tesis
                # de pago nacía gratis y los suscriptores la sincronizaban
                # sin pasar por el paywall preparado.
                price_cents = _thesis_price_cents(predecessor)

        checksum = hashlib.sha256(content).hexdigest()
        duplicate = db.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.checksum == checksum,
                *tenant_filters(db, KnowledgeDocument),
            )
        )
        if duplicate:
            if reject_duplicate:
                raise KnowledgeUploadDuplicateError(duplicate)
            dup_upload = upload_meta(duplicate)
            if document_visibility(duplicate) == "community" and not (extra_metadata or {}).get("community_thesis"):
                _sync_community_publication(
                    db, duplicate, visibility="community",
                    price_cents=_thesis_price_cents(duplicate))
                db.commit()
            return {
                "status": "duplicate",
                "knowledge_document_id": duplicate.id,
                "checksum": checksum,
                "chunks": 0,
                "version": dup_upload.get("version"),
                "version_group_id": dup_upload.get("version_group_id"),
                "visibility": document_visibility(duplicate),
            }

        tenant_id = session_tenant_id(db)
        if tenant_id is not None:
            current = (
                db.scalar(
                    select(func.count(KnowledgeDocument.id)).where(KnowledgeDocument.tenant_id == tenant_id)
                )
                or 0
            )
            if current >= MAX_TENANT_DOCUMENTS:
                raise ValueError(
                    f"Tenant knowledge document quota exceeded ({MAX_TENANT_DOCUMENTS} documents)"
                )

        extension = _extension(filename, content_type)
        if extension not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported document extension: {extension}")
        # La extraccion (Docling) de un PDF grande tarda minutos. Cerrar la
        # transaccion de lectura antes evita IdleInTransactionSessionTimeout;
        # tambien persiste una coleccion pendiente del llamador.
        db.commit()
        parsed = self.parser._parse(content, filename, extension, content_type)
        if sum(len(block.text.strip()) for block in parsed.blocks) < 20:
            raise ValueError("Knowledge document parser produced too little text")

        storage_uri = DocumentStore().put_bytes(
            "KNOWLEDGE",
            document_type,
            f"{checksum[:12]}-{Path(filename).name}",
            content,
            tenant_id=db.info.get("tenant_id"),
            content_type=content_type or "application/octet-stream",
        )
        document = KnowledgeDocument(
            collection_id=collection.id if collection else None,
            title=title.strip(),
            author=author.strip() if author else None,
            document_type=document_type,
            source_url=source_url,
            storage_uri=storage_uri,
            publication_date=publication_date,
            language=language.strip().lower()[:20] or "en",
            status="ready",
            checksum=checksum,
            ticker=normalized_ticker,
            metadata_={
                "filename": filename,
                "content_type": content_type,
                "parser": parsed.parser,
                "warnings": parsed.warnings,
                "raw_size_bytes": len(content),
                # Privado por defecto y siempre aislado por tenant; solo
                # pasa a comunidad con el opt-in explicito de tesis propia.
                "visibility": visibility,
                **({"public": True, "public_license": "Tesis propia compartida por su autor en la comunidad GerarAI"} if visibility == "community" else {}),
                **({"monetization": {
                    "price_cents": price_cents, "currency": "EUR",
                    "paid_flag_enabled": paid_theses_enabled(),
                    "status": "preparado_sin_cobro" if price_cents else "gratis",
                }} if visibility == "community" else {}),
                **(extra_metadata or {}),
            },
        )
        db.add(document)
        db.flush()
        predecessor_lineage = (predecessor.metadata_ or {}).get("forked_from") if predecessor else None
        document.metadata_ = {
            **document.metadata_,
            **({"forked_from": predecessor_lineage} if isinstance(predecessor_lineage, dict) else {}),
            # Clave de primer nivel para consultar el grupo sin JSON anidado.
            "version_group_id": version_group_id or document.id,
            "upload": {
                "version": predecessor_version + 1,
                "version_group_id": version_group_id or document.id,
                "supersedes_document_id": predecessor_id,
                "superseded_by_document_id": None,
                "is_latest": True,
                "original_filename": filename,
                "format": extension.lstrip("."),
            },
        }
        withdrawn: list[int] = []
        if predecessor_id is not None:
            previous = db.scalar(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.id == predecessor_id,
                    *tenant_filters(db, KnowledgeDocument),
                )
            )
            if previous is not None:
                prev_meta = dict(previous.metadata_ or {})
                prev_upload = dict(prev_meta.get("upload") or {})
                prev_upload.update({
                    "version": predecessor_version,
                    "version_group_id": version_group_id or predecessor_id,
                    "is_latest": False,
                    "superseded_by_document_id": document.id,
                })
                prev_meta["upload"] = prev_upload
                previous.metadata_ = prev_meta
                if queue_verified_index:
                    from app.services.knowledge_rag.withdrawal import detach_document

                    withdrawn = detach_document(db, previous)

        chunks = self.parser._chunk_blocks(
            parsed.blocks,
            checksum,
            parsed.parser,
            filename,
            source_url,
        )
        evidence = build_ingestion_evidence(
            tenant_id=db.info.get("tenant_id"), document_id=f"knowledge:{document.id}",
            checksum=checksum, source_type=document_type, chunks=chunks, url=source_url,
            author=author, published_on=publication_date, language=document.language,
        )
        document.metadata_ = {**document.metadata_, "evidence_contract": evidence}
        for index, payload in enumerate(chunks):
            payload["metadata"] = {
                **payload["metadata"],
                "evidence_source_id": evidence.get("source_id"),
                "evidence_chunk_id": evidence.get("chunks", [{}] * len(chunks))[index].get("chunk_id"),
            }
            block_metadata = payload["metadata"].get("block_metadata") or []
            page = next(
                (
                    item.get("page")
                    for item in block_metadata
                    if isinstance(item, dict) and isinstance(item.get("page"), int)
                ),
                None,
            )
            db.add(
                KnowledgeChunk(
                    knowledge_document_id=document.id,
                    chunk_index=index,
                    content=payload["text"],
                    page_number=page,
                    token_count=len(payload["text"].split()),
                    source_locator={
                        "knowledge_document_id": document.id,
                        "chunk_index": index,
                        "page": page,
                        "source_url": source_url,
                    },
                    metadata_=payload["metadata"],
                )
            )
        if visibility == "community" and not (extra_metadata or {}).get("community_thesis"):
            _sync_community_publication(
                db, document, visibility=visibility, price_cents=price_cents,
                predecessor_id=predecessor_id)
        document_id = document.id
        db.commit()
        if withdrawn:
            from app.services.knowledge_rag.withdrawal import purge_vectors

            purge_vectors(tenant_id, withdrawn)
        if queue_verified_index:
            from app.services.knowledge_rag.library_index import queue_library_document

            queue_library_document(db, document_id)
        db.refresh(document)
        vector_index = {"status": "disabled", "chunks_indexed": 0}
        if os.getenv("CAVAAI_ENABLE_VECTOR_INGEST") == "1":
            from app.services.rag import RAGIndex

            try:
                vector_index = {
                    "status": "attempted",
                    **RAGIndex().ingest_knowledge_document(db, document),
                }
            except Exception as exc:
                # El documento y sus fragmentos ya estan guardados: un
                # fallo del indice (Qdrant caido, modelo de embeddings,
                # dims) no debe convertir la subida en un 502 que invita a
                # re-subir el mismo archivo. Queda guardado y NO buscable,
                # dicho tal cual; el backfill --missing-only lo repara.
                logger.warning(
                    "knowledge vector index failed for document %s: %s",
                    document.id,
                    extraction_error_message(exc),
                )
                vector_index = {
                    "status": "failed",
                    "chunks_indexed": 0,
                    "error": extraction_error_message(exc),
                }
        if predecessor_id is not None and os.getenv("CAVAAI_ENABLE_VECTOR_INGEST") == "1":
            # El Cerebro cita la ultima version: fuera los puntos de la
            # anterior (los fragmentos y el original quedan en Biblioteca).
            try:
                from app.services.rag import RAGIndex

                tenant_for_index = session_tenant_id(db)
                if tenant_for_index is not None:
                    RAGIndex().delete_knowledge_document_points(tenant_for_index, predecessor_id)
            except Exception:
                logger.warning("could not retire superseded vectors for %s", predecessor_id)
        if predecessor_id is not None:
            KnowledgeLibraryService._notify_subscribers(
                db, version_group_id=version_group_id or predecessor_id,
                new_document_id=document.id, new_version=predecessor_version + 1,
            )
        indexed = int(vector_index.get("chunks_indexed") or 0)
        return {
            "status": "ingested",
            "display_status": document_display_status(
                document.status, len(chunks), indexed
            ),
            "pending_chunks": pending_chunk_count(len(chunks), indexed),
            "knowledge_document_id": document.id,
            "collection_id": document.collection_id,
            "checksum": checksum,
            "chunks": len(chunks),
            "parser": parsed.parser,
            "storage_uri": storage_uri,
            "warnings": parsed.warnings,
            "vector_index": vector_index,
            "version": predecessor_version + 1,
            "version_group_id": version_group_id or document.id,
            "supersedes_document_id": predecessor_id,
            "visibility": visibility,
        }

    async def propose_principles(
        self,
        db: Session,
        document: KnowledgeDocument,
        *,
        progress: Callable[[int, int], None] | None = None,
    ) -> list[InvestmentPrinciple]:
        result = await self.extract_principle_batches(db, document, progress=progress)
        return result["principles"]

    async def extract_principle_batches(
        self,
        db: Session,
        document: KnowledgeDocument,
        *,
        progress: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        chunks = list(
            db.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.knowledge_document_id == document.id)
                .order_by(KnowledgeChunk.chunk_index)
            ).all()
        )
        if not chunks:
            raise ValueError("Knowledge document has no chunks")
        batches = self._principle_batches(chunks)
        hy4_mode = getattr(self.provider, "name", "") == "hy4-go-zero"
        if hy4_mode:
            # Durable in-progress marker survives worker time limits/restarts.
            # A retry may not silently repeat an already admitted LLM run.
            if (document.metadata_ or {}).get("hy4_principle_run_state") in {"in_progress", "blocked"}:
                raise ProviderDisabledError("Hy4 extraction stopped; operator review required before retry")
            if len(batches) > 3:
                raise ProviderDisabledError("Hy4 extraction limited to three batches; split this document")
            state = KnowledgeDocument.metadata_["hy4_principle_run_state"].as_string()
            claimed = db.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.id == document.id,
                       or_(state.is_(None), state.not_in(["in_progress", "blocked"])))
                .values(metadata_={**(document.metadata_ or {}), "hy4_principle_run_state": "in_progress"})
                .returning(KnowledgeDocument.id)
                .execution_options(synchronize_session=False)
            ).scalar_one_or_none()
            if claimed is None:
                raise ProviderDisabledError("Hy4 extraction already admitted; no duplicate run")
            db.commit()
            db.refresh(document)
        companies = {
            company.ticker.upper(): company.id for company in db.scalars(select(Company)).all()
        }
        created: list[InvestmentPrinciple] = []
        exact_duplicates = 0
        semantic_duplicates = 0
        # El bucle de lotes es el unico lugar del motor que puede disparar
        # muchas llamadas seguidas (un documento de 1 MB son ~40 lotes), y era
        # el unico sin gate de presupuesto: 40 llamadas sin pasar por
        # budget.can_spend ni por budget.record. Se comprueba por lote con un
        # tope por llamada derivado del tamano real del prompt.
        budget = BudgetController()
        budget_stopped = False
        batches_processed = 0
        for batch_index, batch in enumerate(batches, start=1):
            source = "\n\n".join(
                f"[chunk:{chunk.id} page:{chunk.page_number or 'unknown'} "
                f"section:{chunk.section_title or 'unknown'}]\n{chunk.content}"
                for chunk in batch
            )
            # Estimacion con el tamano real del prompt (~4 caracteres por token)
            # y el max_tokens de la llamada, en vez del 0.02 plano que usan otros
            # sitios: aqui el input es de 24.000 caracteres por lote.
            planned_cost_eur = 0 if hy4_mode else budget.estimate_cost_eur(
                getattr(self.provider, "name", "") or "",
                input_tokens=len(source) // 4,
                output_tokens=3000,
            )
            if not budget.can_spend(db, planned_cost_eur):
                logger.info(
                    "principle extraction stopped at batch %s/%s: budget",
                    batch_index,
                    len(batches),
                )
                budget_stopped = True
                break
            # Nada pendiente de escritura en este punto: el commit cierra la
            # transaccion de lectura (chunks/companies/can_spend) para que el
            # await del LLM (segundos o minutos) no deje la sesion "idle in
            # transaction" reteniendo locks. chunks, companies y document ya
            # estan materializados y expire_on_commit=False los mantiene.
            db.commit()
            try:
                response = await self.provider.complete(
                    LLMRequest(
                        messages=[
                            Message(
                                "system",
                                get_prompt("investment_principles").text,
                            ),
                            Message("user", source),
                        ],
                        task="main_financial_analysis",
                        temperature=0,
                        max_tokens=3000,
                        response_format=ResponseFormat.json_schema(
                            self._principle_schema(),
                            name="investment_principles",
                            strict=True,
                        ),
                        metadata={
                            "prompt_version": PRINCIPLE_PROMPT_VERSION,
                            "batch_index": str(batch_index),
                            "batch_count": str(len(batches)),
                        },
                    )
                )
            except Exception as exc:
                if not hy4_mode:
                    raise
                # Avoid the actor's generic 429/5xx/transport retry policy.
                document.metadata_ = {**(document.metadata_ or {}), "hy4_principle_run_state": "blocked"}
                db.commit()
                raise ProviderDisabledError("Hy4 extraction stopped; no automatic retry or fallback") from exc
            # El gasto ya ocurrio: se contabiliza ANTES de validar la salida, para
            # que una respuesta invalida tampoco desaparezca de budget_usage.
            budget.record(
                db,
                response.model,
                "investment_principles",
                0 if hy4_mode else budget.estimate_cost_eur(
                    response.model,
                    response.usage.input_tokens,
                    response.usage.output_tokens,
                ),
                response.usage.total_tokens,
                commit=False,
            )
            try:
                payload = parse_json_response(response.text)
                if not isinstance(payload, dict) or not isinstance(
                    payload.get("principles"), list
                ):
                    raise ValueError("Invalid investment principle extraction response")
            except Exception as exc:
                # El actor hace rollback antes de escribir job.error: lo que no se
                # commitea aqui (gasto, estado hy4) se perderia.
                exc.diagnostic = extraction_diagnostic(  # type: ignore[attr-defined]
                    exc,
                    response=response,
                    batch_index=batch_index,
                    batch_count=len(batches),
                    source_chars=len(source),
                    max_tokens=3000,
                )
                if hy4_mode:
                    document.metadata_ = {
                        **(document.metadata_ or {}),
                        "hy4_principle_run_state": "blocked",
                    }
                db.commit()
                raise
            chunks_by_id = {chunk.id: chunk for chunk in batch}
            for item in payload["principles"]:
                outcome = self._create_principle_candidate(
                    db,
                    document=document,
                    chunks_by_id=chunks_by_id,
                    companies=companies,
                    item=item,
                    response=response,
                    batch_index=batch_index,
                    batch_count=len(batches),
                )
                if outcome is None:
                    continue
                if isinstance(outcome, InvestmentPrinciple):
                    created.append(outcome)
                    if outcome.semantic_duplicate_of_id is not None:
                        semantic_duplicates += 1
                else:
                    exact_duplicates += 1
            db.commit()
            batches_processed += 1
            if progress:
                progress(batch_index, len(batches))

        if hy4_mode:
            document.metadata_ = {**(document.metadata_ or {}), "hy4_principle_run_state": "completed"}
            db.commit()
        contradictions = self._contradictions(created)
        return {
            "principles": created,
            "batch_count": len(batches),
            # Corte por presupuesto: el documento NO esta completo. El llamador
            # lo marca "partial" en vez de "completed".
            "budget_stopped": budget_stopped,
            "batches_processed": batches_processed,
            "exact_duplicates": exact_duplicates,
            "semantic_duplicates": semantic_duplicates,
            "contradictions": contradictions,
        }

    def decide_principle(
        self,
        db: Session,
        principle: InvestmentPrinciple,
        *,
        action: str,
        actor: str,
    ) -> InvestmentPrinciple:
        if principle.status != "proposed":
            raise ValueError("Only proposed principles can be approved or rejected")
        if action not in {"approve", "reject"}:
            raise ValueError("Principle action must be approve or reject")
        principle.status = "approved" if action == "approve" else "rejected"
        principle.approved_by = actor
        principle.approved_at = datetime.now(UTC)
        db.commit()
        db.refresh(principle)
        return principle

    def merge_principle(
        self,
        db: Session,
        principle: InvestmentPrinciple,
        *,
        canonical: InvestmentPrinciple,
        actor: str,
    ) -> InvestmentPrinciple:
        if principle.status != "proposed":
            raise ValueError("Only proposed principles can be merged")
        if canonical.id == principle.id or canonical.status not in {"proposed", "approved"}:
            raise ValueError("Merge target must be another active principle")
        principle.status = "merged"
        principle.semantic_duplicate_of_id = canonical.id
        principle.canonical_principle_id = canonical.canonical_principle_id or canonical.id
        principle.approved_by = actor
        principle.approved_at = datetime.now(UTC)
        db.commit()
        db.refresh(principle)
        return principle

    def revise_principle(
        self,
        db: Session,
        principle: InvestmentPrinciple,
        *,
        changes: dict[str, Any],
        actor: str,
    ) -> InvestmentPrinciple:
        if principle.status in {"rejected", "merged", "superseded"}:
            raise ValueError("Only active principles can be revised")
        values = {
            "principle": str(changes.get("principle", principle.principle)).strip(),
            "category": str(changes.get("category", principle.category)).strip()[:120],
            "application_conditions": self._strings(
                changes.get("application_conditions", principle.application_conditions)
            ),
            "exceptions": self._strings(changes.get("exceptions", principle.exceptions)),
        }
        if not values["principle"]:
            raise ValueError("Principle text is required")
        canonical_id = principle.canonical_principle_id or principle.id
        version = (
            db.scalar(
                select(InvestmentPrinciple.version)
                .where(
                    (InvestmentPrinciple.id == canonical_id)
                    | (InvestmentPrinciple.canonical_principle_id == canonical_id),
                    *tenant_filters(db, InvestmentPrinciple),
                )
                .order_by(desc(InvestmentPrinciple.version))
                .limit(1)
            )
            or principle.version
        ) + 1
        revised = InvestmentPrinciple(
            knowledge_document_id=principle.knowledge_document_id,
            knowledge_chunk_id=principle.knowledge_chunk_id,
            collection_id=principle.collection_id,
            **values,
            principle_fingerprint=self.principle_fingerprint(**values),
            canonical_principle_id=canonical_id,
            version=version,
            applies_to_company_ids=changes.get(
                "applies_to_company_ids", principle.applies_to_company_ids
            ),
            exact_fragment=str(changes.get("exact_fragment", principle.exact_fragment)),
            page_number=changes.get("page_number", principle.page_number),
            author=changes.get("author", principle.author),
            confidence=Decimal(str(changes.get("confidence", principle.confidence))),
            status="proposed",
            metadata_={
                **(principle.metadata_ or {}),
                "revised_from_id": principle.id,
                "revised_by": actor,
            },
        )
        db.add(revised)
        db.flush()
        principle.superseded_by_id = revised.id
        principle.status = "superseded"
        db.commit()
        db.refresh(revised)
        return revised

    @staticmethod
    def principle_fingerprint(
        *,
        principle: str,
        category: str,
        application_conditions: list[str],
        exceptions: list[str],
    ) -> str:
        canonical = json.dumps(
            {
                "principle": _compact(principle),
                "category": _compact(category),
                "conditions": sorted(_compact(item) for item in application_conditions),
                "exceptions": sorted(_compact(item) for item in exceptions),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode()).hexdigest()

    def _create_principle_candidate(
        self,
        db: Session,
        *,
        document: KnowledgeDocument,
        chunks_by_id: dict[int, KnowledgeChunk],
        companies: dict[str, int],
        item: Any,
        response: Any,
        batch_index: int,
        batch_count: int,
    ) -> InvestmentPrinciple | str | None:
        if not isinstance(item, dict):
            return None
        chunk_id = self._integer(item.get("chunk_id"))
        chunk = chunks_by_id.get(chunk_id) if chunk_id is not None else None
        fragment = str(item.get("exact_fragment") or "").strip()
        text = str(item.get("principle") or "").strip()
        if (
            chunk is None
            or not text
            or not fragment
            or _compact(fragment) not in _compact(chunk.content)
        ):
            return None
        category = str(item.get("category") or "general")[:120]
        conditions = self._strings(item.get("application_conditions"))
        exceptions = self._strings(item.get("exceptions"))
        fingerprint = self.principle_fingerprint(
            principle=text,
            category=category,
            application_conditions=conditions,
            exceptions=exceptions,
        )
        existing = db.scalar(
            select(InvestmentPrinciple)
            .where(
                InvestmentPrinciple.principle_fingerprint == fingerprint,
                InvestmentPrinciple.status.in_(["proposed", "approved"]),
            )
            .order_by(InvestmentPrinciple.id)
        )
        if existing:
            return "exact_duplicate"
        semantic = self._semantic_duplicate(db, text)
        confidence = max(0.0, min(1.0, float(item.get("confidence") or 0)))
        principle = InvestmentPrinciple(
            knowledge_document_id=document.id,
            knowledge_chunk_id=chunk.id,
            collection_id=document.collection_id,
            principle=text,
            principle_fingerprint=fingerprint,
            semantic_duplicate_of_id=semantic.id if semantic else None,
            canonical_principle_id=(
                semantic.canonical_principle_id or semantic.id if semantic else None
            ),
            version=1,
            category=category,
            application_conditions=conditions,
            exceptions=exceptions,
            applies_to_company_ids=[
                companies[ticker.upper()]
                for ticker in self._strings(item.get("company_tickers"))
                if ticker.upper() in companies
            ],
            exact_fragment=fragment,
            page_number=chunk.page_number,
            author=document.author,
            confidence=Decimal(str(confidence)),
            status="proposed",
            metadata_={
                "model": response.model,
                "provider": response.provider,
                "request_id": response.request_id,
                "prompt_version": PRINCIPLE_PROMPT_VERSION,
                "batch_index": batch_index,
                "batch_count": batch_count,
                "requires_duplicate_review": semantic is not None,
            },
        )
        db.add(principle)
        db.flush()
        return principle

    @staticmethod
    def _principle_batches(chunks: list[KnowledgeChunk]) -> list[list[KnowledgeChunk]]:
        batches: list[list[KnowledgeChunk]] = []
        current: list[KnowledgeChunk] = []
        current_chars = 0
        current_section: str | None = None
        for chunk in chunks:
            section = _compact(chunk.section_title or "") or None
            section_break = bool(
                current and section and current_section and section != current_section
            )
            size_break = bool(
                current
                and (
                    current_chars + len(chunk.content) > PRINCIPLE_BATCH_MAX_CHARS
                    or len(current) >= PRINCIPLE_BATCH_MAX_CHUNKS
                )
            )
            if section_break or size_break:
                batches.append(current)
                current = []
                current_chars = 0
            current.append(chunk)
            current_chars += len(chunk.content)
            current_section = section or current_section
        if current:
            batches.append(current)
        return batches

    def _semantic_duplicate(
        self, db: Session, text: str
    ) -> InvestmentPrinciple | None:
        candidates = db.scalars(
            select(InvestmentPrinciple).where(
                InvestmentPrinciple.status.in_(["proposed", "approved"])
            )
        ).all()
        tokens = self._semantic_tokens(text)
        best: tuple[float, InvestmentPrinciple] | None = None
        for candidate in candidates:
            candidate_tokens = self._semantic_tokens(candidate.principle)
            union = tokens | candidate_tokens
            score = len(tokens & candidate_tokens) / len(union) if union else 0
            if score >= 0.82 and (best is None or score > best[0]):
                best = (score, candidate)
        return best[1] if best else None

    @staticmethod
    def _semantic_tokens(text: str) -> set[str]:
        stop = {"a", "an", "and", "for", "in", "of", "the", "to", "with"}
        return {
            token
            for token in re.findall(r"[a-z0-9]+", text.lower())
            if token not in stop
        }

    def _contradictions(self, principles: list[InvestmentPrinciple]) -> list[dict[str, int]]:
        contradictions: list[dict[str, int]] = []
        negations = {"avoid", "never", "not", "reject", "without"}
        for index, left in enumerate(principles):
            left_tokens = self._semantic_tokens(left.principle)
            for right in principles[index + 1 :]:
                right_tokens = self._semantic_tokens(right.principle)
                overlap = left_tokens | right_tokens
                similarity = (
                    len(left_tokens & right_tokens) / len(overlap) if overlap else 0
                )
                left_negative = bool(left_tokens & negations)
                right_negative = bool(right_tokens & negations)
                if similarity >= 0.55 and left_negative != right_negative:
                    contradictions.append({"left_id": left.id, "right_id": right.id})
        return contradictions

    @staticmethod
    def document_dict(
        document: KnowledgeDocument,
        *,
        shared: bool = False,
        freshness: dict[int, dict[str, Any]] | None = None,
        viewer_tenant_id: int | None = None,
    ) -> dict:
        """Serializacion de un documento con su frescura (W-G7).

        ``freshness`` es el mapa de ``_documents_freshness`` (una consulta
        para toda la pagina). Sin el, chunk_count/rag_* quedan en None
        («sin calcular», nunca 0 inventado); la frescura por fechas siempre
        se calcula, porque es pura.
        """
        fresh = document_freshness(document)
        counts = (freshness or {}).get(document.id, {})
        if shared and getattr(document, "tenant_id", None) != viewer_tenant_id:
            # Documento de OTRO tenant: solo metadatos publicos de catalogo.
            # Antes viajaba metadata_ entera (filename original, parser,
            # review, subscription, adopted/forked, monetizacion interna),
            # checksum, collection_id y la coleccion RAG del autor.
            price = _thesis_price_cents(document)
            return {
                "id": document.id,
                "collection_id": None,
                "title": document.title,
                "author": document.author,
                "document_type": document.document_type,
                "source_url": document.source_url,
                "publication_date": document.publication_date,
                "language": document.language,
                "status": document.status,
                "display_status": document_display_status(
                    document.status,
                    counts.get("chunk_count"),
                    counts.get("rag_indexed_chunks"),
                ),
                "pending_chunks": pending_chunk_count(
                    counts.get("chunk_count"), counts.get("rag_indexed_chunks")
                ),
                "checksum": None,
                "ticker": document.ticker,
                "metadata": {"visibility": document_visibility(document)},
                "created_at": document.created_at,
                "ingested_at": fresh["ingested_at"],
                "chunk_count": counts.get("chunk_count"),
                "rag_indexed_chunks": counts.get("rag_indexed_chunks"),
                "rag_collection": None,
                "stale": fresh["stale"],
                "stale_reference_date": fresh["stale_reference_date"],
                "shared": True,
                "version": upload_meta(document).get("version"),
                "version_group_id": upload_meta(document).get("version_group_id"),
                "is_latest": upload_meta(document).get("is_latest", True),
                "supersedes_document_id": None,
                "visibility": document_visibility(document),
                "original_filename": None,
                "format": upload_meta(document).get("format"),
                "monetization": (
                    {"price_cents": price} if price else None
                ),
                "adopted_from": None,
                "forked_from": None,
                "subscription": None,
                "review": None,
            }
        return {
            "id": document.id,
            "collection_id": document.collection_id,
            "title": document.title,
            "author": document.author,
            "document_type": document.document_type,
            "source_url": document.source_url,
            "publication_date": document.publication_date,
            "language": document.language,
            "status": document.status,
            "display_status": document_display_status(
                document.status,
                counts.get("chunk_count"),
                counts.get("rag_indexed_chunks"),
            ),
            "pending_chunks": pending_chunk_count(
                counts.get("chunk_count"), counts.get("rag_indexed_chunks")
            ),
            "checksum": document.checksum,
            "ticker": document.ticker,
            "metadata": document.metadata_,
            "created_at": document.created_at,
            "ingested_at": fresh["ingested_at"],
            "chunk_count": counts.get("chunk_count"),
            "rag_indexed_chunks": counts.get("rag_indexed_chunks"),
            "rag_collection": counts.get("rag_collection"),
            "stale": fresh["stale"],
            "stale_reference_date": fresh["stale_reference_date"],
            "shared": shared,
            "version": upload_meta(document).get("version"),
            "version_group_id": upload_meta(document).get("version_group_id"),
            "is_latest": upload_meta(document).get("is_latest", True),
            "supersedes_document_id": upload_meta(document).get("supersedes_document_id"),
            "visibility": document_visibility(document),
            "original_filename": upload_meta(document).get("original_filename")
                or (document.metadata_ or {}).get("filename"),
            "format": upload_meta(document).get("format"),
            "monetization": (document.metadata_ or {}).get("monetization"),
            "adopted_from": (document.metadata_ or {}).get("adopted_from"),
            "forked_from": (document.metadata_ or {}).get("forked_from"),
            "subscription": (document.metadata_ or {}).get("subscription"),
            "review": (document.metadata_ or {}).get("review"),
        }

    @staticmethod
    def _documents_freshness(
        db: Session, documents: list[KnowledgeDocument], *, shared: bool = False
    ) -> dict[int, dict[str, Any]]:
        """chunk_count + chunks indexados en Qdrant + coleccion, en UNA consulta.

        ``include_all_tenants``: los ids ya vienen de listas autorizadas
        (propias o publicas compartidas); el filtro de tenant impediria
        contar los fragmentos de un documento compartido de otro tenant.
        ``count(qdrant_point_id)`` solo cuenta los no nulos: son los puntos
        que el indice de busqueda (RAGIndex) llego a insertar.
        """
        ids = [document.id for document in documents]
        counts: dict[int, tuple[int, int]] = {}
        if ids:
            statement = (
                select(
                    KnowledgeChunk.knowledge_document_id,
                    func.count(KnowledgeChunk.id),
                    func.count(KnowledgeChunk.qdrant_point_id),
                )
                .where(KnowledgeChunk.knowledge_document_id.in_(ids))
                .group_by(KnowledgeChunk.knowledge_document_id)
            )
            if shared:
                # Documento publico compartido de otro tenant: sus fragmentos son de ese tenant.
                statement = statement.execution_options(include_all_tenants=True)
            else:
                # Documento propio: solo fragmentos del tenant activo.
                statement = statement.where(*tenant_filters(db, KnowledgeChunk))
            rows = db.execute(statement).all()
            counts = {
                int(row[0]): (int(row[1] or 0), int(row[2] or 0)) for row in rows
            }
        rag_collection = _rag_collection_name()
        return {
            document.id: {
                "chunk_count": counts.get(document.id, (0, 0))[0],
                "rag_indexed_chunks": counts.get(document.id, (0, 0))[1],
                "rag_collection": rag_collection,
            }
            for document in documents
        }

    @staticmethod
    def _shared_public_documents(
        db: Session,
        *,
        document_type: str | None = None,
        document_types: tuple[str, ...] | None = None,
        language: str | None = None,
        status: str | None = None,
        ticker: str | None = None,
        extra_conditions: list[Any] | None = None,
    ) -> list[KnowledgeDocument]:
        if session_tenant_id(db) is None:
            return []
        statement = (
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.document_type.in_(sorted(PUBLIC_KNOWLEDGE_DOCUMENT_TYPES | {"own_thesis"})),
                KnowledgeDocument.metadata_["upload"]["is_latest"].as_boolean().is_not(False),
            )
            .order_by(desc(KnowledgeDocument.created_at), KnowledgeDocument.id.asc())
            .execution_options(include_all_tenants=True)
        )
        if document_type is not None:
            statement = statement.where(KnowledgeDocument.document_type == document_type)
        if document_types:
            statement = statement.where(KnowledgeDocument.document_type.in_(document_types))
        if language:
            statement = statement.where(func.lower(KnowledgeDocument.language) == language.lower())
        if status is not None:
            statement = statement.where(KnowledgeDocument.status == status)
        if ticker is not None and ticker.strip():
            statement = statement.where(KnowledgeDocument.ticker == ticker.strip().upper())
        for cond in extra_conditions or ():
            statement = statement.where(cond)
        deduped: dict[str, KnowledgeDocument] = {}
        for document in db.scalars(statement).all():
            if not is_publicly_shareable_knowledge_doc(document):
                continue
            key = document.checksum or f"{document.document_type}:{_compact(document.title)}:{_compact(document.author or '')}"
            existing = deduped.get(key)
            if existing is None or (existing.status != "ready" and document.status == "ready"):
                deduped[key] = document
        return list(deduped.values())

    @staticmethod
    def _document_filters(
        *,
        collection_id: int | None = None,
        document_type: str | None = None,
        document_types: tuple[str, ...] | None = None,
        language: str | None = None,
        status: str | None = None,
        ticker: str | None = None,
    ) -> list[Any]:
        filters: list[Any] = []
        if collection_id is not None:
            filters.append(KnowledgeDocument.collection_id == collection_id)
        if document_type is not None:
            filters.append(KnowledgeDocument.document_type == document_type)
        if document_types:
            filters.append(KnowledgeDocument.document_type.in_(document_types))
        if language:
            filters.append(func.lower(KnowledgeDocument.language) == language.lower())
        if status is not None:
            filters.append(KnowledgeDocument.status == status)
        if ticker is not None and ticker.strip():
            filters.append(KnowledgeDocument.ticker == ticker.strip().upper())
        return filters

    @staticmethod
    def list_documents(
        db: Session, *, collection_id: int | None = None, limit: int = 200,
        offset: int = 0, document_type: str | None = None,
        document_types: tuple[str, ...] | None = None,
        language: str | None = None, status: str | None = None,
        ticker: str | None = None,
    ) -> list[dict]:
        filters = KnowledgeLibraryService._document_filters(
            collection_id=collection_id,
            document_type=document_type,
            document_types=document_types,
            language=language,
            status=status,
            ticker=ticker,
        )
        statement = (
            select(KnowledgeDocument)
            .where(*filters)
            .order_by(desc(KnowledgeDocument.created_at), desc(KnowledgeDocument.id))
            .limit(limit).offset(offset)
        )
        own_rows = list(db.scalars(statement).all())
        if own_rows:
            freshness = KnowledgeLibraryService._documents_freshness(db, own_rows)
            return [
                KnowledgeLibraryService.document_dict(document, shared=False, freshness=freshness)
                for document in own_rows
            ]
        if collection_id is not None or session_tenant_id(db) is None:
            return []
        # El catálogo compartido solo sustituye a una biblioteca propia
        # VACÍA, no a un filtro sin resultados: filtrar «Libros» sin
        # libros propios no puede enseñar libros compartidos como si
        # fueran de la biblioteca (antes own_total llevaba el filtro).
        own_library_total = db.scalar(
            select(func.count())
            .select_from(KnowledgeDocument)
            .where(*tenant_filters(db, KnowledgeDocument))
        ) or 0
        if own_library_total > 0:
            return []
        shared = KnowledgeLibraryService._shared_public_documents(
            db, document_type=document_type, document_types=document_types,
            language=language, status=status, ticker=ticker,
        )
        page = shared[offset : offset + limit]
        freshness = KnowledgeLibraryService._documents_freshness(db, page, shared=True)
        return [
            KnowledgeLibraryService.document_dict(document, shared=True, freshness=freshness, viewer_tenant_id=session_tenant_id(db))
            for document in page
        ]

    @staticmethod
    def library_index_totals(db: Session) -> dict[str, int | float]:
        """Totales de buscabilidad de TODA la biblioteca del tenant.

        La pagina solo ve 20 documentos: sin este agregado, 3.194
        fragmentos pendientes y 2 documentos sin texto (auditoria
        2026-12-14) quedaban invisibles salvo recorriendo paginas.
        Agregados con filtro de tenant explicito, como en la ruta.

        Estados con criterio (auditoria 2026-12-15, 27 % no buscable):
        solo un documento ``ready`` (texto extraido) puede estar «sin
        texto» o pendiente de indexar; uno en cola/en curso aun no ha
        terminado de extraer y contarlo como sin texto era falso. Se
        separan no-buscable (0 indexados) de parcialmente buscable y se
        publica el porcentaje buscable para que la UI no tenga que
        derivarlo ni redondearlo distinto.
        """
        doc_filters = tenant_filters(db, KnowledgeDocument)
        documents = db.scalar(
            select(func.count()).select_from(KnowledgeDocument).where(*doc_filters)
        ) or 0
        ready_filters = (*doc_filters, KnowledgeDocument.status == "ready")
        chunk_row = db.execute(
            select(
                func.count(KnowledgeChunk.id),
                func.count(KnowledgeChunk.qdrant_point_id),
            )
            .join(
                KnowledgeDocument,
                KnowledgeDocument.id == KnowledgeChunk.knowledge_document_id,
            )
            .where(*ready_filters)
        ).one()
        chunks = int(chunk_row[0] or 0)
        indexed = int(chunk_row[1] or 0)
        without_text = db.scalar(
            select(func.count())
            .select_from(KnowledgeDocument)
            .where(
                *ready_filters,
                ~exists(
                    select(KnowledgeChunk.id).where(
                        KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id
                    )
                ),
            )
        ) or 0
        # Por documento ready con fragmentos: totalmente / parcialmente /
        # nada buscable, en una sola pasada agrupada.
        per_document = (
            select(
                KnowledgeChunk.knowledge_document_id.label("document_id"),
                func.count(KnowledgeChunk.id).label("total"),
                func.count(KnowledgeChunk.qdrant_point_id).label("indexed"),
            )
            .join(
                KnowledgeDocument,
                KnowledgeDocument.id == KnowledgeChunk.knowledge_document_id,
            )
            .where(*ready_filters)
            .group_by(KnowledgeChunk.knowledge_document_id)
            .subquery()
        )
        state_row = db.execute(
            select(
                func.sum(case((per_document.c.indexed == 0, 1), else_=0)),
                func.sum(
                    case(
                        (
                            (per_document.c.indexed > 0)
                            & (per_document.c.indexed < per_document.c.total),
                            1,
                        ),
                        else_=0,
                    )
                ),
                func.sum(
                    case((per_document.c.indexed >= per_document.c.total, 1), else_=0)
                ),
            ).select_from(per_document)
        ).one()
        not_searchable = int(state_row[0] or 0)
        partially = int(state_row[1] or 0)
        fully = int(state_row[2] or 0)
        return {
            "documents": int(documents),
            "chunks": chunks,
            "indexed_chunks": indexed,
            "pending_chunks": max(chunks - indexed, 0),
            # Sin fragmentos pero con documentos sin texto no es «100 %
            # buscable»: no hay nada que buscar. 100 solo si tampoco hay
            # documentos ready esperando texto.
            "searchable_pct": (
                round(100.0 * indexed / chunks, 1)
                if chunks
                else (0.0 if without_text else 100.0)
            ),
            "documents_without_text": int(without_text),
            "documents_not_fully_searchable": not_searchable + partially,
            "documents_not_searchable": not_searchable,
            "documents_partially_searchable": partially,
            "documents_fully_searchable": fully,
        }

    @staticmethod
    def shared_documents_page(
        db: Session, *, limit: int = 50, offset: int = 0,
        document_types: tuple[str, ...] | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        shared = KnowledgeLibraryService._shared_public_documents(
            db, document_types=document_types, language=language,
        )
        if not shared:
            return {"items": [], "total": 0, "collection_counts": {}, "index_totals": None}
        page = shared[offset : offset + limit]
        freshness = KnowledgeLibraryService._documents_freshness(db, page, shared=True)
        return {
            "items": [
                KnowledgeLibraryService.document_dict(document, shared=True, freshness=freshness, viewer_tenant_id=session_tenant_id(db))
                for document in page
            ],
            "total": len(shared),
            "library_total": len(shared),
            "collection_counts": {},
            "index_totals": None,
            "scope": "shared",
        }

    @staticmethod
    def _search_term_condition(
        db: Session, term: str, *, include_all_tenants: bool = False
    ):
        """Una palabra de la busqueda: titulo, autor, ticker o texto de un fragmento.

        El texto vive en ``KnowledgeChunk.content`` (Postgres, no Qdrant): un
        ILIKE por termino basta a esta escala (cientos de documentos por
        tenant), sin indice nuevo ni migracion. ``include_all_tenants`` solo
        lo usa el catalogo publico compartido, cuya consulta ya va con esa
        opcion; en el camino propio el filtro explicito de tenant es la
        segunda capa (ver _scope_tenant_queries).
        """
        pattern = KnowledgeLibraryService._ilike_pattern(term)
        chunk_filters = [] if include_all_tenants else tenant_filters(db, KnowledgeChunk)
        # correlate explicito solo al documento: la consulta de candidatos
        # tambien hace outerjoin a la coleccion, y con auto-correlacion el
        # EXISTS de coleccion correlacionaba documento Y coleccion, se
        # quedaba sin FROM y SQLAlchemy rechazaba la consulta entera.
        chunk_match = exists(
            select(1).where(
                KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id,
                KnowledgeChunk.content.ilike(pattern, escape="\\"),
                *chunk_filters,
            ).correlate(KnowledgeDocument)
        )
        # Metadatos de identidad: nombre de fichero original y demás
        # Solo ``filename`` de los metadatos: el JSON entero casaba las
        # claves internas («_» encontraba todo). Colección, tipo,
        # idioma y URL de origen también son identidad buscable. Buscar
        # «carta-2019.pdf» o el nombre de la colección no encontraba el
        # documento aunque el dato estaba guardado.
        collection_match = exists(
            select(1).where(
                KnowledgeCollection.id == KnowledgeDocument.collection_id,
                KnowledgeCollection.name.ilike(pattern, escape="\\"),
            ).correlate(KnowledgeDocument)
        )
        return (
            KnowledgeDocument.title.ilike(pattern, escape="\\")
            | KnowledgeDocument.author.ilike(pattern, escape="\\")
            | KnowledgeDocument.ticker.ilike(pattern, escape="\\")
            # Tipo e idioma exactos: por subcadena, «_» casaba todo
            # ``fund_letter`` y rompía el literal de comodines.
            | (func.lower(KnowledgeDocument.document_type) == term.lower())
            | (func.lower(KnowledgeDocument.language) == term.lower())
            | KnowledgeDocument.source_url.ilike(pattern, escape="\\")
            | KnowledgeDocument.metadata_["filename"].as_string().ilike(
                pattern, escape="\\"
            )
            | collection_match
            | chunk_match
        )

    @staticmethod
    def _ilike_pattern(term: str) -> str:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"%{escaped}%"

    @staticmethod
    def _term_hits(term: str, text: str | None) -> int:
        """Apariciones del término como inicio de palabra, no como infijo.

        El ILIKE de candidatos casa subcadenas: buscar el ticker «ASTS»
        devolvía 63 documentos porque «asts» vive dentro de «forecasts»,
        «contrasts» o «lasts» en cualquier carta en inglés. Una
        coincidencia real empieza en un límite de palabra (vale el
        prefijo, «buff» encuentra «Buffett»; vale «$ASTS» y «(ASTS)»);
        el infijo dentro de otra palabra no es la entidad buscada.
        """
        if not text:
            return 0
        if term and not term[0].isalnum():
            # Termino que empieza por simbolo («%», «_»): no hay inicio de
            # palabra que exigir —en «50%_raro» el «%» va tras un digito— y
            # el contrato es literal («%» y «_» se buscan literalmente).
            return len(re.findall(re.escape(term), text, flags=re.IGNORECASE))
        pattern = r"(?<![0-9A-Za-zÀ-ÖØ-öø-ÿ])" + re.escape(term)
        return len(re.findall(pattern, text, flags=re.IGNORECASE))

    @staticmethod
    def _series_key(title: str | None) -> tuple[str, int]:
        """(base de la serie, nº de parte); sin parte, (título, 0)."""
        text = (title or "").strip()
        match = _SERIES_PART_RE.search(text)
        if not match:
            return (re.sub(r"\s+", " ", text.lower()), 0)
        part = int(match.group(1) or match.group(2))
        base = text[: match.start()].strip(" -–—:·,()[]") or text[match.end():].strip(
            " -–—:·,()[]"
        )
        return (re.sub(r"\s+", " ", base.lower()), part)

    @staticmethod
    def _rank_search_documents(
        db: Session,
        candidates: list[tuple[KnowledgeDocument, str | None]],
        terms: list[str],
        *,
        include_all_tenants: bool = False,
    ) -> list[KnowledgeDocument]:
        """Verifica y ordena candidatos ILIKE por entidad, no por palabra.

        Niveles: 0 ticker exacto (el documento ES de esa empresa), 1
        frase en el título, 2 frase en el autor, 3 todos los términos en
        el título, 4 todos en la identidad (autor/ticker/colección/
        fichero/tipo/idioma/URL), 5 identidad parcial + texto, 6 solo
        menciones en fragmentos (ordenadas por nº de menciones reales).
        Cada término debe casar como inicio de palabra en algún campo:
        el candidato que solo casa como infijo («forecasts» para
        «ASTS») sale de la lista y del total. Dentro del nivel, las
        partes de una serie van 1-2-3-4 y luego manda la recencia.
        Escala: cientos de documentos por tenant; los fragmentos solo
        se leen para candidatos cuyo término no casa ya en la identidad.
        """
        phrase = " ".join(terms)
        identity: dict[int, dict[str, Any]] = {}
        need_text: list[int] = []
        for document, collection_name in candidates:
            filename = (document.metadata_ or {}).get("filename")
            fields = {
                "title": document.title,
                "author": document.author,
                "ticker": document.ticker,
                "collection": collection_name,
                "filename": filename if isinstance(filename, str) else None,
                "document_type": document.document_type,
                "language": document.language,
                "source_url": document.source_url,
            }
            per_term = {
                term: {
                    name: KnowledgeLibraryService._term_hits(term, value)
                    for name, value in fields.items()
                }
                for term in terms
            }
            identity[document.id] = {"fields": fields, "per_term": per_term}
            if any(
                not any(hits.values()) for hits in per_term.values()
            ):
                need_text.append(document.id)
        text_hits: dict[int, dict[str, int]] = {doc_id: {} for doc_id in need_text}
        if need_text:
            statement = select(
                KnowledgeChunk.knowledge_document_id, KnowledgeChunk.content
            ).where(
                KnowledgeChunk.knowledge_document_id.in_(need_text),
                or_(*(
                    KnowledgeChunk.content.ilike(
                        KnowledgeLibraryService._ilike_pattern(term), escape="\\"
                    )
                    for term in terms
                )),
            )
            if include_all_tenants:
                statement = statement.execution_options(include_all_tenants=True)
            else:
                statement = statement.where(*tenant_filters(db, KnowledgeChunk))
            for doc_id, content in db.execute(statement).all():
                for term in terms:
                    hits = KnowledgeLibraryService._term_hits(term, content)
                    if hits:
                        per_doc = text_hits.setdefault(doc_id, {})
                        per_doc[term] = per_doc.get(term, 0) + hits
        ranked: list[tuple[tuple, KnowledgeDocument]] = []
        for document, _collection_name in candidates:
            info = identity[document.id]
            per_term: dict[str, dict[str, int]] = info["per_term"]
            chunk_hits = text_hits.get(document.id, {})
            if any(
                not any(per_term[term].values()) and not chunk_hits.get(term)
                for term in terms
            ):
                continue  # solo infijo: no es la entidad ni el término
            fields = info["fields"]
            if (document.ticker or "").upper() == phrase.upper() and document.ticker:
                tier = 0
            elif KnowledgeLibraryService._term_hits(phrase, fields["title"]):
                tier = 1
            elif KnowledgeLibraryService._term_hits(phrase, fields["author"]):
                tier = 2
            elif all(per_term[term]["title"] for term in terms):
                tier = 3
            elif all(any(per_term[term].values()) for term in terms):
                tier = 4
            elif any(any(per_term[term].values()) for term in terms):
                tier = 5
            else:
                tier = 6
            mentions = min(sum(chunk_hits.values()), 20) if tier >= 5 else 0
            created = document.created_at
            stamp = created.timestamp() if isinstance(created, datetime) else 0.0
            ranked.append((
                (tier, -mentions, -stamp, -document.id),
                document,
            ))
        ranked.sort(key=lambda entry: entry[0])
        ordered = [document for _key, document in ranked]
        # Las partes de una serie se emiten juntas y en orden ascendente
        # en la posición que ganó la primera de ellas: por recencia
        # salían 4-3-2-1 porque cada parte se ingiere después de la
        # anterior. El resto conserva su orden de relevancia/recencia.
        series: dict[tuple[str, str, str], list[KnowledgeDocument]] = {}
        for document in ordered:
            base, part = KnowledgeLibraryService._series_key(document.title)
            if part:
                key = (base, (document.author or "").lower(), document.ticker or "")
                series.setdefault(key, []).append(document)
        emitted: set[int] = set()
        result: list[KnowledgeDocument] = []
        for document in ordered:
            if document.id in emitted:
                continue
            base, part = KnowledgeLibraryService._series_key(document.title)
            key = (base, (document.author or "").lower(), document.ticker or "")
            members = series.get(key) if part else None
            if members and len(members) > 1:
                for member in sorted(
                    members,
                    key=lambda doc: KnowledgeLibraryService._series_key(doc.title)[1],
                ):
                    result.append(member)
                    emitted.add(member.id)
            else:
                result.append(document)
                emitted.add(document.id)
        return result

    @staticmethod
    def search_documents(
        db: Session, query: str, *, limit: int = 50, offset: int = 0,
        document_types: tuple[str, ...] | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Busca documentos del tenant por titulo, autor, ticker o texto de sus fragmentos (o catalogo publico verificado si el tenant no tiene documentos).

        Cada palabra de ``query`` debe aparecer como inicio de palabra
        (sin distinguir mayusculas) en alguno de esos campos: el ILIKE
        solo preselecciona candidatos y ``_rank_search_documents``
        verifica y ordena por entidad (ticker exacto primero, menciones
        de pasada al final, partes de una serie en orden). ``%`` y ``_``
        se buscan literalmente.
        """
        terms = [term for term in query.split() if term][:8]
        if not terms:
            return {"items": [], "total": 0, "query": ""}
        conditions = [
            KnowledgeLibraryService._search_term_condition(db, term) for term in terms
        ]
        where = [
            *tenant_filters(db, KnowledgeDocument),
            # La versión sustituida no aparece en la búsqueda: es la
            # copia vieja del documento vigente (sigue en la lista para
            # gestionarla, no como resultado buscable duplicado).
            KnowledgeDocument.metadata_["upload"]["is_latest"]
            .as_boolean()
            .is_not(False),
            *conditions,
            *KnowledgeLibraryService._document_filters(
                document_types=document_types, language=language,
            ),
        ]
        joined_query = " ".join(terms)
        # Candidatos ILIKE (superconjunto) + verificación/ranking por
        # entidad en _rank_search_documents: el total ya no cuenta el
        # ruido por subcadena y la paginación corta sobre el orden final.
        candidate_rows = db.execute(
            select(KnowledgeDocument, KnowledgeCollection.name)
            .outerjoin(
                KnowledgeCollection,
                KnowledgeCollection.id == KnowledgeDocument.collection_id,
            )
            .where(*where)
        ).all()
        ranked = KnowledgeLibraryService._rank_search_documents(
            db, [(row[0], row[1]) for row in candidate_rows], terms,
        )
        if ranked or session_tenant_id(db) is None:
            page = ranked[offset : offset + limit]
            freshness = KnowledgeLibraryService._documents_freshness(db, page)
            return {
                "items": [
                    KnowledgeLibraryService.document_dict(document, shared=False, freshness=freshness)
                    for document in page
                ],
                "total": len(ranked),
                "query": joined_query,
                "scope": "tenant",
            }
        # Solo si el tenant aún no tiene biblioteca propia, busca en los
        # documentos públicos compartidos (nunca si el tenant ya tiene corpus propio).
        own_any = db.scalar(
            select(func.count()).select_from(KnowledgeDocument).where(*tenant_filters(db, KnowledgeDocument))
        ) or 0
        if own_any > 0:
            return {"items": [], "total": 0, "query": joined_query, "scope": "tenant"}
        # Catalogo compartido: los fragmentos son de otros tenants, asi que
        # las condiciones se reconstruyen sin el filtro de tenant (la
        # consulta compartida ya va con include_all_tenants).
        shared_conditions = [
            KnowledgeLibraryService._search_term_condition(db, term, include_all_tenants=True)
            for term in terms
        ]
        shared_docs = KnowledgeLibraryService._shared_public_documents(
            db, document_types=document_types, language=language,
            extra_conditions=shared_conditions,
        )
        collection_names: dict[int, str] = {}
        collection_ids = {
            doc.collection_id for doc in shared_docs if doc.collection_id is not None
        }
        if collection_ids:
            collection_names = dict(db.execute(
                select(KnowledgeCollection.id, KnowledgeCollection.name)
                .where(KnowledgeCollection.id.in_(collection_ids))
                .execution_options(include_all_tenants=True)
            ).all())
        # Mismo criterio de entidad que el corpus propio.
        shared = KnowledgeLibraryService._rank_search_documents(
            db,
            [
                (doc, collection_names.get(doc.collection_id) if doc.collection_id else None)
                for doc in shared_docs
            ],
            terms,
            include_all_tenants=True,
        )
        page = shared[offset : offset + limit]
        freshness = KnowledgeLibraryService._documents_freshness(db, page, shared=True)
        return {
            "items": [
                KnowledgeLibraryService.document_dict(document, shared=True, freshness=freshness, viewer_tenant_id=session_tenant_id(db))
                for document in page
            ],
            "total": len(shared),
            "query": joined_query,
            "scope": "shared" if shared else "tenant",
        }

    @staticmethod
    def set_document_ticker(
        db: Session, document: KnowledgeDocument, ticker: str | None
    ) -> dict:
        """Asigna, cambia o quita (``None``/vacio) el ticker de un documento."""
        document.ticker = normalize_knowledge_ticker(ticker)
        db.commit()
        db.refresh(document)
        freshness = KnowledgeLibraryService._documents_freshness(db, [document])
        return KnowledgeLibraryService.document_dict(document, freshness=freshness)

    @staticmethod
    def delete_document(db: Session, document: KnowledgeDocument) -> dict[str, int]:
        """Borra un documento de conocimiento y lo derivado de el.

        Cascada: principios extraidos (FK obligatoria), fragmentos y, en
        mejor esfuerzo, sus puntos vectoriales (Qdrant es un indice
        desechable: ``rebuild_tenant`` lo recrea desde PostgreSQL, asi que
        un fallo alli no bloquea el borrado). Los casos de estudio
        conservan su contenido y solo pierden el enlace (FK nullable).
        Los filtros de tenant de la sesion (eventos de database.py) se
        aplican a cada sentencia. Devuelve contadores para logs y tests.
        """
        from app.services.knowledge_rag.withdrawal import detach_document, purge_vectors

        withdrawn = detach_document(db, document)
        principles = db.execute(
            delete(InvestmentPrinciple).where(
                InvestmentPrinciple.knowledge_document_id == document.id
            )
        ).rowcount
        db.execute(
            update(InvestmentCaseStudy)
            .where(InvestmentCaseStudy.knowledge_document_id == document.id)
            .values(knowledge_document_id=None)
        )
        chunks = db.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.knowledge_document_id == document.id
            )
        ).rowcount
        KnowledgeLibraryService._delete_vector_points(db, document)
        # El original en MinIO/Garage forma parte del documento: borrar solo
        # las filas dejaba el fichero accesible para siempre. Si el almacen
        # falla, no se confirma el borrado y el usuario puede reintentarlo.
        storage_uri = document.storage_uri
        DocumentStore().delete(storage_uri)
        db.delete(document)
        db.commit()
        purge_vectors(session_tenant_id(db), withdrawn)
        logger.info(
            "knowledge document %s deleted (%s chunks, %s principles, original=%s)",
            document.id, chunks, principles, bool(storage_uri),
        )
        return {"chunks_deleted": int(chunks), "principles_deleted": int(principles)}

    @staticmethod
    def delete_collection(db: Session, collection: KnowledgeCollection) -> dict[str, int]:
        """Borra una coleccion VACIA de conocimiento.

        La ruta rechaza con 409 las colecciones que aun tienen documentos,
        asi que aqui solo cae la fila; los filtros de tenant de la sesion
        se aplican a la sentencia. Devuelve contadores para logs y tests.
        """
        db.delete(collection)
        db.commit()
        return {"collections": 1}

    @staticmethod
    def _delete_vector_points(db: Session, document: KnowledgeDocument) -> None:
        """Mejor esfuerzo: quita los puntos Qdrant del documento.

        Se intenta siempre, aunque la ingesta vectorial este apagada en este
        proceso: el flag solo controla si se *escriben* vectores, no si se
        limpian los que otro worker pudo escribir. Si Qdrant no responde se
        registra el fallo y no se bloquea el borrado de la fila, sus
        fragmentos y el original; el indice es reconstruible.
        """
        try:
            tenant_id = db.info.get("tenant_id")
            if tenant_id is None:
                return
            from app.services.rag import RAGIndex

            RAGIndex().delete_knowledge_document_points(tenant_id, document.id)
        except Exception:  # noqa: BLE001 - mejor esfuerzo, ver docstring
            logger.warning(
                "knowledge vector delete failed for document %s",
                document.id, exc_info=True,
            )

    @staticmethod
    def _notify_subscribers(db: Session, *, version_group_id: int, new_document_id: int, new_version: int) -> None:
        """Marca «actualizacion disponible» en las copias adoptadas/suscritas
        de otros tenants. Best-effort: si el JSON no se puede filtrar en el
        dialecto, la comprobacion pull de subscription_status sigue valiendo."""
        try:
            rows = db.scalars(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.metadata_["subscription_group_id"].as_integer()
                    == version_group_id
                )
                .execution_options(include_all_tenants=True)
            ).all()
            for row in rows:
                meta = dict(row.metadata_ or {})
                subscription = dict(meta.get("subscription") or {})
                if subscription.get("subscribed") is not True:
                    continue
                subscription["update_available"] = {
                    "document_id": new_document_id, "version": new_version,
                }
                meta["subscription"] = subscription
                row.metadata_ = meta
            db.commit()
        except Exception:
            db.rollback()
            logger.warning("subscriber notify failed for group %s", version_group_id)

    @staticmethod
    def set_visibility(
        db: Session, document: KnowledgeDocument, *, visibility: str,
        price_cents: int | None = None,
    ) -> dict:
        """Repo publico/privado de una tesis propia + precio PREPARADO.

        Compartir exige tesis propia; el precio solo se guarda declarado
        (flag GERARAI_PAID_THESES_ENABLED, sin Stripe ni cargo: estado
        «preparado_sin_cobro»). Volver a privada retira el opt-in publico.
        """
        if visibility not in ("tenant_private", "community"):
            raise ValueError("Unsupported knowledge visibility")
        if visibility == "community" and document.document_type != "own_thesis":
            raise ValueError("Solo una tesis propia puede compartirse con la comunidad")
        if price_cents is not None and not (0 < price_cents <= 100_000):
            raise ValueError("El precio declarado no es valido")
        from app.services.knowledge_rag.withdrawal import detach_document, purge_vectors

        withdrawn = detach_document(db, document) if visibility == "tenant_private" else []
        meta = dict(document.metadata_ or {})
        meta["visibility"] = visibility
        if visibility == "community":
            meta["public"] = True
            meta["public_license"] = "Tesis propia compartida por su autor en la comunidad GerarAI"
        else:
            meta.pop("public", None)
            meta.pop("public_license", None)
        if visibility != "community":
            price_cents = None
        meta["monetization"] = {
            "price_cents": price_cents,
            "currency": "EUR",
            "paid_flag_enabled": paid_theses_enabled(),
            "status": "preparado_sin_cobro" if price_cents else "gratis",
        }
        document.metadata_ = meta
        _sync_community_publication(
            db, document, visibility=visibility, price_cents=price_cents)
        db.commit()
        purge_vectors(session_tenant_id(db), withdrawn)
        db.refresh(document)
        freshness = KnowledgeLibraryService._documents_freshness(db, [document])
        return KnowledgeLibraryService.document_dict(document, freshness=freshness)

    @staticmethod
    def list_versions(db: Session, document: KnowledgeDocument) -> list[dict]:
        group = upload_meta(document).get("version_group_id")
        if not isinstance(group, int):
            return [KnowledgeLibraryService.document_dict(document)]
        rows = db.scalars(
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.metadata_["version_group_id"].as_integer() == group,
                *tenant_filters(db, KnowledgeDocument),
            )
        ).all()
        rows = sorted(rows, key=lambda row: upload_meta(row).get("version") or 0)
        freshness = KnowledgeLibraryService._documents_freshness(db, rows)
        return [
            KnowledgeLibraryService.document_dict(row, freshness=freshness) for row in rows
        ]

    @staticmethod
    def community_theses(db: Session, *, limit: int = 50, ticker: str | None = None) -> list[dict]:
        return KnowledgeLibraryService.community_theses_page(
            db, limit=limit, ticker=ticker)["items"]

    @staticmethod
    def community_theses_page(db: Session, *, limit: int = 50,
                              ticker: str | None = None) -> dict:
        """Tesis propias publicas de la comunidad (ultima version, con autor).

        Con ``total``: la lista corta a ``limit`` y quien la pinta debe
        declarar el truncado en vez de presentar 50 como todas.
        """
        rows = KnowledgeLibraryService._shared_public_documents(
            db, document_type="own_thesis", ticker=ticker,
        )
        rows = [
            row for row in rows
            if document_visibility(row) == "community"
            and upload_meta(row).get("is_latest") is not False
            and row.status == "ready"
        ]
        # Las que ya tienen publicación de Comunidad salen una sola vez,
        # en el feed principal (con comentarios, correcciones y sync);
        # aquí quedan solo las compartidas desde Biblioteca sin publicar
        # todavía en Comunidad. Antes salían en las dos listas y adoptar
        # por cada vía creaba dos copias que divergían.
        from app.models.community_thesis import CommunityThesisPublication

        published_ids = set(db.scalars(
            select(CommunityThesisPublication.document_id).where(
                CommunityThesisPublication.document_id.in_(
                    [row.id for row in rows] or [0])
            ).execution_options(include_all_tenants=True)).all())
        rows = [row for row in rows if row.id not in published_ids]
        freshness = KnowledgeLibraryService._documents_freshness(db, rows[:limit], shared=True)
        tenant_id = session_tenant_id(db)
        items = []
        for row in rows[:limit]:
            item = KnowledgeLibraryService.document_dict(
                row, shared=True, freshness=freshness, viewer_tenant_id=tenant_id)
            item["mine"] = row.tenant_id == tenant_id
            items.append(item)
        return {"items": items, "total": len(rows)}

    @staticmethod
    def _community_source(db: Session, document_id: int) -> KnowledgeDocument | None:
        if session_tenant_id(db) is None:
            return None
        source = db.scalar(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id)
            .execution_options(include_all_tenants=True)
        )
        if source is None or not is_publicly_shareable_knowledge_doc(source):
            return None
        if document_visibility(source) != "community":
            return None
        return source

    def adopt_document(
        self, db: Session, source_id: int, *, fork: bool = False, subscribe: bool = True,
    ) -> dict[str, Any]:
        """Adoptar (o fork) una tesis de la comunidad al Cerebro personal.

        Copia fragmentos al tenant propio (aislamiento RAG intacto, cita al
        autor y version originales). Adoptar = tesis de tercero suscrita a
        actualizaciones; fork = tesis propia editable con linaje declarado.
        El original (fichero) sigue siendo del autor: no se copia storage.
        Idempotente por grupo de versiones salvo fork.
        """
        tenant_id = session_tenant_id(db)
        if tenant_id is None:
            raise ValueError("Tenant context is required to adopt a thesis")
        source = self._community_source(db, source_id)
        if source is None:
            raise ValueError("Community thesis not found")
        if getattr(source, "tenant_id", None) == tenant_id:
            raise ValueError("Esta tesis ya es tuya")
        source_upload = upload_meta(source)
        group = source_upload.get("version_group_id")
        group = group if isinstance(group, int) else source.id
        source_version = source_upload.get("version")
        source_version = source_version if isinstance(source_version, int) else 1
        if fork:
            existing_forks = db.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.metadata_["subscription_group_id"].as_integer() == group,
                    *tenant_filters(db, KnowledgeDocument),
                )
            ).all()
            for existing in existing_forks:
                if (existing.metadata_ or {}).get("forked_from"):
                    return {
                        "status": "already_forked",
                        "knowledge_document_id": existing.id,
                        "version": (existing.metadata_ or {}).get("forked_from", {}).get("version"),
                    }
        if not fork:
            existing_rows = db.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.metadata_["subscription_group_id"].as_integer() == group,
                    *tenant_filters(db, KnowledgeDocument),
                )
            ).all()
            for existing in existing_rows:
                if (existing.metadata_ or {}).get("adopted_from"):
                    return {
                        "status": "already_adopted",
                        "knowledge_document_id": existing.id,
                        "version": (existing.metadata_ or {}).get("adopted_from", {}).get("version"),
                    }
        chunks = db.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_document_id == source.id)
            .order_by(KnowledgeChunk.chunk_index)
            .execution_options(include_all_tenants=True)
        ).all()
        if not chunks:
            raise ValueError("Community thesis has no text to adopt")
        lineage = {
            "document_id": source.id,
            "version_group_id": group,
            "version": source_version,
            "author": source.author,
            "title": source.title,
        }
        document = KnowledgeDocument(
            collection_id=None,
            title=source.title,
            author=source.author,
            document_type="own_thesis" if fork else "third_party_thesis",
            source_url=source.source_url,
            storage_uri=None,
            publication_date=source.publication_date,
            language=source.language,
            status="ready",
            checksum=None,
            ticker=source.ticker,
            metadata_={
                "visibility": "tenant_private",
                "filename": (source.metadata_ or {}).get("filename"),
                "parser": (source.metadata_ or {}).get("parser"),
                "upload": {
                    "version": 1, "version_group_id": None,
                    "supersedes_document_id": None,
                    "superseded_by_document_id": None, "is_latest": True,
                    "original_filename": None, "format": None,
                },
                ("forked_from" if fork else "adopted_from"): lineage,
                "subscription": {
                    "subscribed": bool(subscribe and not fork),
                    "source_version_group_id": group,
                    "adopted_version": source_version,
                    "update_available": None,
                },
            },
        )
        db.add(document)
        db.flush()
        meta = dict(document.metadata_)
        meta["upload"] = {**meta["upload"], "version_group_id": document.id}
        meta["version_group_id"] = document.id
        meta["subscription_group_id"] = group
        document.metadata_ = meta
        for chunk in chunks:
            db.add(KnowledgeChunk(
                knowledge_document_id=document.id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                page_number=chunk.page_number,
                section_title=chunk.section_title,
                token_count=chunk.token_count,
                source_locator={
                    "knowledge_document_id": document.id,
                    "chunk_index": chunk.chunk_index,
                    "page": chunk.page_number,
                    "adopted_from_document_id": source.id,
                    "adopted_version": source_version,
                },
                metadata_=dict(chunk.metadata_ or {}),
            ))
        corrections = _review_corrections_chunk(source)
        if corrections:
            db.add(KnowledgeChunk(
                knowledge_document_id=document.id, chunk_index=len(chunks),
                content=corrections, section_title="Correcciones del Cerebro",
                token_count=len(corrections.split()),
                source_locator={
                    "knowledge_document_id": document.id,
                    "adopted_from_document_id": source.id,
                    "corrections": True,
                },
                metadata_={"adopted": True, "corrections": True},
            ))
        db.commit()
        db.refresh(document)
        from app.services.knowledge_rag.library_index import queue_library_document

        queue_library_document(db, document.id)
        vector_index = {"status": "disabled", "chunks_indexed": 0}
        if os.getenv("CAVAAI_ENABLE_VECTOR_INGEST") == "1":
            from app.services.rag import RAGIndex

            try:
                vector_index = {"status": "attempted", **RAGIndex().ingest_knowledge_document(db, document)}
            except Exception as exc:
                logger.warning("adopted thesis vector index failed for %s: %s", document.id, exc)
                vector_index = {"status": "failed", "chunks_indexed": 0}
        return {
            "status": "forked" if fork else "adopted",
            "knowledge_document_id": document.id,
            "chunks": len(chunks),
            "version": source_version,
            "subscribed": bool(subscribe and not fork),
            "vector_index": vector_index,
        }

    @staticmethod
    def subscription_status(db: Session, document: KnowledgeDocument) -> dict:
        meta = document.metadata_ or {}
        subscription = meta.get("subscription") if isinstance(meta.get("subscription"), dict) else None
        if not subscription:
            return {"subscribed": False, "update_available": None}
        group = subscription.get("source_version_group_id")
        adopted_version = subscription.get("adopted_version")
        latest = None
        if isinstance(group, int):
            rows = db.scalars(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.metadata_["version_group_id"].as_integer() == group,
                )
                .execution_options(include_all_tenants=True)
            ).all()
            public_rows = [
                row for row in rows
                if document_visibility(row) == "community"
                and is_publicly_shareable_knowledge_doc(row)
            ]
            if public_rows:
                latest = max(public_rows, key=lambda row: upload_meta(row).get("version") or 1)
        latest_version = upload_meta(latest).get("version") if latest else None
        update = None
        if latest is not None and isinstance(latest_version, int) and isinstance(adopted_version, int) and latest_version > adopted_version:
            update = {"document_id": latest.id, "version": latest_version}
        return {
            "subscribed": subscription.get("subscribed") is True,
            "adopted_version": adopted_version,
            "latest_version": latest_version,
            "update_available": update,
            "source_unavailable": latest is None,
        }

    def sync_subscription(self, db: Session, document: KnowledgeDocument) -> dict[str, Any]:
        """Trae la ultima version suscrita a la copia adoptada (reemplaza
        fragmentos y reindexa; la copia sigue privada en tu Cerebro)."""
        status = self.subscription_status(db, document)
        update = status.get("update_available")
        if not update:
            return {"status": "up_to_date", **status}
        source = self._community_source(db, int(update["document_id"]))
        if source is None:
            return {"status": "source_unavailable", **status}
        chunks = db.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_document_id == source.id)
            .order_by(KnowledgeChunk.chunk_index)
            .execution_options(include_all_tenants=True)
        ).all()
        from app.services.knowledge_rag.library_index import queue_library_document
        from app.services.knowledge_rag.withdrawal import detach_document, purge_vectors

        withdrawn = detach_document(db, document)
        db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.knowledge_document_id == document.id))
        for chunk in chunks:
            db.add(KnowledgeChunk(
                knowledge_document_id=document.id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                page_number=chunk.page_number,
                section_title=chunk.section_title,
                token_count=chunk.token_count,
                source_locator={
                    "knowledge_document_id": document.id,
                    "chunk_index": chunk.chunk_index,
                    "page": chunk.page_number,
                    "adopted_from_document_id": source.id,
                    "adopted_version": update["version"],
                },
                metadata_=dict(chunk.metadata_ or {}),
            ))
        corrections = _review_corrections_chunk(source)
        if corrections:
            db.add(KnowledgeChunk(
                knowledge_document_id=document.id, chunk_index=len(chunks),
                content=corrections, section_title="Correcciones del Cerebro",
                token_count=len(corrections.split()),
                source_locator={
                    "knowledge_document_id": document.id,
                    "adopted_from_document_id": source.id,
                    "corrections": True,
                },
                metadata_={"adopted": True, "corrections": True},
            ))
        meta = dict(document.metadata_ or {})
        adopted = dict(meta.get("adopted_from") or {})
        adopted.update({"document_id": source.id, "version": update["version"]})
        meta["adopted_from"] = adopted
        subscription = dict(meta.get("subscription") or {})
        subscription.update({"adopted_version": update["version"], "update_available": None})
        meta["subscription"] = subscription
        document.metadata_ = meta
        document.title = source.title
        document.ticker = source.ticker
        db.commit()
        purge_vectors(session_tenant_id(db), withdrawn)
        queue_library_document(db, document.id)
        if os.getenv("CAVAAI_ENABLE_VECTOR_INGEST") == "1":
            from app.services.rag import RAGIndex

            tenant_id = session_tenant_id(db)
            try:
                if tenant_id is not None:
                    RAGIndex().delete_knowledge_document_points(tenant_id, document.id)
                RAGIndex().ingest_knowledge_document(db, document)
            except Exception as exc:
                logger.warning("subscription sync reindex failed for %s: %s", document.id, exc)
        return {"status": "synced", "version": update["version"], "chunks": len(chunks)}

    @staticmethod
    def get_document(db: Session, document_id: int) -> dict | None:
        """Un documento por id (propio o público compartido), con frescura."""
        document = db.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id == document_id,
                *tenant_filters(db, KnowledgeDocument),
            )
        )
        if document is not None:
            freshness = KnowledgeLibraryService._documents_freshness(db, [document])
            return KnowledgeLibraryService.document_dict(document, shared=False, freshness=freshness)
        if session_tenant_id(db) is None:
            return None
        shared_doc = db.scalar(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id)
            .execution_options(include_all_tenants=True)
        )
        if shared_doc is None or not is_publicly_shareable_knowledge_doc(shared_doc):
            return None
        freshness = KnowledgeLibraryService._documents_freshness(db, [shared_doc], shared=True)
        return KnowledgeLibraryService.document_dict(shared_doc, shared=True, freshness=freshness)

    @staticmethod
    def get_shared_document_chunks(
        db: Session, document_id: int, *, limit: int = 200, offset: int = 0
    ) -> list[dict] | None:
        """Fragmentos de un documento público compartido y verificado (solo lectura)."""
        if session_tenant_id(db) is None:
            return None
        shared_doc = db.scalar(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id)
            .execution_options(include_all_tenants=True)
        )
        if not isinstance(shared_doc, KnowledgeDocument) or not is_publicly_shareable_knowledge_doc(shared_doc):
            return None
        owner = shared_doc.tenant_id == session_tenant_id(db)
        chunks = db.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_document_id == document_id)
            .order_by(KnowledgeChunk.chunk_index)
            .offset(offset)
            .limit(limit)
            .execution_options(include_all_tenants=True)
        ).all()
        return [
            {
                "id": chunk.id,
                "knowledge_document_id": chunk.knowledge_document_id,
                "chunk_index": chunk.chunk_index,
                "content": chunk.content,
                "page_number": chunk.page_number,
                "section_title": chunk.section_title,
                "token_count": chunk.token_count,
                "source_locator": chunk.source_locator if owner else {},
                "metadata": chunk.metadata_ if owner else {},
            }
            for chunk in chunks
        ]

    @staticmethod
    def _strings(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    @staticmethod
    def _integer(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _principle_schema() -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "principles": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "principle": {"type": "string"},
                            "category": {"type": "string"},
                            "application_conditions": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "exceptions": {"type": "array", "items": {"type": "string"}},
                            "company_tickers": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "exact_fragment": {"type": "string"},
                            "chunk_id": {"type": "integer"},
                            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        },
                        "required": [
                            "principle",
                            "category",
                            "application_conditions",
                            "exceptions",
                            "company_tickers",
                            "exact_fragment",
                            "chunk_id",
                            "confidence",
                        ],
                    },
                }
            },
            "required": ["principles"],
        }

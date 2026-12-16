"""Tenant-scoped retrieved excerpts with PostgreSQL-backed citation identity."""

import hashlib
import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, Document, DocumentChunk, KnowledgeChunk, KnowledgeDocument
from app.services.library_context import _context_row, _is_superseded, retrieve_library_context
from app.services.rag import RAGIndex

logger = logging.getLogger(__name__)

# Documentos de Biblioteca etiquetados con el ticker (notas propias, tesis
# propia y tesis adoptada/forkeada de la comunidad): son la evidencia que el
# usuario curo sobre ESTA empresa. Antes solo los leia el chat
# (``company_library_context``); la tesis recibia una busqueda generica de
# doctrina (3 fragmentos, sin filtro de empresa) en la que la tesis adoptada
# podia perder contra cartas de inversores y, si entraba, se etiquetaba como
# doctrina generica. Y ninguna huella de generacion incluia la Biblioteca:
# adoptar, sincronizar una version nueva o recibir una correccion no
# regeneraba la tesis nunca (la cache incremental y el atajo por huella
# devolvian la version anterior hasta que cambiara un filing/hecho/noticia).
_COMPANY_LIBRARY_SCAN = 400
_COMPANY_LIBRARY_LIMIT = 4
_THESIS_TERMS = (
    "riesgo", "risk", "valoracion", "valuation", "foso", "moat",
    "invalidacion", "invalidation", "cuello de botella", "bottleneck",
    "hito", "milestone", "guidance", "deuda", "debt", "flujo de caja",
    "cash flow", "margen", "margin", "crecimiento", "growth",
    "competencia", "competition", "cliente", "customer", "produccion",
    "production", "lanzamiento", "launch", "permiso", "permit",
    "financiacion", "financing", "dilucion", "dilution",
)


def _company_library_rows(db: Session, company: Company) -> list[tuple]:
    """(chunk, documento) de Biblioteca etiquetados con el ticker, tenant propio.

    Misma frontera que ``company_library_context`` del chat: tenant estricto,
    documento listo, igualdad de ticker sin comodines y solo la ultima
    version de cada documento subido.
    """
    tenant_id = db.info.get("tenant_id")
    ticker = (getattr(company, "ticker", None) or "").strip()
    if type(tenant_id) is not int or tenant_id <= 0 or not ticker:
        return []
    rows = list(
        db.execute(
            select(KnowledgeChunk, KnowledgeDocument)
            .join(
                KnowledgeDocument,
                KnowledgeDocument.id == KnowledgeChunk.knowledge_document_id,
            )
            .where(
                KnowledgeChunk.tenant_id == tenant_id,
                KnowledgeDocument.tenant_id == tenant_id,
                KnowledgeDocument.status == "ready",
                KnowledgeDocument.ticker.is_not(None),
                func.upper(KnowledgeDocument.ticker) == ticker.upper(),
            )
            .order_by(KnowledgeDocument.id.desc(), KnowledgeChunk.chunk_index)
            .limit(_COMPANY_LIBRARY_SCAN)
        ).all()
    )
    return [
        (chunk, document)
        for chunk, document in rows
        if (chunk.content or "").strip() and not _is_superseded(document)
    ]


def _is_corrections_chunk(chunk) -> bool:
    meta = getattr(chunk, "metadata_", None)
    if isinstance(meta, dict) and meta.get("corrections"):
        return True
    locator = getattr(chunk, "source_locator", None)
    return isinstance(locator, dict) and bool(locator.get("corrections"))


def company_library_thesis_context(
    db: Session, company: Company, *, limit: int = _COMPANY_LIBRARY_LIMIT
) -> list[dict]:
    """Fragmentos citables de los documentos del usuario sobre esta empresa.

    Orden determinista sin LLM ni vectores: primero las correcciones del
    Cerebro sobre la tesis adoptada (lo que contradice la opinion ajena no
    puede quedar fuera por puntuacion), despues el fragmento mas pertinente
    de cada documento (terminos de tesis) y por ultimo el arranque de cada
    documento. Tope de 2 fragmentos por documento y ``limit`` en total, para
    que una tesis adoptada larga no desplace filings ni doctrina.
    """
    try:
        rows = _company_library_rows(db, company)
    except Exception as exc:  # noqa: BLE001 - sin Biblioteca no se tumba la tesis
        logger.warning(
            "Biblioteca de empresa no disponible para la tesis (%s)",
            type(exc).__name__,
        )
        return []
    if not rows or limit <= 0:
        return []

    def score(chunk) -> int:
        text = (chunk.content or "").lower()
        return sum(1 for term in _THESIS_TERMS if term in text)

    corrections = [row for row in rows if _is_corrections_chunk(row[0])]
    best_per_doc: dict[int, tuple] = {}
    first_per_doc: dict[int, tuple] = {}
    for chunk, document in rows:
        first_per_doc.setdefault(document.id, (chunk, document))
        current = best_per_doc.get(document.id)
        if current is None or score(chunk) > score(current[0]):
            best_per_doc[document.id] = (chunk, document)
    ranked = [
        *corrections,
        *sorted(best_per_doc.values(), key=lambda row: -score(row[0])),
        *first_per_doc.values(),
    ]
    picked: list[tuple] = []
    seen_chunks: set[int] = set()
    per_doc: dict[int, int] = {}
    for chunk, document in ranked:
        if chunk.id in seen_chunks or per_doc.get(document.id, 0) >= 2:
            continue
        seen_chunks.add(chunk.id)
        per_doc[document.id] = per_doc.get(document.id, 0) + 1
        picked.append((chunk, document))
        if len(picked) >= limit:
            break
    out = []
    for chunk, document in picked:
        row = _context_row(chunk, document)
        row["ticker"] = (company.ticker or "").strip()
        if row.get("adopted_from"):
            row["evidence_role"] = "adopted_community_thesis_opinion_not_company_fact"
        elif row.get("forked_from"):
            row["evidence_role"] = "forked_community_thesis_opinion_not_company_fact"
        else:
            row["evidence_role"] = "user_document_about_company_not_official"
        out.append(row)
    return out


def library_evidence_identity(db: Session, company: Company) -> str:
    """Identidad por contenido de la Biblioteca etiquetada con el ticker.

    Entra en las dos huellas de generacion (material e inputs) para que
    adoptar una tesis de la comunidad, sincronizar su version nueva, recibir
    una correccion o subir una nota propia sobre la empresa regeneren la
    tesis en vez de reutilizar la anterior. Identidad = contenido, nunca la
    fila: la copia adoptada no tiene checksum y la sincronizacion reemplaza
    fragmentos en el mismo documento, asi que se hashea el texto de cada
    fragmento con su indice, titulo/autor/tipo y linaje adoptado/forkeado.
    Sin tenant devuelve "" (sin Biblioteca propia que identificar) y ante un
    fallo de lectura un centinela estable por tipo de error: si la lectura
    se recupera, la identidad cambia y la tesis se regenera.
    """
    tenant_id = db.info.get("tenant_id")
    ticker = (getattr(company, "ticker", None) or "").strip()
    if type(tenant_id) is not int or tenant_id <= 0 or not ticker:
        return ""
    try:
        rows = list(
            db.execute(
                select(KnowledgeChunk, KnowledgeDocument)
                .join(
                    KnowledgeDocument,
                    KnowledgeDocument.id == KnowledgeChunk.knowledge_document_id,
                )
                .where(
                    KnowledgeChunk.tenant_id == tenant_id,
                    KnowledgeDocument.tenant_id == tenant_id,
                    KnowledgeDocument.status == "ready",
                    KnowledgeDocument.ticker.is_not(None),
                    func.upper(KnowledgeDocument.ticker) == ticker.upper(),
                )
                .order_by(KnowledgeDocument.id, KnowledgeChunk.chunk_index)
            ).all()
        )
    except Exception as exc:  # noqa: BLE001 - la huella no rompe la generacion
        logger.warning(
            "identidad de Biblioteca no disponible (%s)", type(exc).__name__
        )
        return f"unavailable:{type(exc).__name__}"
    digest = hashlib.sha256()
    seen_docs: set[int] = set()
    for chunk, document in rows:
        if _is_superseded(document) or not (chunk.content or "").strip():
            continue
        if document.id not in seen_docs:
            seen_docs.add(document.id)
            meta = document.metadata_ if isinstance(document.metadata_, dict) else {}
            lineage = meta.get("adopted_from") or meta.get("forked_from") or {}
            digest.update(
                "\x1f".join(
                    str(part or "")
                    for part in (
                        "doc",
                        document.title,
                        document.author,
                        document.document_type,
                        lineage.get("author") if isinstance(lineage, dict) else None,
                        lineage.get("version") if isinstance(lineage, dict) else None,
                    )
                ).encode("utf-8")
            )
            digest.update(b"\x1e")
        digest.update(str(chunk.chunk_index).encode("utf-8"))
        digest.update(b"\x1f")
        digest.update(hashlib.sha256(chunk.content.encode("utf-8")).digest())
        digest.update(b"\x1e")
    return digest.hexdigest()


def retrieve_thesis_context(db: Session, company: Company, diagnostics: dict | None = None) -> list[dict]:
    """Filas citables y, por separado, incidencias de la recuperación documental."""
    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        return []
    ticker = (company.ticker or "").strip()
    if not ticker:
        return []
    if diagnostics is None:
        diagnostics = {}
    start = len(diagnostics.get("degraded", []))
    try:
        hits = RAGIndex().search(
            f"{ticker} business risks financial results regulatory filings",
            ticker=ticker, limit=5, tenant_id=tenant_id,
            raise_on_error=True,  # que la caida se distinga de "sin evidencia"
        )
    except Exception as exc:
        # Una caida de Qdrant NO es "sin evidencia": se registra el tipo de
        # la causa (codigo estable, sin texto del downstream) para
        # distinguirla de una busqueda sin resultados.
        logger.warning(
            "RAG legacy de tesis no disponible (%s); contexto solo de biblioteca",
            type(exc).__name__,
        )
        # No se descarta la biblioteca por un fallo al buscar documentos de empresa.
        hits = []
        diagnostics.setdefault("degraded", []).append("company_documents")
    # Hidratacion en lote: una consulta para todos los chunks citados, no
    # una por hit. Los filtros de tenant/empresa son los mismos.
    chunk_ids = []
    for hit in hits:
        if hit.get("entity_type") != "document_chunk":
            continue
        chunk_id = hit.get("entity_id")
        if isinstance(chunk_id, int) and chunk_id not in chunk_ids:
            chunk_ids.append(chunk_id)
    rows = {}
    if chunk_ids:
        rows = {
            chunk.id: (chunk, document)
            for chunk, document in db.execute(
                select(DocumentChunk, Document)
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(
                    DocumentChunk.id.in_(chunk_ids),
                    DocumentChunk.tenant_id == tenant_id,
                    Document.tenant_id == tenant_id,
                    Document.company_id == company.id,
                )
            )
        }
    contexts = []
    seen = set()
    for hit in hits:
        if hit.get("entity_type") != "document_chunk":
            continue
        chunk_id = hit.get("entity_id")
        if not isinstance(chunk_id, int) or chunk_id in seen:
            continue
        row = rows.get(chunk_id)
        if not row:
            continue
        chunk, document = row
        if not chunk.text.strip():
            continue
        seen.add(chunk_id)
        contexts.append({
            "text": chunk.text[:1600], "title": document.title,
            "source_type": document.source_type, "url": document.source_url,
            "document_id": document.id, "chunk_id": chunk.id,
            "chunk_index": chunk.chunk_index,
        })
    query = f"{ticker} investment principles capital allocation business risks"
    library = retrieve_library_context(db, query, diagnostics=diagnostics)
    # La búsqueda de biblioteca puede fallar aunque la de empresa haya respondido.
    # Solo una caída de esta consulta activa SQL, no cero hits ni una abstención v2.
    failures = diagnostics.get("degraded", [])[start:]
    if not library and {"company_documents", "legacy_vector", "unified_retrieval"}.intersection(failures):
        library = retrieve_library_context(db, query, vector=False)
    # Los documentos del usuario sobre esta empresa (nota propia, tesis
    # adoptada/forkeada y sus correcciones) van primero y deterministas:
    # la busqueda generica de doctrina no garantiza que entren ni los
    # etiqueta como lo que son. Sin duplicar el fragmento si la doctrina
    # ya lo trajo.
    company_library = company_library_thesis_context(db, company)
    company_chunk_ids = {row["chunk_id"] for row in company_library}
    library = [
        row for row in library
        if not (
            row.get("type") == "knowledge_chunk"
            and row.get("chunk_id") in company_chunk_ids
        )
    ]
    return company_library + contexts + library

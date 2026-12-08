"""Frontera unica de recuperacion (RAG unificado).

Resuelve la contradiccion documentada en ``docs/knowledge-rag.md``: dos
indices respondian por caminos distintos y ninguno llegaba a todo el chat.

* ``knowledge_rag_v2`` (e5-large 1024 + BM25 + reranker opcional, coleccion
  propia): lo sirve ``search_knowledge`` con citas verificadas por hash y
  abstencion sin citas. Es el camino que el frontend NO usaba: la biblioteca
  (``/api/knowledge/chat``) y el chat general recuperaban doctrina desde el
  indice legacy.
* ``portfolio_research_documents`` (MiniLM 384 + BM25, RRF k=60): lo sirve
  ``RAGIndex`` y es donde viven los 8.733 chunks de la biblioteca de doctrina
  (``KnowledgeChunk`` en Postgres). Sus citas NO se verifican por hash: el
  texto de evidencia se rehidrata desde Postgres y el punto Qdrant solo
  ordena candidatos.

Esta frontera consulta los dos indices (mas el respaldo lexico SQL) en un
solo orden — conocimiento verificado primero, legacy despues, lexico al
final —, deduplica por texto normalizado y devuelve pasajes con su
procedencia y su nivel de verificacion. Nunca devuelve ``[]`` en silencio:
si una pata falla o se salta, queda en ``notes`` y el llamante decide si
abstenerse (``abstain=True`` solo cuando no hay ningun pasaje).

Kill-switch (no puerta): ``KNOWLEDGE_RAG_ENABLED`` solo gobierna la pata de
conocimiento v2, y va APAGADO por defecto: el piloto de 2026-12-07
(``evals/rag/knowledge_pilot/``) no pasa ``citation_precision`` ni
``abstencion``, asi que la pata v2 se enciende solo tras un piloto aprobado.
Apagarla no cambia el comportamiento del camino legacy: los kill-switches
operativos del legacy siguen siendo ``CAVAAI_ENABLE_VECTOR_CHAT`` (chat) y
``CAVAAI_ENABLE_VECTOR_SEARCH`` (busqueda), que se leen como antes. La
ingesta vectorial legacy (``CAVAAI_ENABLE_VECTOR_INGEST``) sigue siendo
opt-in y no es de este modulo.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

logger = logging.getLogger(__name__)

Origin = Literal["knowledge_rag_v2", "legacy_vector", "lexical"]

# Verificacion honesta de cada pasaje: solo el conocimiento v2 verifica la
# cita por hash contra el padre; el legacy ordena por vector y el texto se
# rehidrata desde Postgres en el llamante; el lexico sale directo de SQL.
Verification = Literal["citation_hash", "qdrant_payload", "sql_lexical"]


@dataclass(frozen=True)
class RetrievedPassage:
    """Un pasaje recuperado, con su procedencia y su verificacion.

    ``text`` es el texto que el llamante puede citar: la cita literal
    verificada (v2), el texto del payload Qdrant (legacy, sin verificar: el
    llamante debe rehidratar desde Postgres antes de usarlo como evidencia)
    o el fragmento SQL (lexico). ``label`` es el id estable de cita
    (``kr:<point_id>`` o ``kc:<chunk_id>``); ``entity_id``/``point_id`` solo
    existen en la pata legacy, para la rehidratacion SQL.
    """

    origin: Origin
    text: str
    title: str | None = None
    author: str | None = None
    source_uri: str | None = None
    label: str = ""
    verified: bool = False
    verification: Verification = "qdrant_payload"
    scores: dict[str, float | None] = field(default_factory=dict)
    language: str | None = None
    doc_type: str | None = None
    page_number: int | None = None
    chunk_index: int | None = None
    knowledge_document_id: int | None = None
    source_id: int | str | None = None
    entity_id: int | None = None
    point_id: str | None = None
    # Contexto del padre (v2): el texto amplio que rodea la cita, para el prompt.
    context: str | None = None


@dataclass
class UnifiedResult:
    passages: list[RetrievedPassage] = field(default_factory=list)
    abstain: bool = True
    origins: list[Origin] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    dropped_unverified: int = 0

    def __post_init__(self) -> None:
        self.abstain = not self.passages
        seen: list[Origin] = []
        for passage in self.passages:
            if passage.origin not in seen:
                seen.append(passage.origin)
        self.origins = seen


# Firmas de las patas inyectables (los tests pasan dobles hermeticos; en
# produccion se usan los defectos de abajo, que tiran del indice real). La
# pata v2 devuelve ademas cuantas citas descarto por no verificar (relleno
# hasta top_k); las demas no descartan por verificacion.
KnowledgeSearch = Callable[[str, int, int], tuple[list[RetrievedPassage], int]]
LegacySearch = Callable[[str, int, int], list[RetrievedPassage]]
LexicalSearch = Callable[[str, int], list[RetrievedPassage]]


def _normalize(text: str) -> str:
    return " ".join((text or "").split()).lower()


def _dedupe(passages: list[RetrievedPassage]) -> list[RetrievedPassage]:
    """El mismo texto desde dos corpora es un solo pasaje (gana el primero,
    que es el v2 verificado). La clave es el texto normalizado: las etiquetas
    difieren por corpus (``kr:`` vs ``kc:``) para el mismo contenido."""
    seen: set[str] = set()
    out: list[RetrievedPassage] = []
    for passage in passages:
        key = _normalize(passage.text) or passage.label
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(passage)
    return out


def _default_knowledge_search(
    question: str, tenant_id: int, limit: int
) -> tuple[list[RetrievedPassage], int]:
    """Pata v2: ``search_knowledge`` con citas verificadas por hash.

    Sin traduccion ES->EN de la consulta (es asincrona y depende del LLM):
    el endpoint directo ``/api/knowledge-rag/query`` la mantiene; aqui el
    e5 multilingue y el BM25 cubren el cruce de idiomas de forma parcial.
    """
    from app.core.config import get_settings
    from app.services.knowledge_rag import runtime
    from app.services.knowledge_rag.ingest import parent_resolver
    from app.services.knowledge_rag.retrieval import search_knowledge

    settings = get_settings()
    if not settings.knowledge_rag_enabled:
        raise _KnowledgeDisabled("knowledge RAG apagado por kill-switch (KNOWLEDGE_RAG_ENABLED=false)")
    # Fail-fast sin tocar el embedder: sin indice o con la coleccion vacia no
    # hay nada que recuperar y cargar e5-large (~2 GB) para devolver vacio es
    # un coste absurdo en tests y en despliegues sin corpus. La ingesta crea
    # la coleccion; una coleccion vacia significa "sin corpus", no un fallo.
    store = runtime.make_store(settings)
    try:
        info = store.client.get_collection(settings.knowledge_rag_collection)
    except Exception as exc:
        raise _KnowledgeSkipped(
            f"knowledge_rag_v2 no disponible ({type(exc).__name__})"
        ) from exc
    if not (info.points_count or 0):
        raise _KnowledgeSkipped("knowledge_rag_v2 vacia: sin corpus indexado")
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        db.info["tenant_id"] = tenant_id
        result = search_knowledge(
            question,
            tenant_id=tenant_id,
            store=store,
            embedder=runtime.make_embedder(settings),
            resolve_parents=parent_resolver(db),
            top_k=limit,
            candidates=settings.knowledge_rag_candidates,
            postprocessors=runtime.make_postprocessors(settings, limit * 2),
            rrf_k=settings.rag_rrf_k,
            dense_weight=settings.rag_dense_weight,
            sparse_weight=settings.rag_sparse_weight,
        )
    passages = [
        RetrievedPassage(
            origin="knowledge_rag_v2",
            text=citation.quote,
            context=citation.context,
            title=citation.title,
            author=citation.author,
            source_uri=citation.source_uri,
            label=f"kr:{citation.chunk_id}",
            verified=True,
            verification="citation_hash",
            scores={k: (float(v) if v is not None else None) for k, v in citation.scores.items()},
            language=citation.language,
            doc_type=citation.doc_type,
            page_number=citation.page_start,
            source_id=citation.source_id,
            point_id=str(citation.chunk_id),
        )
        for citation in result.citations
    ]
    return passages, result.dropped_unverified


class _KnowledgeDisabled(RuntimeError):
    """El kill-switch apago la pata v2: no es un fallo del indice."""


class _KnowledgeSkipped(_KnowledgeDisabled):
    """La pata v2 se salta sin tocar el embedder: indice caido o vacio."""


def _default_legacy_search(question: str, tenant_id: int, limit: int) -> list[RetrievedPassage]:
    """Pata legacy: ``RAGIndex`` sobre ``portfolio_research_documents``.

    El texto es el del payload Qdrant (sin verificar): el llamante rehidrata
    desde Postgres con ``entity_id``/``point_id`` antes de citarlo.
    """
    from app.services.rag import RAGIndex

    hits = RAGIndex().search(
        question, ticker=None, tenant_id=tenant_id, entity_type="knowledge_chunk", limit=limit
    )
    passages = []
    for hit in hits:
        entity_id = hit.get("entity_id")
        passages.append(
            RetrievedPassage(
                origin="legacy_vector",
                text=str(hit.get("text") or ""),
                title=hit.get("title"),
                source_uri=None,
                label=f"kc:{entity_id}" if type(entity_id) is int else f"kp:{hit.get('point_id')}",
                verified=False,
                verification="qdrant_payload",
                scores=dict(hit.get("scores") or {}),
                doc_type=hit.get("source_type"),
                page_number=hit.get("page_number"),
                chunk_index=hit.get("chunk_index"),
                knowledge_document_id=hit.get("knowledge_document_id"),
                entity_id=entity_id if type(entity_id) is int else None,
                point_id=str(hit.get("point_id")) if hit.get("point_id") is not None else None,
            )
        )
    return passages


def _default_lexical_search(question: str, tenant_id: int, db: Any, limit: int) -> list[RetrievedPassage]:
    """Respaldo lexico SQL (sin vectores): ``lexical_library_context``."""
    from app.services.library_context import lexical_library_context, named_investors

    rows = lexical_library_context(
        db, question, authors=named_investors(question), limit=limit
    )
    return [
        RetrievedPassage(
            origin="lexical",
            text=str(row.get("text") or ""),
            title=row.get("title"),
            author=row.get("author"),
            source_uri=row.get("url"),
            label=f"kc:{row.get('id')}",
            verified=False,
            verification="sql_lexical",
            doc_type=row.get("source_type"),
            page_number=row.get("page_number"),
            chunk_index=row.get("chunk_index"),
            knowledge_document_id=row.get("knowledge_document_id"),
            entity_id=row.get("id") if type(row.get("id")) is int else None,
        )
        for row in rows
    ]


def retrieve_unified(
    question: str,
    *,
    tenant_id: int,
    db: Any = None,
    limit: int = 6,
    knowledge_search: KnowledgeSearch | None = None,
    legacy_search: LegacySearch | None = None,
    lexical_search: LexicalSearch | None = None,
    include_lexical: bool = True,
) -> UnifiedResult:
    """Una sola frontera: v2 verificado, luego legacy, luego lexico.

    Cada pata es inyectable: los tests pasan dobles y en produccion se usan
    los defectos. Para desactivar una pata se inyecta un callable que
    devuelve vacio (nunca un flag de entorno). Una pata que falla no tumba
    la consulta: queda en ``notes`` y las demas siguen. ``abstain`` es True
    solo si ninguna pata aporto pasajes.
    """
    if not (question or "").strip():
        raise ValueError("query is empty")
    if type(tenant_id) is not int or tenant_id <= 0:
        return UnifiedResult(notes=["sin tenant valido: no se recupera nada"])
    notes: list[str] = []
    merged: list[RetrievedPassage] = []
    dropped_unverified = 0

    knowledge_fn = knowledge_search if knowledge_search is not None else _default_knowledge_search
    if db is None and knowledge_search is None:
        # Sin sesion no hay resolucion de padres: la pata v2 no puede citar.
        notes.append("knowledge_rag_v2 omitido: sin sesion para resolver padres")
    else:
        try:
            found, dropped = knowledge_fn(question, tenant_id, limit)
            merged.extend(found)
            dropped_unverified += dropped
        except _KnowledgeDisabled as exc:
            notes.append(str(exc))
        except Exception as exc:  # noqa: BLE001 - una pata caida no tumba la consulta
            logger.warning("Unified retrieval: knowledge_rag_v2 fallo: %s", type(exc).__name__)
            notes.append(f"knowledge_rag_v2 no disponible ({type(exc).__name__})")

    legacy_fn = legacy_search if legacy_search is not None else _default_legacy_search
    try:
        merged.extend(legacy_fn(question, tenant_id, max(limit, 20)))
    except Exception as exc:  # noqa: BLE001 - idem
        logger.warning("Unified retrieval: legacy_vector fallo: %s", type(exc).__name__)
        notes.append(f"legacy_vector no disponible ({type(exc).__name__})")

    if include_lexical:
        if lexical_search is not None:
            # Inyectada: el doble no necesita sesion.
            try:
                merged.extend(lexical_search(question, limit))
            except Exception as exc:  # noqa: BLE001 - idem
                logger.warning("Unified retrieval: lexical fallo: %s", type(exc).__name__)
                notes.append(f"lexical no disponible ({type(exc).__name__})")
        elif db is not None:
            try:
                merged.extend(_default_lexical_search(question, tenant_id, db, limit))
            except Exception as exc:  # noqa: BLE001 - idem
                logger.warning("Unified retrieval: lexical fallo: %s", type(exc).__name__)
                notes.append(f"lexical no disponible ({type(exc).__name__})")
        else:
            notes.append("lexical omitido: sin sesion")

    passages = _dedupe(merged)[:limit]
    if not passages:
        notes.append("sin pasajes verificados ni de respaldo: la respuesta debe abstenerse")
    return UnifiedResult(
        passages=passages,
        notes=notes,
        dropped_unverified=dropped_unverified,
    )


def to_library_row(passage: RetrievedPassage) -> dict:
    """Fila en el contrato de ``library_context``/``chat_service``.

    Las filas v2 llevan ``id`` estable ``kr:<point_id>`` (el chat solo lo usa
    como etiqueta ``[knowledge_chunk:<id>]`` y en conjuntos); las legacy y
    lexicas conservan el id entero del chunk. ``knowledge_document_id`` es
    None en v2: no hay documento de biblioteca equivalente y no se inventa.
    """
    return {
        "type": "knowledge_chunk",
        "id": passage.label or passage.entity_id,
        "chunk_id": passage.entity_id,
        "knowledge_document_id": passage.knowledge_document_id,
        "title": passage.title,
        "author": passage.author,
        "year": None,
        "url": passage.source_uri,
        "source_type": passage.doc_type or ("knowledge_rag" if passage.origin == "knowledge_rag_v2" else "knowledge_chunk"),
        "page_number": passage.page_number,
        "chunk_index": passage.chunk_index,
        "text": (passage.text or "")[:1600],
        "evidence_role": "investment_doctrine_not_company_fact",
        "retrieval_origin": passage.origin,
        "verified": passage.verified,
        # Solo la pata legacy los trae: la hidratacion SQL verifica que el
        # punto Qdrant sea el del chunk antes de usar su texto.
        "point_id": passage.point_id,
        "entity_id": passage.entity_id,
    }

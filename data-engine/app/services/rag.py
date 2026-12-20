from __future__ import annotations

import logging
import threading
from math import isfinite
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.core.errors import redact_secrets as _redact_core
from app.llm.base import redact_secrets as _redact_llm
from app.services.hybrid_retrieval import LEGACY_COLLECTION_V2

if TYPE_CHECKING:
    from qdrant_client import QdrantClient


def __getattr__(name: str):
    """Import perezoso de qdrant_client (~0,5 s medido en laboratorio).

    El arranque del API lo pagaba en cadena (routes.chat -> chat_service ->
    library_context -> rag) aunque la búsqueda semántica no entra en la
    mayoría de peticiones; el primer uso real lo importa. Cachea en globals
    para que patch("app.services.rag.QdrantClient") siga funcionando.
    """
    if name == "QdrantClient":
        from qdrant_client import QdrantClient

        globals()["QdrantClient"] = QdrantClient
        return QdrantClient
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

logger = logging.getLogger(__name__)


def redact_secrets(text: str) -> str:
    """Compone ambos redactores: userinfo/password= (core) + Bearer/JSON/token (llm)."""
    return _redact_core(_redact_llm(text))


_QDRANT_CLIENT_POOL: dict[str, QdrantClient] = {}
_QDRANT_POOL_LOCK = threading.Lock()


def get_qdrant_client(url: str) -> QdrantClient:
    """Pool de conexiones thread-safe para reutilizar clientes Qdrant sin reconexiones repetidas.

    Fulfills: VAL-PERF-005
    """
    cached = _QDRANT_CLIENT_POOL.get(url)
    if cached is not None:
        return cached
    with _QDRANT_POOL_LOCK:
        if url not in _QDRANT_CLIENT_POOL:
            client_type = globals().get("QdrantClient") or __getattr__("QdrantClient")
            _QDRANT_CLIENT_POOL[url] = client_type(url=url)
        return _QDRANT_CLIENT_POOL[url]


def clear_qdrant_pool() -> None:
    """Limpia el pool de conexiones (para pruebas y reinicios)."""
    with _QDRANT_POOL_LOCK:
        _QDRANT_CLIENT_POOL.clear()


def select_backfill_batch(
    candidates: list[tuple[str, int, int]],
    *,
    limit_documents: int | None = None,
    limit_chunks: int | None = None,
) -> list[tuple[str, int, int]]:
    """Lote seguro de backfill: acota documentos Y fragmentos a re-embeber.

    ``candidates`` es ``(tipo, id, fragmentos_a_embeber)`` en orden de
    prioridad: en el backfill son los que faltan (``only_missing``), no
    el total del documento. Antes se re-embebia el documento entero y
    un parcial grande (p. ej. 900 de 998 ya indexados) consumia el lote
    entero re-haciendo trabajo hecho, hasta agotar el presupuesto del
    cliente y dejar el drenaje parado tras el candado. El
    primer candidato entra siempre aunque supere el tope de fragmentos:
    sin eso, un documento grande (998 fragmentos) bloquearia el lote para
    siempre y el boton no haria progreso nunca. Con el primero dentro, el
    resto solo entra si cabe entero en el presupuesto; el que no cabe se
    salta (no corta el lote): detras puede haber documentos pequenos que
    si caben, y el grande entrara solo cuando encabece la cola.
    """
    if limit_documents is not None and limit_documents < 1:
        raise ValueError("limit_documents must be >= 1")
    if limit_chunks is not None and limit_chunks < 1:
        raise ValueError("limit_chunks must be >= 1")
    selected: list[tuple[str, int, int]] = []
    spent = 0
    for candidate in candidates:
        if limit_documents is not None and len(selected) >= limit_documents:
            break
        total = max(int(candidate[2]), 0)
        if selected and limit_chunks is not None and spent + total > limit_chunks:
            continue
        selected.append(candidate)
        spent += total
    return selected


def order_backfill_candidates(
    candidates: list[tuple[str, int, int, int]],
) -> list[tuple[str, int, int]]:
    """Orden del backfill con criterio, no por id a ciegas.

    Entrada ``(tipo, id, fragmentos_totales, fragmentos_pendientes)``;
    salida ``(tipo, id, fragmentos_pendientes)``: el presupuesto del
    lote se gasta en lo que falta por embeber, no en el total.

    1. Biblioteca (``knowledge``) antes que filings de empresa
       (``document``): el botón de Biblioteca drena este lote y el
       backlog SEC no puede tapar los documentos que el usuario ve
       pendientes en esa pantalla.
    2. Dentro de cada corpus, primero los que no tienen NADA indexado
       (pendientes == totales), de mayor a menor: un documento con
       0 de 998 fragmentos es invisible para las preguntas y, con el
       orden anterior (menos pendientes primero), quedaba siempre al
       final de la cola — cada documento pequeño nuevo lo adelantaba y
       un drenaje interrumpido nunca llegaba a él.
    3. Después los parcialmente indexados, de menos a más pendientes:
       cada lote completa el mayor número posible.

    Desempate determinista por totales y luego id. Nunca aprueba
    principios ni toca estados: solo ordena la indexacion.
    """
    def key(c: tuple[str, int, int, int]) -> tuple[int, int, int, int, int]:
        kind, doc_id, total, missing = c
        nothing_indexed = missing >= total
        return (
            0 if kind == "knowledge" else 1,
            0 if nothing_indexed else 1,
            -missing if nothing_indexed else missing,
            total,
            doc_id,
        )

    ordered = sorted(candidates, key=key)
    return [(kind, doc_id, missing) for kind, doc_id, _total, missing in ordered]


class RAGIndex:
    collection_name = "portfolio_research_documents"
    # Coleccion versionada e5-large (migracion W-G4): 1024 dims. La historica
    # (MiniLM 384) sigue siendo el default; la v2 se puebla con
    # scripts/reindex_tenant_vectors.py --target v2 y se activa con
    # RAG_COLLECTION + RAG_DENSE_MODEL + RAG_DENSE_DIMS. Mientras la v2 no
    # esta reindexada, nada apunta a ella: lo que responde hoy no cambia.
    collection_name_v2 = LEGACY_COLLECTION_V2
    vector_size = 384

    def __init__(self) -> None:
        self.settings = get_settings()

    def client(self) -> QdrantClient:
        return get_qdrant_client(self.settings.qdrant_url)

    def _setting(self, name: str, default):
        return getattr(self.settings, name, default)

    def _collection(self) -> str:
        """Coleccion efectiva: override opt-in o la historica (compat)."""
        return self._setting("rag_collection", None) or self.collection_name

    def _dims(self) -> int:
        return int(self._setting("rag_dense_dims", self.vector_size) or self.vector_size)

    def _hybrid_wanted(self, hybrid: bool | None) -> bool:
        if hybrid is not None:
            return bool(hybrid)
        return bool(self._setting("rag_hybrid_enabled", False))

    _st_model = None
    _st_error: Exception | None = None
    _st_lock = threading.Lock()
    # Drenaje de backfill en curso por tenant (en este proceso): dos
    # pestañas o dos clics no deben embeber el mismo backlog en paralelo
    # compitiendo con el núcleo. shortcut: guarda en proceso, no entre
    # réplicas del API; revisar si el backfill pasa a un actor de cola.
    _backfill_tenants: set[int] = set()
    _backfill_lock = threading.Lock()
    # Circuit breaker del backend fastembed: una vez falla (p.ej. modelo sin
    # pesos locales), no se reintenta por lote durante la vida del proceso.
    _fastembed_error: Exception | None = None
    # Reranker cross-encoder (W-G4): se carga una vez por proceso y modelo.
    _reranker = None
    _reranker_model_name: str | None = None
    _reranker_lock = threading.Lock()
    # Tamano de lote del reranker: un solo lote de 19 pasajes largos llego a
    # 4,7 GB de RSS (ver _rerank); con 8 quedaba en 2,7 GB y con 4 en ~1,8 GB
    # (modelo ~0,9 GB + ~0,2 GB por pasaje largo en activaciones ONNX). El
    # cross-encoder puntua cada pareja por separado, asi que partir no cambia
    # el resultado, solo el pico de memoria y el numero de llamadas ONNX.
    _RERANK_BATCH_SIZE = 4
    # Colecciones ya aseguradas (existe + índices de payload) por cliente:
    # _ensure_collection hacía 2 llamadas HTTP a Qdrant en CADA búsqueda
    # (medido 2026-12-13 en producción: 1,73 s en 48 búsquedas del lote de
    # /recomendaciones). La clave lleva id(client): el cliente de producción
    # sale del pool (mismo objeto) y un cliente nuevo re-asegura. TTL corto
    # para que una colección recreada por fuera se vuelva a asegurar.
    _ensured: dict[tuple[int, str, bool], float] = {}
    _ensured_lock = threading.Lock()
    _ENSURE_TTL_SECONDS = 600.0
    # Vectores de consulta del lote (la consulta es el ticker): embeber 48
    # tickers costaba ~0,99 s de CPU por carga aunque el vector de un
    # ticker no cambia entre cargas. Caché de proceso acotada por
    # (modelo, texto); solo la usa search_many, nunca documentos.
    _query_vector_cache: dict[tuple[str, str], list[float]] = {}
    _QUERY_VECTOR_CACHE_MAX = 512

    def _embedder(self):
        return type(self).warm_fallback()

    @classmethod
    def warm_fallback(cls, model: str | None = None):
        """Carga (una vez por proceso) el modelo ST de fallback y lo devuelve.

        ``model`` es el denso configurado (``rag_dense_model``): el fallback
        tiene que embeber en el MISMO espacio que el indice, no en MiniLM
        por defecto. Sin argumento se lee de settings (default MiniLM 384,
        el comportamiento historico).

        Si la carga falla, el error se cachea y se relanza siempre la MISMA
        excepcion: el primer intento de import puede fallar de forma distinta
        a los siguientes (p.ej. RuntimeError del import inicial frente a
        ModuleNotFoundError del cache de import de Python) y los llamadores
        necesitan un comportamiento deterministico.
        """
        if cls._st_model is not None:
            return cls._st_model
        with cls._st_lock:
            if cls._st_model is not None:
                return cls._st_model
            if cls._st_error is not None:
                raise cls._st_error
            if model is None:
                # getattr defensivo: los tests usan settings falsos sin este
                # atributo y el default historico (MiniLM) tiene que valer.
                model = str(
                    getattr(get_settings(), "rag_dense_model", None)
                    or "sentence-transformers/all-MiniLM-L6-v2"
                )
            try:
                from sentence_transformers import SentenceTransformer

                cls._st_model = SentenceTransformer(model)
            except Exception as exc:
                cls._st_error = RuntimeError(
                    "sentence-transformers no disponible para el embedder de fallback"
                )
                raise cls._st_error from exc
        return cls._st_model

    def _query_text(self, query: str) -> str:
        """Texto de consulta con el prefijo E5 cuando el modelo lo exige.

        Separado de ``_dense_vectors`` (que embebe DOCUMENTOS con
        "passage: "): la consulta lleva "query: ". Sin prefijos, e5-large
        rinde por debajo de MiniLM: el prefijo ES el contrato del modelo.
        """
        from app.services.hybrid_retrieval import needs_e5_prefixes

        model = str(
            self._setting("rag_dense_model", "sentence-transformers/all-MiniLM-L6-v2")
            or "sentence-transformers/all-MiniLM-L6-v2"
        )
        return f"query: {query}" if needs_e5_prefixes(model) else query

    def _dense_vectors(self, texts: list[str]) -> list[list[float]]:
        """Vectores densos normalizados: fastembed (ONNX) primero, ST fallback.

        Mismo modelo/dims/espacio que produccion (coseno ~1.0 medido entre
        ambos backends): cambiar de backend no invalida el indice.

        Prefijo E5 (W-G4): con un modelo de la familia e5, los documentos se
        embeben como "passage: ..." (las consultas llevan "query: ...", ver
        ``_query_text``). fastembed no anade los prefijos (su
        query_embed/passage_embed delegan en embed), asi que los pone el
        llamador. La firma no cambia: los tests mockean este metodo con un
        solo argumento posicional.
        """
        backend = str(self._setting("rag_embedding_backend", "fastembed") or "fastembed")
        model = str(
            self._setting("rag_dense_model", "sentence-transformers/all-MiniLM-L6-v2")
            or "sentence-transformers/all-MiniLM-L6-v2"
        )
        cls = type(self)
        from app.services.hybrid_retrieval import (
            EmbeddingBusy,
            embed_dense,
            needs_e5_prefixes,
        )

        if needs_e5_prefixes(model):
            texts = [f"passage: {text}" for text in texts]
        if backend.strip().lower() != "sentence-transformers" and cls._fastembed_error is None:
            try:
                return embed_dense(texts, model)
            except EmbeddingBusy:
                # Saturacion transitoria de la puerta de inferencia: no
                # disparar el breaker permanente ni caer al fallback ST
                # (mas pesado: agravaria la saturacion). Esta peticion
                # degrada y la siguiente reintenta fastembed.
                raise
            except Exception as exc:
                # Sin este freno, CADA lote reintentaba fastembed (con intento
                # de descarga del modelo incluido) y caia al fallback ST:
                # "fallback repetido" (worker a 103 % CPU, 5-nov-2026). Se
                # registra una vez y el proceso sigue con ST; reiniciar el
                # proceso reintenta (tras fijar FASTEMBED_CACHE_PATH, p.ej.).
                with cls._st_lock:
                    if cls._fastembed_error is None:
                        cls._fastembed_error = exc
                        logger.warning(
                            "fastembed dense backend unavailable (%s: %s); falling back to sentence-transformers for the rest of this process",
                            type(exc).__name__,
                            redact_secrets(str(exc)),
                        )
        return self._embedder().encode(texts, normalize_embeddings=True).tolist()

    def _sparse_embeddings(self, texts: list[str]):
        """Embeddings sparse (BM25) o None si el hibrido esta off/no disponible."""
        from app.services.hybrid_retrieval import FastembedUnavailable, embed_sparse

        model = str(self._setting("rag_sparse_model", "Qdrant/bm25") or "Qdrant/bm25")
        try:
            return embed_sparse(texts, model)
        except FastembedUnavailable as exc:
            logger.warning(
                "Hybrid sparse disabled (fastembed missing): %s; continuing dense-only",
                redact_secrets(str(exc)),
            )
            return None
        except Exception as exc:
            logger.warning(
                "Sparse embedding failed (%s: %s); continuing dense-only",
                type(exc).__name__,
                redact_secrets(str(exc)),
            )
            return None

    def _ensure_collection(self, client: QdrantClient) -> None:
        import time

        from qdrant_client.models import Distance, VectorParams
        collection = self._collection()
        key = (id(client), collection, self._hybrid_wanted(None))
        with type(self)._ensured_lock:
            fresh_until = type(self)._ensured.get(key, 0.0)
        if fresh_until > time.monotonic():
            return
        collections = [c.name for c in client.get_collections().collections]
        if collection not in collections:
            kwargs: dict = {}
            if self._hybrid_wanted(None):
                from qdrant_client.models import SparseVectorParams

                from app.services.hybrid_retrieval import DEFAULT_SPARSE_VECTOR_NAME

                sparse_name = str(
                    self._setting("rag_sparse_vector_name", DEFAULT_SPARSE_VECTOR_NAME)
                    or DEFAULT_SPARSE_VECTOR_NAME
                )
                kwargs["sparse_vectors_config"] = {sparse_name: SparseVectorParams()}
            client.create_collection(
                collection,
                vectors_config=VectorParams(size=self._dims(), distance=Distance.COSINE),
                **kwargs,
            )
            self._ensure_payload_indexes(client, collection)
            self._mark_ensured(key)
            return
        self._ensure_payload_indexes(client, collection)
        if self._hybrid_wanted(None):
            from app.services import hybrid_retrieval as _hybrid

            sparse_name = str(
                self._setting("rag_sparse_vector_name", _hybrid.DEFAULT_SPARSE_VECTOR_NAME)
                or _hybrid.DEFAULT_SPARSE_VECTOR_NAME
            )
            if not _hybrid.collection_has_sparse(client, collection, sparse_name):
                _hybrid.ensure_sparse_vector(client, collection, sparse_name)
        self._mark_ensured(key)

    def _mark_ensured(self, key: tuple[int, str, bool]) -> None:
        import time

        with type(self)._ensured_lock:
            type(self)._ensured[key] = time.monotonic() + type(self)._ENSURE_TTL_SECONDS

    _PAYLOAD_INDEXES = (
        ("tenant_id", "integer"),
        ("ticker", "keyword"),
        ("entity_type", "keyword"),
        ("public_shared", "bool"),
        ("knowledge_document_id", "integer"),
    )

    def _ensure_payload_indexes(self, client: QdrantClient, collection: str) -> None:
        """Indices de payload de los campos que filtra la busqueda.

        Sin ellos cada busqueda filtrada recorre los payloads: medido 25-oct en
        prod (176k puntos) 5-30 s por consulta y el cliente cortaba a ~5 s;
        con indices 0,01 s. Idempotente (solo crea los que faltan) y nunca
        rompe la busqueda: ante fallo registra y sigue.
        """
        try:
            from qdrant_client.models import PayloadSchemaType

            existing = set((client.get_collection(collection).payload_schema or {}).keys())
            for field, kind in self._PAYLOAD_INDEXES:
                if field not in existing:
                    client.create_payload_index(
                        collection, field_name=field, field_schema=PayloadSchemaType(kind), wait=True
                    )
        except Exception as exc:
            logger.warning("RAG payload index check failed: %s", type(exc).__name__)

    @staticmethod
    def _point_id(chunk, tenant_id: int, entity_type: str) -> str:
        """Id de punto estable para un chunk sin punto registrado.

        Determinista (uuid5 de tenant+tipo+chunk): si el upsert entra en
        Qdrant pero el commit de ``qdrant_point_id`` falla, el reintento
        reescribe EL MISMO punto en vez de crear un duplicado huerfano.
        Un id ya registrado se respeta tal cual (compatibilidad).
        """
        import uuid

        if chunk.qdrant_point_id:
            return chunk.qdrant_point_id
        return str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"gerarai:tenant:{tenant_id}:{entity_type}:{chunk.id}",
            )
        )

    def ingest_document(self, db, document, *, only_missing: bool = False, max_chunks: int | None = None) -> dict:
        from qdrant_client.models import PointStruct
        from sqlalchemy import select

        from app.models import DocumentChunk

        tenant_id = db.info.get("tenant_id")
        if tenant_id is None or document.tenant_id != tenant_id:
            raise ValueError("Tenant context is required to index a document")

        chunks = list(db.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.chunk_index)
        ).all())

        if only_missing:
            # Backfill: lo ya indexado no se re-embebe (su punto y su id
            # ya constan); re-hacerlo era el coste dominante del drenaje.
            # La ingesta normal (only_missing=False) sigue re-escribiendo
            # todo: es la via de reparacion si un punto desaparecio.
            chunks = [c for c in chunks if not c.qdrant_point_id]
        if max_chunks is not None:
            # Un documento mayor que el lote entra por partes: cada
            # llamada embebe como mucho max_chunks y el resto sigue
            # pendiente para el siguiente lote, en vez de una peticion
            # sincrona que agota el presupuesto del cliente.
            chunks = chunks[: max(int(max_chunks), 0)]
        if not chunks:
            return {"chunks_indexed": 0, "collection": self._collection()}

        texts = [c.text for c in chunks]
        vectors = self._dense_vectors(texts)
        expected_dims = self._dims()
        if any(len(vector) != expected_dims for vector in vectors):
            return {
                "chunks_indexed": 0,
                "error": (
                    f"Dense embedding dims mismatch: got {len(vectors[0]) if vectors else 0}, "
                    f"collection expects {expected_dims} "
                    "(rag_dense_dims/rag_collection opt-in + rebuild_tenant required)"
                ),
                "collection": self._collection(),
            }

        hybrid = self._hybrid_wanted(None)
        sparse_vectors = self._sparse_embeddings(texts) if hybrid else None
        sparse_skipped = bool(hybrid and sparse_vectors is None)
        if hybrid and sparse_vectors is not None:
            from app.services import hybrid_retrieval as _hybrid

            sparse_name = str(
                self._setting("rag_sparse_vector_name", _hybrid.DEFAULT_SPARSE_VECTOR_NAME)
                or _hybrid.DEFAULT_SPARSE_VECTOR_NAME
            )
        else:
            sparse_name = ""

        ticker = None
        if document.company_id:
            from app.models import Company
            company = db.get(Company, document.company_id)
            ticker = company.ticker if company else None

        # El id NO se escribe en el chunk hasta que el upsert confirma:
        # antes se asignaba al construir los puntos y un fallo de Qdrant
        # dejaba la sesion sucia; cualquier commit posterior persistia
        # qdrant_point_id sin punto detras (buscable falso en la UI).
        point_ids = [
            self._point_id(chunk, tenant_id, "document_chunk") for chunk in chunks
        ]
        points = []
        for index, (chunk, vector) in enumerate(zip(chunks, vectors)):
            point_id = point_ids[index]
            if sparse_vectors is not None:
                from app.services.hybrid_retrieval import hybrid_point_vector

                point_vector = hybrid_point_vector(vector, sparse_vectors[index], sparse_name)
            else:
                point_vector = vector
            points.append(PointStruct(
                id=point_id,
                vector=point_vector,
                payload={
                    "text": chunk.text,
                    "ticker": ticker,
                    "document_id": document.id,
                    "chunk_index": chunk.chunk_index,
                    "entity_type": "document_chunk",
                    "entity_id": chunk.id,
                    "source_type": document.source_type,
                    "title": document.title,
                    "tenant_id": tenant_id,
                },
            ))

        try:
            client = self.client()
            self._ensure_collection(client)
            client.upsert(collection_name=self._collection(), points=points)
        except Exception as exc:
            return {"chunks_indexed": 0, "error": redact_secrets(str(exc)), "collection": self._collection()}
        # Solo con el punto dentro se registra el id; si el commit falla,
        # el reintento reescribe el mismo punto determinista (idempotente).
        for chunk, point_id in zip(chunks, point_ids):
            chunk.qdrant_point_id = point_id
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            return {"chunks_indexed": 0, "error": redact_secrets(str(exc)), "collection": self._collection()}

        result: dict = {"chunks_indexed": len(points), "collection": self._collection()}
        if sparse_skipped:
            result["sparse_skipped"] = True
        return result

    def ingest_knowledge_document(self, db, document, *, only_missing: bool = False, max_chunks: int | None = None) -> dict:
        from qdrant_client.models import PointStruct
        from sqlalchemy import select

        from app.models import KnowledgeChunk

        tenant_id = db.info.get("tenant_id")
        if tenant_id is None or document.tenant_id != tenant_id:
            raise ValueError("Tenant context is required to index knowledge")
        chunks = list(
            db.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.knowledge_document_id == document.id)
                .order_by(KnowledgeChunk.chunk_index)
            ).all()
        )
        if only_missing:
            chunks = [c for c in chunks if not c.qdrant_point_id]
        if max_chunks is not None:
            chunks = chunks[: max(int(max_chunks), 0)]
        if not chunks:
            return {"chunks_indexed": 0, "collection": self._collection()}
        vectors = self._dense_vectors([chunk.content for chunk in chunks])
        expected_dims = self._dims()
        if any(len(vector) != expected_dims for vector in vectors):
            return {
                "chunks_indexed": 0,
                "error": (
                    f"Dense embedding dims mismatch: got {len(vectors[0]) if vectors else 0}, "
                    f"collection expects {expected_dims} "
                    "(rag_dense_dims/rag_collection opt-in + rebuild_tenant required)"
                ),
                "collection": self._collection(),
            }
        # Solo los documentos que pasan el gate publico (tipo publico,
        # metadata.public is True y licencia) pueden recuperarse desde otro
        # tenant. El resto queda privado aunque comparta la coleccion.
        from app.services.knowledge_library_service import is_publicly_shareable_knowledge_doc

        public_shared = is_publicly_shareable_knowledge_doc(document)
        hybrid = self._hybrid_wanted(None)
        sparse_vectors = self._sparse_embeddings([chunk.content for chunk in chunks]) if hybrid else None
        sparse_skipped = bool(hybrid and sparse_vectors is None)
        if hybrid and sparse_vectors is not None:
            from app.services import hybrid_retrieval as _hybrid

            sparse_name = str(
                self._setting("rag_sparse_vector_name", _hybrid.DEFAULT_SPARSE_VECTOR_NAME)
                or _hybrid.DEFAULT_SPARSE_VECTOR_NAME
            )
        else:
            sparse_name = ""
        # Id determinista y sin escribir en el chunk hasta que el upsert
        # confirma (ver ingest_document): un fallo no deja buscables falsos.
        point_ids = [
            self._point_id(chunk, tenant_id, "knowledge_chunk") for chunk in chunks
        ]
        points = []
        for index, (chunk, vector) in enumerate(zip(chunks, vectors)):
            point_id = point_ids[index]
            if sparse_vectors is not None:
                from app.services.hybrid_retrieval import hybrid_point_vector

                point_vector = hybrid_point_vector(vector, sparse_vectors[index], sparse_name)
            else:
                point_vector = vector
            points.append(
                PointStruct(
                    id=point_id,
                    vector=point_vector,
                    payload={
                        "text": chunk.content,
                        "title": document.title,
                        "source_type": document.document_type,
                        "knowledge_document_id": document.id,
                        "collection_id": document.collection_id,
                        "chunk_index": chunk.chunk_index,
                        "page_number": chunk.page_number,
                        "entity_type": "knowledge_chunk",
                        "entity_id": chunk.id,
                        "tenant_id": tenant_id,
                        "public_shared": public_shared,
                    },
                )
            )
        try:
            client = self.client()
            self._ensure_collection(client)
            client.upsert(collection_name=self._collection(), points=points)
        except Exception as exc:
            return {
                "chunks_indexed": 0,
                "error": redact_secrets(str(exc)),
                "collection": self._collection(),
            }
        for chunk, point_id in zip(chunks, point_ids):
            chunk.qdrant_point_id = point_id
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            return {
                "chunks_indexed": 0,
                "error": redact_secrets(str(exc)),
                "collection": self._collection(),
            }
        result = {"chunks_indexed": len(points), "collection": self._collection()}
        if sparse_skipped:
            result["sparse_skipped"] = True
        return result

    def delete_tenant_points(self, tenant_id: int) -> int:
        """Borra todos los puntos del tenant (indice desechable, datos derivados).

        No crea la coleccion si no existe: un tenant que nunca activo la
        ingesta vectorial no debe provocar efectos laterales al borrarse. Un
        fallo de Qdrant se propaga: el llamador decide si puede publicar
        exito (borrado de cuenta) o solo registrar la incidencia (retencion).
        """
        return self._delete_points(tenant_id)

    def delete_document_points(self, tenant_id: int, document_id: int) -> int:
        """Borra los puntos de un documento financiero concreto."""
        return self._delete_points(tenant_id, ("document_id", document_id))

    def delete_knowledge_document_points(
        self, tenant_id: int, knowledge_document_id: int
    ) -> int:
        """Borra los puntos de un documento de la biblioteca de conocimiento."""
        return self._delete_points(
            tenant_id, ("knowledge_document_id", knowledge_document_id)
        )

    def _delete_points(
        self, tenant_id: int, extra: tuple[str, int] | None = None
    ) -> int:
        from qdrant_client.models import (
            FieldCondition,
            Filter,
            FilterSelector,
            MatchValue,
        )

        client = self.client()
        collection = self._collection()
        if not client.collection_exists(collection):
            return 0
        must = [
            FieldCondition(
                key="tenant_id",
                match=MatchValue(value=tenant_id),
            )
        ]
        if extra is not None:
            key, value = extra
            must.append(
                FieldCondition(key=key, match=MatchValue(value=value))
            )
        client.delete(
            collection_name=collection,
            points_selector=FilterSelector(filter=Filter(must=must)),
            wait=True,
        )
        return 1

    def backfill_missing_documents(
        self,
        db,
        *,
        limit_documents: int | None = None,
        limit_chunks: int | None = None,
        dry_run: bool = False,
        exclude: set[tuple[str, int]] | None = None,
    ) -> dict:
        """Indexa solo los documentos con chunks sin punto en Qdrant.

        Reparacion segura de lo ingerido con la ingesta vectorial apagada
        (``CAVAAI_ENABLE_VECTOR_INGEST`` sin poner: el documento entra, sus
        chunks quedan con ``qdrant_point_id`` nulo y la biblioteca dice
        «0 de N fragmentos buscables» para siempre, porque nada reintenta).

        A diferencia de ``rebuild_tenant`` NO borra el indice del tenant
        antes: un fallo a mitad deja lo ya indexado intacto. Es idempotente
        (ids de punto deterministas, ver ``_point_id``; lo ya indexado se
        salta porque su documento no aparece en la seleccion) y acotado al
        tenant de la sesion. ``dry_run`` solo cuenta, sin embeber ni tocar
        Qdrant. Un documento que falla se registra y no detiene el lote.
        ``exclude`` aparta documentos que ya fallaron en esta pasada de
        drenaje: sin eso, diez documentos que siempre fallan encabezan
        cada lote (orden por pendientes) y los de detras no se intentan
        nunca. Los conteos de pendientes siguen siendo los totales.
        """
        from sqlalchemy import case, func, select

        from app.models import Document, DocumentChunk, KnowledgeChunk, KnowledgeDocument

        tenant_id = db.info.get("tenant_id")
        if tenant_id is None:
            raise ValueError("Tenant context is required to backfill the vector index")
        if limit_documents is not None and limit_documents < 1:
            raise ValueError("limit_documents must be >= 1")
        if limit_chunks is not None and limit_chunks < 1:
            raise ValueError("limit_chunks must be >= 1")

        def _missing() -> tuple[list[tuple[str, int, int]], int, int]:
            # (tipo, id, fragmentos sin punto a embeber) + pendientes.
            # El presupuesto se mide en faltantes: el backfill ya no
            # re-embebe lo indexado (only_missing).
            knowledge_rows = db.execute(
                select(
                    KnowledgeChunk.knowledge_document_id,
                    func.count(KnowledgeChunk.id),
                    func.sum(
                        case(
                            (KnowledgeChunk.qdrant_point_id.is_(None), 1), else_=0
                        )
                    ),
                )
                .join(
                    KnowledgeDocument,
                    KnowledgeDocument.id == KnowledgeChunk.knowledge_document_id,
                )
                .where(
                    KnowledgeDocument.tenant_id == tenant_id,
                    # Solo documentos con texto extraido (ready): uno en
                    # cola/en curso/fallido no se indexa en masa sin
                    # criterio; su reparacion es la ingesta, no este lote.
                    KnowledgeDocument.status == "ready",
                )
                .group_by(KnowledgeChunk.knowledge_document_id)
                .having(
                    func.sum(
                        case(
                            (KnowledgeChunk.qdrant_point_id.is_(None), 1), else_=0
                        )
                    )
                    > 0
                )
                .order_by(KnowledgeChunk.knowledge_document_id)
            ).all()
            document_rows = db.execute(
                select(
                    DocumentChunk.document_id,
                    func.count(DocumentChunk.id),
                    func.sum(
                        case((DocumentChunk.qdrant_point_id.is_(None), 1), else_=0)
                    ),
                )
                .join(Document, Document.id == DocumentChunk.document_id)
                .where(Document.tenant_id == tenant_id)
                .group_by(DocumentChunk.document_id)
                .having(
                    func.sum(
                        case((DocumentChunk.qdrant_point_id.is_(None), 1), else_=0)
                    )
                    > 0
                )
                .order_by(DocumentChunk.document_id)
            ).all()
            candidates = order_backfill_candidates(
                [
                    ("knowledge", int(row[0]), int(row[1] or 0), int(row[2] or 0))
                    for row in knowledge_rows
                ]
                + [
                    ("document", int(row[0]), int(row[1] or 0), int(row[2] or 0))
                    for row in document_rows
                ]
            )
            knowledge_missing = sum(int(row[2] or 0) for row in knowledge_rows)
            missing_chunks = knowledge_missing + sum(
                int(row[2] or 0) for row in document_rows
            )
            return candidates, missing_chunks, knowledge_missing

        candidates, missing_before, knowledge_missing_before = _missing()
        knowledge_ids = [cid for kind, cid, _ in candidates if kind == "knowledge"]
        document_ids = [cid for kind, cid, _ in candidates if kind == "document"]
        result: dict = {
            "tenant_id": tenant_id,
            "collection": self._collection(),
            "dry_run": dry_run,
            "knowledge_documents_missing": len(knowledge_ids),
            "documents_missing": len(document_ids),
            "chunks_missing_before": missing_before,
            "chunks_missing_after": missing_before,
            # Solo Biblioteca: el progreso que pinta esa pantalla no puede
            # mezclar fragmentos de filings de empresa (otro corpus), o el
            # % buscable y los pendientes dejaban de cuadrar entre sí.
            "knowledge_chunks_missing_before": knowledge_missing_before,
            "knowledge_chunks_missing_after": knowledge_missing_before,
            "already_running": False,
            "batch_documents": 0,
            "batch_chunks": 0,
            "documents_indexed": 0,
            "chunks_indexed": 0,
            "errors": [],
        }
        if dry_run:
            return result

        with RAGIndex._backfill_lock:
            if tenant_id in RAGIndex._backfill_tenants:
                result["already_running"] = True
                return result
            RAGIndex._backfill_tenants.add(tenant_id)
        try:
            excluded = exclude or set()
            batch = select_backfill_batch(
                [c for c in candidates if (c[0], c[1]) not in excluded],
                limit_documents=limit_documents,
                limit_chunks=limit_chunks,
            )
            result["batch_documents"] = len(batch)
            result["batch_chunks"] = sum(missing for _, _, missing in batch)
            # Presupuesto de fragmentos del lote repartido entre sus
            # documentos: el primero puede ser mayor que el tope (entra
            # por partes, ver select_backfill_batch) y sin este reparto
            # una sola llamada embebia miles de fragmentos en sincrono.
            chunk_budget = limit_chunks
            for kind, document_id, missing in batch:
                per_document_cap = (
                    max(chunk_budget, 0) if chunk_budget is not None else None
                )
                if kind == "knowledge":
                    document = db.get(KnowledgeDocument, document_id)
                    if document is None:
                        continue
                    outcome = self.ingest_knowledge_document(
                        db, document, only_missing=True, max_chunks=per_document_cap,
                    )
                    error_key = "knowledge_document_id"
                else:
                    document = db.get(Document, document_id)
                    if document is None:
                        continue
                    outcome = self.ingest_document(
                        db, document, only_missing=True, max_chunks=per_document_cap,
                    )
                    error_key = "document_id"
                if outcome.get("error"):
                    result["errors"].append(
                        {error_key: document_id, "error": outcome["error"]}
                    )
                else:
                    result["documents_indexed"] += 1
                    result["chunks_indexed"] += int(outcome.get("chunks_indexed", 0))
                if chunk_budget is not None:
                    chunk_budget -= int(outcome.get("chunks_indexed", 0))
            _candidates, missing_after, knowledge_missing_after = _missing()
            result["chunks_missing_after"] = missing_after
            result["knowledge_chunks_missing_after"] = knowledge_missing_after
            return result
        finally:
            with RAGIndex._backfill_lock:
                RAGIndex._backfill_tenants.discard(tenant_id)

    def rebuild_tenant(self, db) -> dict:
        """Recreate one tenant's disposable Qdrant index from PostgreSQL chunks."""
        from qdrant_client.models import (
            FieldCondition,
            Filter,
            FilterSelector,
            MatchValue,
        )
        from sqlalchemy import select

        from app.models import Document, KnowledgeDocument

        tenant_id = db.info.get("tenant_id")
        if tenant_id is None:
            raise ValueError("Tenant context is required to rebuild the vector index")

        client = self.client()
        self._ensure_collection(client)
        client.delete(
            collection_name=self._collection(),
            points_selector=FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(
                            key="tenant_id",
                            match=MatchValue(value=tenant_id),
                        )
                    ]
                )
            ),
            wait=True,
        )

        documents = list(
            db.scalars(
                select(Document)
                .where(Document.tenant_id == tenant_id)
                .order_by(Document.id)
            ).all()
        )
        indexed = 0
        errors: list[dict] = []
        for document in documents:
            result = self.ingest_document(db, document)
            indexed += int(result.get("chunks_indexed", 0))
            if result.get("error"):
                errors.append({"document_id": document.id, "error": result["error"]})
        knowledge_documents = list(
            db.scalars(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.tenant_id == tenant_id)
                .order_by(KnowledgeDocument.id)
            ).all()
        )
        for document in knowledge_documents:
            result = self.ingest_knowledge_document(db, document)
            indexed += int(result.get("chunks_indexed", 0))
            if result.get("error"):
                errors.append(
                    {"knowledge_document_id": document.id, "error": result["error"]}
                )
        return {
            "tenant_id": tenant_id,
            "documents": len(documents),
            "knowledge_documents": len(knowledge_documents),
            "chunks_indexed": indexed,
            "errors": errors,
            "collection": self._collection(),
        }

    @staticmethod
    def _row(point, score: float, scores: dict | None = None) -> dict:
        """Mapea un ScoredPoint al dict de contrato (estable desde el origen)."""
        row = {
            "text": point.payload.get("text", ""),
            "ticker": point.payload.get("ticker"),
            "document_id": point.payload.get("document_id"),
            "knowledge_document_id": point.payload.get("knowledge_document_id"),
            "collection_id": point.payload.get("collection_id"),
            "page_number": point.payload.get("page_number"),
            "source_type": point.payload.get("source_type"),
            "title": point.payload.get("title"),
            "score": score,
            "point_id": point.id,
            "entity_type": point.payload.get("entity_type"),
            "entity_id": point.payload.get("entity_id"),
            "chunk_index": point.payload.get("chunk_index"),
        }
        if scores is not None:
            row["scores"] = scores
        return row

    def _query_filter(
        self,
        ticker: str | None,
        tenant_id: int | None,
        entity_type: str | None = None,
        *,
        include_public: bool = False,
        knowledge_document_ids: list[int] | None = None,
    ):
        """Filtro de busqueda: privado por defecto, tenant OR publico si se pide.

        ``include_public`` mete el tenant en ``should`` junto a
        ``public_shared=True`` (OR); sin el flag el tenant sigue en ``must`` y
        ningun punto de otro tenant puede colarse.
        """
        from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue
        conditions: list[Any] = []
        should: list[Any] = []
        if ticker:
            conditions.append(
                FieldCondition(
                    key="ticker", match=MatchValue(value=ticker)
                )
            )
        if tenant_id is not None:
            tenant_condition = FieldCondition(
                key="tenant_id",
                match=MatchValue(value=tenant_id),
            )
            if include_public:
                should.extend([
                    tenant_condition,
                    FieldCondition(key="public_shared", match=MatchValue(value=True)),
                ])
            else:
                conditions.append(tenant_condition)
        elif include_public:
            conditions.append(
                FieldCondition(key="public_shared", match=MatchValue(value=True))
            )
        if entity_type:
            conditions.append(
                FieldCondition(key="entity_type", match=MatchValue(value=entity_type))
            )
        if knowledge_document_ids is not None:
            conditions.append(FieldCondition(
                key="knowledge_document_id", match=MatchAny(any=knowledge_document_ids),
            ))
        return Filter(must=conditions, should=should or None) if (conditions or should) else None

    def _reranker_model(self) -> str:
        """Modelo del reranker configurado ("" = desactivado)."""
        return str(self._setting("rag_reranker_model", "") or "").strip()

    def _rerank(self, query: str, rows: list[dict]) -> list[dict]:
        """Reordena filas por el cross-encoder; fail-open al orden previo.

        Reutiliza ``FastembedReranker`` (el mismo wrapper que knowledge_rag):
        el modelo se carga una vez por proceso. Ante cualquier fallo (modelo
        sin pesos, ONNX roto) registra y devuelve las filas tal cual: un
        reranker caido no puede tumbar la busqueda. El ``score`` final es el
        del reranker y ``scores["rerank"]`` lo deja trazado junto a
        dense/sparse/rrf cuando los hay.

        Las filas se puntuan en lotes de ``_RERANK_BATCH_SIZE``: el
        cross-encoder es independiente por pareja (consulta, pasaje), asi que
        partir no cambia el resultado, pero un solo lote de 19 pasajes largos
        llego a 4,7 GB de RSS (modelo ~0,9 GB + ~0,2 GB por pasaje en
        activaciones ONNX del lote). Con lotes de 4 el pico por busqueda queda
        en ~1,8 GB.
        """
        model = self._reranker_model()
        if not model or len(rows) <= 1:
            return rows
        cls = type(self)
        try:
            from app.services.knowledge_rag.rerank import FastembedReranker

            with cls._reranker_lock:
                if cls._reranker is None or cls._reranker_model_name != model:
                    cls._reranker = FastembedReranker(model)
                    cls._reranker_model_name = model
            texts = [row.get("text") or "" for row in rows]
            scores: list[float] = []
            batch = cls._RERANK_BATCH_SIZE
            for start in range(0, len(texts), batch):
                scores.extend(cls._reranker.score(query, texts[start : start + batch]))
        except Exception as exc:
            logger.warning(
                "RAG reranker unavailable (%s: %s); keeping pre-rerank order",
                type(exc).__name__,
                redact_secrets(str(exc)),
            )
            return rows
        ranked = sorted(
            zip(rows, scores, strict=True),
            key=lambda item: (-float(item[1]), str(item[0].get("point_id"))),
        )
        out: list[dict] = []
        for row, score in ranked:
            new_row = dict(row)
            merged = dict(row.get("scores") or {})
            if "dense" not in merged and "rrf" not in merged:
                # Camino denso: el score previo ES el denso; sin esto la
                # traza perderia de donde venia la fila antes del reranker.
                merged["dense"] = float(row.get("score") or 0.0)
            merged["rerank"] = float(score)
            new_row["scores"] = merged
            new_row["score"] = float(score)
            out.append(new_row)
        return out

    def search(
        self,
        query: str,
        ticker: str | None = None,
        limit: int = 5,
        tenant_id: int | None = None,
        hybrid: bool | None = None,
        *,
        entity_type: str | None = None,
        include_public: bool = False,
        raise_on_error: bool = False,
        knowledge_document_ids: list[int] | None = None,
    ) -> list[dict]:
        """Busqueda semantica densa (default, contrato intacto) o hibrida RRF.

        ``hybrid=None`` respeta ``rag_hybrid_enabled``; ``hybrid=False``
        fuerza el path denso historico (sin campo ``scores``). En modo
        hibrido cada hit suma ``scores`` = {dense, sparse, rrf} y ``score``
        es la fusion RRF. ``include_public`` suma el corpus publico compartido
        de cualquier tenant; el privado de otro tenant sigue fuera. Ante
        cualquier fallo devuelve [] con warning.

        Reranker (W-G4): con ``rag_reranker_model`` configurado, se recuperan
        ``rag_reranker_candidates`` filas y el cross-encoder las reordena;
        ``score`` pasa a ser el del reranker y ``scores`` suma ``rerank``.
        Sin reranker, el camino y el contrato son los de siempre.

        ``raise_on_error=False`` (default, contrato historico): cualquier
        fallo devuelve [] con warning. Con ``True`` la excepcion propaga tras
        el warning para que el llamante pueda marcar degradacion (p. ej. la
        frontera unificada o el contexto de tesis): una caida de Qdrant no
        debe ser indistinguible de "sin evidencia".
        """
        if knowledge_document_ids == [] or (tenant_id is None and not include_public):
            return []
        try:
            from app.services.hybrid_retrieval import embedding_query_scope

            with embedding_query_scope():
                vector = self._dense_vectors([self._query_text(query)])[0]
            client = self.client()
            self._ensure_collection(client)
            query_filter = self._query_filter(
                ticker, tenant_id, entity_type, include_public=include_public,
                knowledge_document_ids=knowledge_document_ids,
            )
            reranker = self._reranker_model()
            take = (
                int(self._setting("rag_reranker_candidates", 100) or 100)
                if reranker
                else limit
            )
            if not self._hybrid_wanted(hybrid):
                results = client.query_points(
                    collection_name=self._collection(),
                    query=vector,
                    query_filter=query_filter,
                    limit=take,
                    with_payload=True,
                ).points
                rows = [self._row(r, r.score) for r in results if self._meets_min_score(r.score)]
            else:
                rows = self._hybrid_search(
                    client, query, vector, query_filter, take, fetch=take if reranker else None
                )
            if reranker:
                rows = self._apply_rerank_floor(self._rerank(query, rows))[:limit]
            return rows
        except Exception as exc:
            # Fallar en silencio ocultaba que la busqueda semantica no
            # funcionaba (embedder o Qdrant caidos): se registra la causa.
            logger.warning("RAG search failed: %s: %s", type(exc).__name__, redact_secrets(str(exc)))
            if raise_on_error:
                raise
            return []

    def _cached_query_vectors(self, texts: list[str]) -> list[list[float]]:
        """Embeddings de consulta con caché de proceso acotada (FIFO).

        Solo para consultas repetidas del lote (tickers); los documentos
        siguen embebiéndose sin caché en ``_dense_vectors``.
        """
        model = str(
            self._setting("rag_dense_model", "sentence-transformers/all-MiniLM-L6-v2")
            or "sentence-transformers/all-MiniLM-L6-v2"
        )
        cls = type(self)
        with cls._ensured_lock:
            cached = [cls._query_vector_cache.get((model, text)) for text in texts]
        missing = [text for text, vector in zip(texts, cached) if vector is None]
        fresh_by_text: dict[str, list[float]] = {}
        if missing:
            fresh = self._dense_vectors(missing)
            with cls._ensured_lock:
                for text, vector in zip(missing, fresh):
                    cls._query_vector_cache[(model, text)] = vector
                while len(cls._query_vector_cache) > cls._QUERY_VECTOR_CACHE_MAX:
                    cls._query_vector_cache.pop(next(iter(cls._query_vector_cache)))
            fresh_by_text = dict(zip(missing, fresh))
        return [
            vector if vector is not None else fresh_by_text[text]
            for text, vector in zip(texts, cached)
        ]

    def search_many(
        self,
        queries: list[tuple[str, str | None]],
        limit: int = 5,
        tenant_id: int | None = None,
    ) -> list[list[dict]]:
        """Varias búsquedas densas en una sola pasada (lote de recomendaciones).

        ``queries`` es [(consulta, ticker)]; devuelve una lista de hits por
        consulta, en el mismo orden y con el mismo contrato que ``search``
        (fail-open a [] por consulta). El camino por ticker pagaba por
        empresa: embedding suelto + _ensure_collection (2 HTTP) +
        query_points (medido 2026-12-13, 48 empresas: RAG 4,09 s de un lote
        caliente de 6,12 s; query_points x48 = 2,15 s frente a 0,13 s en
        query_batch_points). Aquí: un embedding por lote, un ensure y un
        query_batch_points. Con híbrido o reranker activos no se inventa un
        atajo: se delega en ``search`` consulta a consulta, semántica exacta.
        """
        if not queries:
            return []
        if tenant_id is None:
            return [[] for _ in queries]
        if self._hybrid_wanted(None) or self._reranker_model():
            return [
                self.search(query, ticker=ticker, limit=limit, tenant_id=tenant_id)
                for query, ticker in queries
            ]
        try:
            from qdrant_client.models import QueryRequest

            vectors = self._cached_query_vectors([self._query_text(q) for q, _ in queries])
            client = self.client()
            self._ensure_collection(client)
            requests = [
                QueryRequest(
                    query=vector,
                    filter=self._query_filter(ticker, tenant_id, None, include_public=False),
                    limit=limit,
                    with_payload=True,
                )
                for vector, (_query, ticker) in zip(vectors, queries)
            ]
            responses = client.query_batch_points(
                collection_name=self._collection(), requests=requests
            )
            return [
                [
                    self._row(point, point.score)
                    for point in response.points
                    if self._meets_min_score(point.score)
                ]
                for response in responses
            ]
        except Exception as exc:  # noqa: BLE001 - mismo fail-open que search
            logger.warning(
                "RAG search_many failed: %s: %s",
                type(exc).__name__,
                redact_secrets(str(exc)),
            )
            return [[] for _ in queries]

    def _meets_min_score(self, score) -> bool:
        """Corte opcional del score denso (``rag_min_score``, 0.0 = desactivado).

        Se aplica a todo score denso (coseno Qdrant): path denso, fallback
        denso del hibrido y componente denso de la fusion RRF. La propia
        puntuacion fusionada RRF nunca se corta (escala ~1/(k+rank),
        incomparable). Con umbral activo se exige una puntuacion finita por
        encima del minimo; un hit sin componente denso no pasa.
        """
        minimum = float(self._setting("rag_min_score", 0.0) or 0.0)
        if minimum <= 0.0:
            return True
        try:
            numeric = float(score)
        except (TypeError, ValueError):
            return False
        return isfinite(numeric) and numeric >= minimum

    def _apply_rerank_floor(self, rows: list[dict]) -> list[dict]:
        """Corte por score del reranker (``rag_min_rerank_score``, None = off).

        Misma regla que el gate de knowledge_rag (``meets_rerank_threshold``):
        con umbral configurado se exige una puntuacion finita por encima del
        minimo; sin umbral el reranker opcional no descarta nada. Fallback:
        si el reranker falla, ``_rerank`` es fail-open y las filas no llevan
        score de rerank; un candidato nunca rerankeado (fallback o atajo de
        un solo candidato) NO se descarta en silencio: el umbral solo se
        aplica a filas efectivamente puntuadas.
        """
        minimum = self._setting("rag_min_rerank_score", None)
        if minimum is None:
            return rows
        from app.services.knowledge_rag.retrieval import meets_rerank_threshold

        kept = []
        for row in rows:
            scores = row.get("scores") or {}
            if "rerank" not in scores:
                # Candidato nunca rerankeado (p. ej. el atajo de un solo
                # candidato de ``_rerank``): el umbral no lo descarta en
                # silencio, simplemente no se aplica a lo que no se puntuo.
                kept.append(row)
            elif meets_rerank_threshold(scores.get("rerank"), float(minimum)):
                kept.append(row)
        return kept

    def _hybrid_search(self, client, query: str, dense_vector: list[float], query_filter, limit: int, fetch: int | None = None) -> list[dict]:
        """Denso + BM25 con fusion RRF (lado cliente). Degrada a denso-only.

        ``fetch`` fija el sobremuestreo por rama (por defecto
        ``prefetch_limit(limit)``). Con reranker, el llamador pasa
        ``fetch=take`` para que la fusion entregue la ventana de candidatos
        completa sin el x3 del prefetch.
        """
        from app.services import hybrid_retrieval as _hybrid

        sparse_vectors = self._sparse_embeddings([query])
        if sparse_vectors is None:
            results = client.query_points(
                collection_name=self._collection(),
                query=dense_vector,
                query_filter=query_filter,
                limit=limit,
                with_payload=True,
            ).points
            return [self._row(r, r.score) for r in results if self._meets_min_score(r.score)]

        per_branch = _hybrid.prefetch_limit(limit) if fetch is None else max(int(fetch), 1)
        dense_hits = client.query_points(
            collection_name=self._collection(),
            query=dense_vector,
            query_filter=query_filter,
            limit=per_branch,
            with_payload=True,
        ).points
        sparse_name = str(
            self._setting("rag_sparse_vector_name", _hybrid.DEFAULT_SPARSE_VECTOR_NAME)
            or _hybrid.DEFAULT_SPARSE_VECTOR_NAME
        )
        try:
            sparse_hits = _hybrid.sparse_search_points(
                client,
                self._collection(),
                _hybrid.to_qdrant_sparse(sparse_vectors[0]),
                sparse_name=sparse_name,
                query_filter=query_filter,
                limit=per_branch,
            )
        except Exception as exc:
            logger.warning(
                "Hybrid sparse search failed (%s: %s); continuing dense-only",
                type(exc).__name__,
                redact_secrets(str(exc)),
            )
            return [self._row(r, r.score) for r in dense_hits[:limit] if self._meets_min_score(r.score)]

        payloads: dict[str, object] = {}
        for point in list(dense_hits) + list(sparse_hits):
            payloads.setdefault(str(point.id), point)
        fused = _hybrid.rrf_fuse(
            [_hybrid.RankedId(str(p.id), float(p.score)) for p in dense_hits],
            [_hybrid.RankedId(str(p.id), float(p.score)) for p in sparse_hits],
            k=int(self._setting("rag_rrf_k", _hybrid.DEFAULT_RRF_K) or _hybrid.DEFAULT_RRF_K),
            dense_weight=float(self._setting("rag_dense_weight", 1.0)),
            sparse_weight=float(self._setting("rag_sparse_weight", 1.0)),
        )
        rows = []
        # El corte denso se aplica al componente denso del hit ANTES del
        # recorte final a ``limit`` (la fusion RRF tiene otra escala y nunca
        # se corta): con umbral activo, un hit sin parte densa (solo BM25)
        # tampoco pasa, misma regla que el gate v2. Cortar despues de
        # truncar dejaria huecos: un hit valido fuera del top-limit no
        # entraria nunca. Con el umbral apagado (0.0) nada se filtra y los
        # hits solo-BM25 se conservan.
        for hit in fused:
            if not self._meets_min_score(hit.dense_score):
                continue
            point = payloads[hit.point_id]
            rows.append(self._row(
                point,
                hit.fused_score,
                {"dense": hit.dense_score, "sparse": hit.sparse_score, "rrf": hit.fused_score},
            ))
            if len(rows) >= limit:
                break
        return rows

    def status(self) -> dict:
        try:
            collections = self.client().get_collections()
            return {
                "configured": True,
                "collections": [c.name for c in collections.collections],
                "collection": self._collection(),
                "embedding_backend": self._setting("rag_embedding_backend", "fastembed"),
                "dense_model": self._setting(
                    "rag_dense_model", "sentence-transformers/all-MiniLM-L6-v2"
                ),
                "dense_dims": self._dims(),
                "hybrid_enabled": self._hybrid_wanted(None),
                "reranker_model": self._reranker_model(),
            }
        except Exception as exc:
            return {"configured": False, "error": redact_secrets(str(exc))}

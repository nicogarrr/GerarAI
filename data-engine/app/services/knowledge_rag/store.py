"""Coleccion Qdrant del conocimiento: hijos con vector denso + sparse BM25."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.services.hybrid_retrieval import SparseEmbedding

DENSE_NAME = "dense"
SPARSE_NAME = "bm25"


@dataclass(frozen=True)
class SearchFilters:
    """Filtros de consulta. ``corpus`` por defecto = solo conocimiento atemporal.

    Los datos financieros fechados no se mezclan con cartas/libros salvo que se
    pidan expresamente (``corpus="any"`` o ``"dated"``).

    Frontera de tenant: por defecto solo se buscan puntos del ``tenant_id`` de la
    consulta. ``include_public=True`` permite ademas el corpus publico compartido
    (``public_shared=True``) de cualquier tenant; ``public_only=True`` busca solo
    ese corpus. ``include_public`` y ``public_only`` son excluyentes.
    """

    corpus: str = "evergreen"  # evergreen | dated | any
    authors: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    doc_types: tuple[str, ...] = ()
    source_ids: tuple[int, ...] = ()
    published_from: date | None = None
    published_to: date | None = None
    as_of_from: date | None = None
    as_of_to: date | None = None
    tickers: tuple[str, ...] = ()
    ticker: str | None = None
    entity_kinds: tuple[str, ...] = ()
    entity_kind: str | None = None
    # None: resultados actuales y no versionados; bool: seleccion explícita.
    is_latest: bool | None = None
    include_public: bool = False
    public_only: bool = False
    private_only: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def build_filter(tenant_id: int | None, filters: SearchFilters):
    from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue, Range

    if sum((filters.include_public, filters.public_only, filters.private_only)) > 1:
        raise ValueError("knowledge visibility filters are mutually exclusive")
    if tenant_id is None:
        if not (filters.public_only or filters.include_public):
            raise ValueError("tenant_id required unless the search opts into public sources")
    elif type(tenant_id) is not int or tenant_id <= 0:
        raise ValueError("tenant_id must be a positive integer")
    must: Any = []
    should: Any = []
    public_condition = FieldCondition(key="public_shared", match=MatchValue(value=True))
    if filters.public_only:
        must.append(public_condition)
    elif tenant_id is not None:
        tenant_condition = FieldCondition(
            key="tenant_id", match=MatchValue(value=tenant_id)
        )
        if filters.include_public:
            # Qdrant combina ``must`` con AND y ``should`` con OR: el punto es
            # del tenant o esta marcado como publico compartido.
            should.extend([tenant_condition, public_condition])
        else:
            must.append(tenant_condition)
    elif filters.include_public:
        # Sin tenant no hay rama privada que preservar: solo corpus publico.
        must.append(public_condition)
    if filters.corpus not in ("evergreen", "dated", "any"):
        raise ValueError("corpus must be evergreen, dated or any")
    if filters.corpus != "any":
        must.append(FieldCondition(key="corpus", match=MatchValue(value=filters.corpus)))
    if filters.authors:
        must.append(
            FieldCondition(key="author_key", match=MatchAny(any=[a.strip().lower() for a in filters.authors]))
        )
    if filters.languages:
        must.append(FieldCondition(key="language", match=MatchAny(any=list(filters.languages))))
    if filters.doc_types:
        must.append(FieldCondition(key="doc_type", match=MatchAny(any=list(filters.doc_types))))
    if filters.source_ids:
        must.append(FieldCondition(key="source_id", match=MatchAny(any=list(filters.source_ids))))
    if filters.published_from or filters.published_to:
        must.append(
            FieldCondition(
                key="published_ord",
                range=Range(
                    gte=filters.published_from.toordinal() if filters.published_from else None,
                    lte=filters.published_to.toordinal() if filters.published_to else None,
                ),
            )
        )
    if filters.as_of_from or filters.as_of_to:
        must.append(
            FieldCondition(
                key="as_of_ord",
                range=Range(
                    gte=filters.as_of_from.toordinal() if filters.as_of_from else None,
                    lte=filters.as_of_to.toordinal() if filters.as_of_to else None,
                ),
            )
        )
    ticker_values = list(
        dict.fromkeys(
            t.strip().upper()
            for t in (*filters.tickers, *([filters.ticker] if filters.ticker else []))
            if t and t.strip()
        )
    )
    if ticker_values:
        must.append(FieldCondition(key="ticker", match=MatchAny(any=ticker_values)))
    entity_kind_values = list(
        dict.fromkeys(
            k.strip()
            for k in (*filters.entity_kinds, *([filters.entity_kind] if filters.entity_kind else []))
            if k and k.strip()
        )
    )
    if entity_kind_values:
        must.append(FieldCondition(key="entity_kind", match=MatchAny(any=entity_kind_values)))
    if filters.is_latest is not None:
        must.append(FieldCondition(key="is_latest", match=MatchValue(value=filters.is_latest)))
    excluded = [public_condition] if filters.private_only else []
    if filters.is_latest is None:
        # Los documentos sin versión tienen null o no traen el campo. Solo se
        # excluyen los que la ingesta marcó explícitamente como sustituidos.
        excluded.append(FieldCondition(key="is_latest", match=MatchValue(value=False)))
    return Filter(must=must, should=should or None, must_not=excluded or None)


class CollectionConfigError(ValueError):
    """La coleccion existe con otra geometria: reintentar no cambia nada."""


class KnowledgeStore:
    def __init__(self, client: Any, collection: str, dims: int = 384) -> None:
        self.client = client
        self.collection = collection
        self.dims = dims

    def ensure_collection(self) -> None:
        from qdrant_client.models import (
            Distance,
            Modifier,
            PayloadSchemaType,
            SparseVectorParams,
            VectorParams,
        )

        existing = {c.name for c in self.client.get_collections().collections}
        if self.collection in existing:
            size = self.client.get_collection(self.collection).config.params.vectors[DENSE_NAME].size
            if size != self.dims:
                raise CollectionConfigError(
                    f"la coleccion {self.collection!r} existe con {size} dims y la configuracion "
                    f"pide {self.dims}: apunta KNOWLEDGE_RAG_COLLECTION a una coleccion nueva "
                    f"(o vuelve al modelo anterior); mezclar geometrias corrompe la busqueda"
                )
            return
        self.client.create_collection(
            self.collection,
            vectors_config={DENSE_NAME: VectorParams(size=self.dims, distance=Distance.COSINE)},
            sparse_vectors_config={SPARSE_NAME: SparseVectorParams(modifier=Modifier.IDF)},
        )
        indexes = {
            "tenant_id": PayloadSchemaType.INTEGER,
            "source_id": PayloadSchemaType.INTEGER,
            "published_ord": PayloadSchemaType.INTEGER,
            "as_of_ord": PayloadSchemaType.INTEGER,
            "author_key": PayloadSchemaType.KEYWORD,
            "language": PayloadSchemaType.KEYWORD,
            "doc_type": PayloadSchemaType.KEYWORD,
            "corpus": PayloadSchemaType.KEYWORD,
            "public_shared": PayloadSchemaType.BOOL,
            "ticker": PayloadSchemaType.KEYWORD,
            "entity_kind": PayloadSchemaType.KEYWORD,
            "is_latest": PayloadSchemaType.BOOL,
        }
        for key, schema in indexes.items():
            self.client.create_payload_index(self.collection, field_name=key, field_schema=schema)

    def upsert(
        self,
        ids: list[str],
        dense: list[list[float]],
        sparse: list[SparseEmbedding],
        payloads: list[dict[str, Any]],
    ) -> None:
        from qdrant_client.models import PointStruct, SparseVector

        points = [
            PointStruct(
                id=pid,
                vector={
                    DENSE_NAME: d,
                    SPARSE_NAME: SparseVector(indices=s.indices, values=s.values),
                },
                payload=p,
            )
            for pid, d, s, p in zip(ids, dense, sparse, payloads, strict=True)
        ]
        self.client.upsert(self.collection, points=points, wait=True)

    def _source_filter(self, tenant_id: int | None, source_id: int):
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        must: Any = [FieldCondition(key="source_id", match=MatchValue(value=source_id))]
        if tenant_id is not None:
            must.append(FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)))
        return Filter(must=must)

    def delete_source(self, tenant_id: int | None, source_id: int) -> None:
        from qdrant_client.models import FilterSelector

        self.client.delete(
            self.collection,
            points_selector=FilterSelector(filter=self._source_filter(tenant_id, source_id)),
            wait=True,
        )

    def existing_payloads(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        """Payloads ya persistidos para esos ids (ingesta reanudable).

        Los ids de hijo son deterministas (tenant:source:sha + ordinal), asi
        que un reintento tras TimeLimitExceeded/despliegue puede saber que
        lotes ya estan en Qdrant y no re-embeberlos. Solo payload, sin
        vectores: es una lectura barata frente a re-inferir e5-large.
        """
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), 256):
            records = self.client.retrieve(
                self.collection,
                ids=ids[start : start + 256],
                with_payload=True,
                with_vectors=False,
            )
            for record in records:
                found[str(record.id)] = dict(record.payload or {})
        return found

    def prune_source(self, tenant_id: int | None, source_id: int, keep_ids: set[str]) -> int:
        """Borra los puntos de la fuente que ya no son de la version actual.

        Sustituye al ``delete_source`` inicial de la ingesta: borrar al
        principio destruia el progreso de cada intento (un documento que
        tarda mas que el TimeLimit del actor nunca terminaba: cada
        reintento re-embebia desde cero) y dejaba la fuente invisible
        durante el reindexado. Podar al final limpia los ids de versiones
        anteriores (otro sha/otro troceo) sin perder el checkpoint.
        Devuelve cuantos puntos se borraron.
        """
        stale: list[Any] = []
        offset = None
        while True:
            records, offset = self.client.scroll(
                self.collection,
                scroll_filter=self._source_filter(tenant_id, source_id),
                limit=256,
                offset=offset,
                with_payload=False,
                with_vectors=False,
            )
            stale.extend(record.id for record in records if str(record.id) not in keep_ids)
            if offset is None:
                break
        for start in range(0, len(stale), 256):
            self.client.delete(
                self.collection, points_selector=stale[start : start + 256], wait=True
            )
        return len(stale)

    def mark_not_latest(self, tenant_id: int | None, source_ids: list[int]) -> None:
        """``is_latest=False`` en los puntos de las fuentes dadas (versiones de tesis sustituidas)."""
        if not source_ids:
            return
        from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

        must: Any = [FieldCondition(key="source_id", match=MatchAny(any=list(source_ids)))]
        if tenant_id is not None:
            must.append(FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)))
        self.client.set_payload(
            self.collection, payload={"is_latest": False}, points=Filter(must=must), wait=True
        )

    def delete_tenant(self, tenant_id: int) -> int:
        """Borra todos los puntos del tenant en esta coleccion (idempotente).

        No crea la coleccion si no existe. Devuelve 1 si limpio una coleccion
        existente y 0 si no habia nada que limpiar; un fallo de Qdrant se
        propaga para que el borrado de cuenta no publique exito parcial.
        """
        from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue

        existing = {c.name for c in self.client.get_collections().collections}
        if self.collection not in existing:
            return 0
        self.client.delete(
            self.collection,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(
                            key="tenant_id", match=MatchValue(value=tenant_id)
                        )
                    ]
                )
            ),
            wait=True,
        )
        return 1

    def search_dense(self, vector: list[float], query_filter: Any, limit: int) -> list[Any]:
        return list(
            self.client.query_points(
                self.collection,
                query=vector,
                using=DENSE_NAME,
                query_filter=query_filter,
                limit=limit,
                with_payload=True,
            ).points
        )

    def search_sparse(self, vector: SparseEmbedding, query_filter: Any, limit: int) -> list[Any]:
        from qdrant_client.models import SparseVector

        return list(
            self.client.query_points(
                self.collection,
                query=SparseVector(indices=vector.indices, values=vector.values),
                using=SPARSE_NAME,
                query_filter=query_filter,
                limit=limit,
                with_payload=True,
            ).points
        )

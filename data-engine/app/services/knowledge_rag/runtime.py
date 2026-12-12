"""Cableado de dependencias desde Settings (Qdrant, embedder, contador, reranker)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import Settings, get_settings
from app.services.knowledge_rag.chunking import ChunkConfig
from app.services.knowledge_rag.embedding import LocalEmbedder
from app.services.knowledge_rag.extract import extract_file
from app.services.knowledge_rag.ingest import Extractor
from app.services.knowledge_rag.store import KnowledgeStore

if TYPE_CHECKING:
    # Solo tipos: el import real de rerank es perezoso. rerank importa
    # llama_index.core (~0,5 s medido en laboratorio) y lo pagaba el arranque
    # del API (routes.knowledge_rag -> runtime) y de CADA worker dramatiq
    # (knowledge_rag_actors -> runtime) aunque el reranker solo se construye
    # al consultar la biblioteca con reranker configurado.
    from app.services.knowledge_rag.rerank import FastembedReranker, RerankPostprocessor
from app.services.knowledge_rag.tokens import TokenCounter, wordpiece_counter


class KnowledgeRagDisabled(RuntimeError):
    pass


def require_enabled(settings: Settings | None = None) -> Settings:
    s = settings or get_settings()
    if not s.knowledge_rag_enabled:
        raise KnowledgeRagDisabled("knowledge RAG is disabled (KNOWLEDGE_RAG_ENABLED=false)")
    return s


def chunk_config(s: Settings) -> ChunkConfig:
    return ChunkConfig(
        child_max_tokens=s.knowledge_rag_child_max_tokens,
        child_overlap_tokens=s.knowledge_rag_child_overlap_tokens,
        parent_max_tokens=s.knowledge_rag_parent_max_tokens,
    )


@lru_cache(maxsize=4)
def _qdrant_client(url: str):
    """Cached Qdrant client to enable connection pooling."""
    from qdrant_client import QdrantClient

    return QdrantClient(url=url)


def make_store(s: Settings) -> KnowledgeStore:
    return KnowledgeStore(
        _qdrant_client(s.qdrant_url), s.knowledge_rag_collection, dims=s.knowledge_rag_dense_dims
    )


def make_embedder(s: Settings) -> LocalEmbedder:
    return LocalEmbedder(s.knowledge_rag_dense_model, s.rag_sparse_model, dims=s.knowledge_rag_dense_dims)


@lru_cache(maxsize=2)
def make_counter(model: str) -> TokenCounter:
    return wordpiece_counter(model)


def make_extractor(s: Settings) -> Extractor:
    def run(path: Path):
        return extract_file(
            path, ocr=s.knowledge_rag_docling_ocr, table_mode=s.knowledge_rag_docling_table_mode
        )

    return run


def make_postprocessors(s: Settings, top_n: int) -> list[RerankPostprocessor]:
    if not s.knowledge_rag_reranker_model:
        return []
    from app.services.knowledge_rag.rerank import RerankPostprocessor

    return [
        RerankPostprocessor(
            reranker=_reranker(
                s.knowledge_rag_reranker_model,
                int(getattr(s, "knowledge_rag_rerank_passage_chars", 0) or 0),
            ),
            top_n=top_n,
            pool=int(getattr(s, "knowledge_rag_rerank_pool", 0) or 0),
        )
    ]


def effective_min_rerank_score(s: Settings) -> tuple[float | None, str | None]:
    """Umbral de rerank efectivo (misma regla que POST /query, #7887, y la eval).

    Un umbral sin modelo de reranker rechazaria TODOS los candidatos, porque
    sin modelo make_postprocessors no anade el reranker y ningun nodo recibe
    rerank_score (meets_rerank_threshold(None, x) es False). En produccion el
    compose fija KNOWLEDGE_RAG_MIN_RERANK_SCORE=-0.0 con
    KNOWLEDGE_RAG_RERANKER_MODEL vacio: sin esta guarda, la pata v2 del
    cerebro abstendria siempre. Se salta el gate y se avisa con la nota; el
    umbral solo aplica cuando hay reranker.
    """
    threshold = getattr(s, "knowledge_rag_min_rerank_score", None)
    if threshold is not None and not s.knowledge_rag_reranker_model:
        return None, (
            "rerank threshold skipped: no reranker model configured "
            f"(knowledge_rag_min_rerank_score={threshold})"
        )
    return threshold, None


@lru_cache(maxsize=2)
def _reranker(model: str, passage_chars: int = 0) -> FastembedReranker:
    from app.services.knowledge_rag.rerank import FastembedReranker

    return FastembedReranker(model, passage_chars=passage_chars)


# Limite por entrega del actor de ingesta (ms). Unica fuente: el actor lo usa
# como time_limit y la API deriva de el cuando una fuente en ``processing`` se
# considera abandonada (2 x este limite).
INGEST_TIME_LIMIT_MS = 3_600_000

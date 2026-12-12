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


class KnowledgeSearchUnavailable(RuntimeError):
    """La busqueda v2 no puede correr en este proceso sin arriesgarlo (A19).

    No es un fallo del indice: es capacidad local (memoria del cgroup). El
    llamante degrada con nota honesta en vez de cargar e5-large + reranker
    y morir por OOM llevandose el proceso entero (en el backend, la API).
    """


# Los modelos ya estan cargados en ESTE proceso: el margen del cgroup ya lo
# consumen ellos y re-exigirlo bloquearia busquedas que ya caben.
_models_warm = False


def mark_models_warm() -> None:
    global _models_warm
    _models_warm = True


def cgroup_headroom_bytes() -> int | None:
    """Bytes libres hasta el limite de memoria del cgroup, o None.

    None = sin limite conocido (fuera de contenedor, cgroup v1 ilegible o
    limite "max"): sin dato no se bloquea nada.
    """
    for max_path, cur_path in (
        ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
        (
            "/sys/fs/cgroup/memory/memory.limit_in_bytes",
            "/sys/fs/cgroup/memory/memory.usage_in_bytes",
        ),
    ):
        try:
            raw_max = Path(max_path).read_text().strip()
            if raw_max == "max":
                return None
            limit = int(raw_max)
            current = int(Path(cur_path).read_text().strip())
        except (OSError, ValueError):
            continue
        # cgroup v1 sin limite reporta un entero astronomico.
        if limit > 1 << 60:
            return None
        return max(0, limit - current)
    return None


def ensure_search_capacity(s: Settings) -> None:
    """Exige margen de memoria antes de cargar los modelos v2 (A19).

    Medido en prod (2026-12-12): una busqueda v2 con la config evaluada
    (pool 32 + pasaje 1024) sube el anon del contenedor ~2,9 GiB. El
    backend tiene cap de 2,5 GiB con ~0,77 GiB ocupados: la primera
    pregunta de doctrina cargaria los modelos ahi y el OOM mataria la API
    entera, no solo la busqueda. Sin margen se lanza
    ``KnowledgeSearchUnavailable`` y el llamante degrada (legacy/lexico en
    el chat, 503 honesto en /query) hasta que ops suba el limite del
    contenedor o mueva la busqueda al worker-knowledge (4 GiB).
    """
    if _models_warm:
        return
    min_gb = float(getattr(s, "knowledge_rag_min_headroom_gb", 0.0) or 0.0)
    if min_gb <= 0:
        return
    headroom = cgroup_headroom_bytes()
    if headroom is None:
        return
    if headroom < min_gb * (1 << 30):
        raise KnowledgeSearchUnavailable(
            "knowledge_rag_v2 omitido: sin margen de memoria en este proceso "
            f"({headroom / (1 << 30):.2f} GiB libres en el cgroup < {min_gb:.1f} GiB "
            "exigidos para cargar e5-large + reranker sin OOM); responde el "
            "camino legacy hasta subir el limite del contenedor o mover la "
            "busqueda al worker"
        )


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

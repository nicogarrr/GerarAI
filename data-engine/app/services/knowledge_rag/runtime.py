"""Cableado de dependencias desde Settings (Qdrant, embedder, contador, reranker)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from functools import lru_cache
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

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


# Single-flight COMPARTIDO de la busqueda v2 (A20): el chat (frontera
# unificada) y POST /query corren en el mismo proceso backend; con un lock
# por camino, una pregunta de doctrina y un /query simultaneos apilaban dos
# reranks (OOM/latencia doble). Un solo lock para todo el proceso.
SEARCH_LOCK = threading.Lock()

_T = TypeVar("_T")


def run_search_bounded(run: Callable[[], _T], *, timeout_s: float) -> _T:
    """Busqueda v2 en un hilo con deadline y single-flight (A19/A20).

    Al vencer el deadline el hilo sigue hasta terminar (ONNX no se puede
    matar) pero el single-flight impide apilar otra busqueda encima; el
    llamante degrada (chat: legacy con nota; /query: 503 honesto).
    """
    if not SEARCH_LOCK.acquire(blocking=False):
        raise KnowledgeSearchUnavailable(
            "knowledge_rag_v2 omitido: ya hay una busqueda v2 en curso en "
            "este proceso (single-flight); responde el camino legacy"
        )
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="knowledge-v2")

    def _guarded():
        try:
            return run()
        finally:
            SEARCH_LOCK.release()

    future = executor.submit(_guarded)
    executor.shutdown(wait=False)
    try:
        return future.result(timeout=timeout_s)
    except FuturesTimeoutError as exc:
        raise KnowledgeSearchUnavailable(
            f"knowledge_rag_v2 omitido: la busqueda supero el deadline de "
            f"{timeout_s:.0f} s de la pata v2 (sigue en segundo plano sin "
            "apilar otra); responde el camino legacy"
        ) from exc


def models_loaded(s: Settings) -> bool:
    """True solo si los modelos v2 estan REALMENTE cargados en este proceso.

    A20: ``mark_models_warm`` se llamaba en un ``finally`` tras cualquier
    intento, tambien si la busqueda fallaba ANTES de cargar nada (Qdrant
    caido, pesos ausentes): la guarda de memoria quedaba desactivada para
    siempre y la siguiente busqueda cargaba e5-large + reranker sin exigir
    margen (el OOM que la guarda existe para evitar). Se comprueba la cache
    real: denso en ``hybrid_retrieval._MODEL_CACHE`` y encoder del reranker
    construido (si hay reranker configurado).
    """
    try:
        from app.services.hybrid_retrieval import _MODEL_CACHE

        dense_loaded = any(
            kind == "dense" and model == s.knowledge_rag_dense_model
            for kind, _cls, model in _MODEL_CACHE
        )
    except Exception:  # noqa: BLE001 - sin dato, no se marca caliente
        return False
    if not dense_loaded:
        return False
    if s.knowledge_rag_reranker_model:
        # El objeto FastembedReranker existe desde make_postprocessors, pero
        # el encoder ONNX solo se construye en el primer score().
        return _reranker_encoder_loaded(s)
    return True


def _reranker_encoder_loaded(s: Settings) -> bool:
    passage_chars = int(getattr(s, "knowledge_rag_rerank_passage_chars", 0) or 0)
    # _reranker es lru_cache: llamarlo devuelve la instancia cacheada si ya
    # existia; si no existia la crea (barato: el encoder es perezoso) y su
    # _encoder sera None, que es justo lo que se quiere detectar.
    instance = _reranker(s.knowledge_rag_reranker_model, passage_chars)
    return getattr(instance, "_encoder", None) is not None


def mark_models_warm_if_loaded(s: Settings) -> bool:
    """Marca caliente solo con los modelos cargados de verdad (ver arriba)."""
    if models_loaded(s):
        mark_models_warm()
        return True
    return False


def search_capacity_status(s: Settings) -> dict:
    """Capacidad de busqueda v2 EN ESTE proceso, para /status (A20).

    Sin esto /status decia enabled+gate activo mientras la guarda de
    memoria omitia la pata v2 en cada pregunta del backend (verificado en
    prod 2026-12-12: 1,67 GiB libres < 2,4 exigidos): estado verde y
    busqueda imposible a la vez. El checklist del domingo necesita este
    numero, no solo el flag.
    """
    headroom = cgroup_headroom_bytes()
    min_gb = float(getattr(s, "knowledge_rag_min_headroom_gb", 0.0) or 0.0)
    available = _models_warm or min_gb <= 0 or headroom is None or headroom >= min_gb * (1 << 30)
    return {
        "search_timeout_s": float(getattr(s, "knowledge_rag_search_timeout_s", 20.0) or 20.0),
        "min_headroom_gb": min_gb,
        "headroom_gib": round(headroom / (1 << 30), 3) if headroom is not None else None,
        "models_warm": _models_warm,
        "search_available_in_this_process": bool(available),
    }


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
    if not (getattr(s, "knowledge_rag_reranker_model", "") or "").strip():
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
    if threshold is not None and not (getattr(s, "knowledge_rag_reranker_model", "") or "").strip():
        return None, (
            "rerank threshold skipped: no reranker model configured "
            f"(knowledge_rag_min_rerank_score={threshold})"
        )
    return threshold, None


class KnowledgeRelevanceUnavailable(KnowledgeSearchUnavailable):
    """La búsqueda no tiene ninguna puerta de relevancia activa."""


def relevance_thresholds(s: Settings) -> tuple[float | None, float | None, str | None]:
    from app.services.knowledge_rag.retrieval import DEFAULT_MIN_DENSE_SCORE

    dense = float(getattr(s, "knowledge_rag_min_dense_score", DEFAULT_MIN_DENSE_SCORE))
    rerank, note = effective_min_rerank_score(s)
    if rerank is not None and not isfinite(rerank):
        rerank, note = None, "rerank threshold skipped: score must be finite"
    return (dense if isfinite(dense) and dense > 0 else None), rerank, note


def require_relevance_thresholds(s: Settings) -> tuple[float, float | None, str | None]:
    dense, rerank, note = relevance_thresholds(s)
    if dense is None and rerank is None:
        raise KnowledgeRelevanceUnavailable("Knowledge RAG search unavailable: no active relevance gate")
    return dense or 0.0, rerank, note


@lru_cache(maxsize=2)
def _reranker(model: str, passage_chars: int = 0) -> FastembedReranker:
    from app.services.knowledge_rag.rerank import FastembedReranker

    return FastembedReranker(model, passage_chars=passage_chars)


# Limite por entrega del actor de ingesta (ms). Unica fuente: el actor lo usa
# como time_limit y la API deriva de el cuando una fuente en ``processing`` se
# considera abandonada (2 x este limite).
INGEST_TIME_LIMIT_MS = 3_600_000

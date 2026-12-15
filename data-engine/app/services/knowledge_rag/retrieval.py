"""Consulta: denso + sparse -> RRF -> (reranker) -> padres -> citas verificadas."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from math import isfinite
from typing import TYPE_CHECKING, Any

from app.services.hybrid_retrieval import FusedHit, RankedId, rrf_fuse
from app.services.knowledge_rag.citations import Citation, format_context, verify_citation
from app.services.knowledge_rag.embedding import Embedder
from app.services.knowledge_rag.store import KnowledgeStore, SearchFilters, build_filter

if TYPE_CHECKING:
    # Solo tipos: llama_index.core cuesta ~0,5 s medido en laboratorio y lo
    # pagaba el arranque del API (routes.knowledge_rag -> retrieval); el
    # import real va dentro de search_knowledge, la unica funcion que lo usa.
    from llama_index.core.postprocessor.types import BaseNodePostprocessor

# parent_id -> (texto del padre, sha256 del padre)
ParentResolver = Callable[[Sequence[str]], dict[str, tuple[str, str]]]

DEFAULT_MIN_DENSE_SCORE = 0.12

logger = logging.getLogger(__name__)


@dataclass
class SearchResult:
    query: str
    citations: list[Citation]
    context: str
    dropped_unverified: int = 0
    candidates: int = 0
    notes: list[str] = field(default_factory=list)
    # Variantes de la consulta usadas ademas de la original (p. ej. la
    # traduccion ES->EN de query_translation). Vacio = solo la original.
    query_variants: list[str] = field(default_factory=list)


def _fuse_query_variants(per_query: list[list[FusedHit]], *, k: int) -> list[FusedHit]:
    """Una variante: la fusion denso+sparse tal cual. Varias (original +
    traduccion): RRF de segundo nivel sobre los rankings por variante, misma
    formula 1/(k+rank). La trazabilidad denso/sparse la conserva la primera
    variante que aporto el id (la original va primero).
    """
    if len(per_query) == 1:
        return per_query[0]
    combined: dict[str, FusedHit] = {}
    for ranking in per_query:
        for rank, hit in enumerate(ranking, start=1):
            entry = combined.setdefault(hit.point_id, FusedHit(point_id=hit.point_id, fused_score=0.0))
            entry.fused_score += 1.0 / (k + rank)
            if hit.dense_score is not None and (
                entry.dense_score is None or hit.dense_score > entry.dense_score
            ):
                entry.dense_rank, entry.dense_score = hit.dense_rank, hit.dense_score
            if hit.sparse_score is not None and (
                entry.sparse_score is None or hit.sparse_score > entry.sparse_score
            ):
                entry.sparse_rank, entry.sparse_score = hit.sparse_rank, hit.sparse_score
    return sorted(combined.values(), key=lambda h: (-h.fused_score, h.point_id))


def _overlaps(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["parent_id"] != b["parent_id"]:
        return False
    lo = max(a["char_start"], b["char_start"])
    hi = min(a["char_end"], b["char_end"])
    shorter = min(a["char_end"] - a["char_start"], b["char_end"] - b["char_start"]) or 1
    return (hi - lo) / shorter > 0.5


def meets_rerank_threshold(score: Any, minimum: float | None) -> bool:
    """A configured floor requires a finite score; no floor keeps the optional reranker."""
    if minimum is None:
        return True
    if score is None or isinstance(score, bool):
        return False
    try:
        numeric = float(score)
    except (TypeError, ValueError, OverflowError):
        return False
    return isfinite(numeric) and numeric >= minimum


def _passes_relevance_gate(
    node: Any,
    *,
    min_dense_score: float,
    min_rerank_score: float | None,
    dense_available: bool = True,
) -> bool:
    meta = node.node.metadata
    # Sin pata densa (degradada: puerta saturada/modelo caido) el suelo
    # denso no puede aplicarse: todos los hits sparse-only llevan
    # dense_score None y la biblioteca devolveria cero resultados pese a
    # tener BM25 sano. Con la pata densa viva se mantiene el suelo tal
    # cual (un hit solo-sparse no entro en candidatos densos).
    if min_dense_score > 0.0 and dense_available:
        dense = meta.get("dense_score")
        if dense is None or float(dense) < min_dense_score:
            return False
    return meets_rerank_threshold(meta.get("rerank_score"), min_rerank_score)


def search_knowledge(
    query: str,
    *,
    tenant_id: int | None,
    store: KnowledgeStore,
    embedder: Embedder,
    resolve_parents: ParentResolver,
    filters: SearchFilters | None = None,
    top_k: int = 6,
    candidates: int = 40,
    postprocessors: Sequence[BaseNodePostprocessor] = (),
    rrf_k: int = 60,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0,
    query_variants: Sequence[str] = (),
    min_dense_score: float = DEFAULT_MIN_DENSE_SCORE,
    min_rerank_score: float | None = None,
) -> SearchResult:
    if not query.strip():
        raise ValueError("query is empty")
    # CBR-05 fail-closed: sin gate efectivo (umbral denso <= 0 y sin umbral
    # de rerank) no se devuelven citas literales pero irrelevantes con
    # abstain=false; se abstiene con nota visible.
    if min_dense_score <= 0.0 and min_rerank_score is None:
        return SearchResult(
            query=query,
            citations=[],
            context="",
            notes=["relevance_gate_missing: no dense/rerank threshold configured; answer must abstain"],
        )
    # Original + variantes (p. ej. traduccion ES->EN), deduplicadas: cada una
    # busca en denso y sparse y los rankings se fusionan (ver _fuse_query_variants).
    queries = [query]
    for variant in query_variants:
        v = " ".join(variant.split())
        if v and v.casefold() not in {q.casefold() for q in queries}:
            queries.append(v)
    flt = build_filter(tenant_id, filters or SearchFilters())
    payloads: dict[str, dict] = {}
    per_query: list[list[FusedHit]] = []
    leg_notes: list[str] = []
    dense_available = True
    for q in queries:
        # Degradacion por pata: que el denso este saturado/caido no tumba
        # la biblioteca entera si BM25 responde, y viceversa. Solo si
        # caen las dos se propaga el primer error (sin resultados que
        # fingir). La nota viaja en SearchResult.notes.
        dense_hits: list = []
        sparse_hits: list = []
        leg_errors: list[Exception] = []
        try:
            dense_hits = store.search_dense(embedder.dense_query(q), flt, candidates)
        except Exception as exc:  # noqa: BLE001 - degradar a sparse-only
            dense_available = False
            leg_errors.append(exc)
            leg_notes.append(f"dense_unavailable:{type(exc).__name__}")
            logger.warning(
                "knowledge dense leg unavailable (%s: %s); sparse-only",
                type(exc).__name__,
                exc,
            )
        try:
            sparse_hits = store.search_sparse(embedder.sparse_query(q), flt, candidates)
        except Exception as exc:  # noqa: BLE001 - degradar a dense-only
            leg_errors.append(exc)
            leg_notes.append(f"sparse_unavailable:{type(exc).__name__}")
            logger.warning(
                "knowledge sparse leg unavailable (%s: %s); dense-only",
                type(exc).__name__,
                exc,
            )
        if len(leg_errors) == 2:
            raise leg_errors[0]
        payloads.update({str(h.id): dict(h.payload or {}) for h in [*dense_hits, *sparse_hits]})
        per_query.append(
            rrf_fuse(
                [RankedId(str(h.id), float(h.score)) for h in dense_hits],
                [RankedId(str(h.id), float(h.score)) for h in sparse_hits],
                k=rrf_k,
                dense_weight=dense_weight,
                sparse_weight=sparse_weight,
            )
        )
    fused = _fuse_query_variants(per_query, k=rrf_k)
    # Import perezoso (ver el bloque TYPE_CHECKING de cabecera): solo la
    # búsqueda real necesita los tipos nodo de llama_index.
    from llama_index.core.schema import (
        NodeRelationship,
        NodeWithScore,
        QueryBundle,
        RelatedNodeInfo,
        TextNode,
    )

    nodes: list[NodeWithScore] = []
    for hit in fused[:candidates]:
        p = payloads[hit.point_id]
        node = TextNode(
            id_=hit.point_id,
            text=p["text"],
            metadata={**p, "dense_score": hit.dense_score, "sparse_score": hit.sparse_score},
            relationships={NodeRelationship.PARENT: RelatedNodeInfo(node_id=p["parent_id"])},
            excluded_embed_metadata_keys=list(p),
            excluded_llm_metadata_keys=list(p),
        )
        nodes.append(NodeWithScore(node=node, score=hit.fused_score))
    bundle = QueryBundle(
        query_str=query,
        custom_embedding_strs=queries if len(queries) > 1 else None,
    )
    for post in postprocessors:
        nodes = post.postprocess_nodes(nodes, bundle)
    candidates_count = len(nodes)
    if nodes and (min_dense_score > 0.0 or min_rerank_score is not None):
        nodes = [
            n
            for n in nodes
            if _passes_relevance_gate(
                n,
                min_dense_score=min_dense_score,
                min_rerank_score=min_rerank_score,
                dense_available=dense_available,
            )
        ]
    gated_all = bool(candidates_count and not nodes)

    # Seleccion con relleno: si un padre no se resuelve o la cita no verifica,
    # se descarta y se sigue con el siguiente candidato hasta tener top_k citas
    # verificadas (antes se cortaba en top_k ANTES de verificar y salian menos
    # fuentes). Los padres se resuelven por lotes; en el caso normal es una
    # sola llamada con los mismos ids que antes.
    parents: dict[str, tuple[str, str]] = {}
    requested: set[str] = set()
    accepted: list[NodeWithScore] = []
    verified: list[tuple[NodeWithScore, tuple[str, str], Any]] = []
    citations: list[Citation] = []
    dropped = 0
    remaining = list(nodes)
    while remaining and len(verified) < top_k:
        batch: list[NodeWithScore] = []
        rest: list[NodeWithScore] = []
        for n in remaining:
            if len(verified) + len(batch) >= top_k:
                rest.append(n)
                continue
            if any(_overlaps(n.node.metadata, c.node.metadata) for c in accepted):
                continue
            if any(_overlaps(n.node.metadata, c.node.metadata) for c in batch):
                # Puede servir si el que solapa no llega a verificarse.
                rest.append(n)
                continue
            batch.append(n)
        remaining = rest
        if not batch:
            break
        missing = sorted(
            {n.node.metadata["parent_id"] for n in batch} - requested
        )
        if missing:
            requested.update(missing)
            parents.update(resolve_parents(missing))
        for n in batch:
            m = n.node.metadata
            parent = parents.get(m["parent_id"])
            if parent is None:
                dropped += 1
                continue
            parent_text, parent_hash = parent
            result = verify_citation(
                quote=n.node.get_content(),
                parent_text=parent_text,
                char_start=m["char_start"],
                char_end=m["char_end"],
                text_sha256=m["text_sha256"],
                parent_text_sha256=parent_hash,
            )
            if not result.ok:
                dropped += 1
                continue
            accepted.append(n)
            verified.append((n, parent, result))

    for n, (parent_text, _parent_hash), result in verified:
        m = n.node.metadata
        citations.append(
            Citation(
                number=len(citations) + 1,
                chunk_id=n.node.node_id,
                quote=n.node.get_content(),
                context=parent_text,
                parent_id=m["parent_id"],
                source_id=m["source_id"],
                source_sha256=m["source_sha256"],
                title=m["title"],
                author=m.get("author"),
                source_uri=m["source_uri"],
                language=m["language"],
                doc_type=m["doc_type"],
                corpus=m["corpus"],
                rights=m["rights"],
                published_date=m.get("published_date"),
                as_of=m.get("as_of"),
                section_path=list(m.get("section_path") or []),
                page_start=m.get("page_start"),
                page_end=m.get("page_end"),
                bboxes=list(m.get("bboxes") or []),
                char_start=m["char_start"],
                char_end=m["char_end"],
                text_sha256=m["text_sha256"],
                scores={
                    "rrf": m.get("rrf_score", n.score),
                    "dense": m.get("dense_score"),
                    "sparse": m.get("sparse_score"),
                    "rerank": m.get("rerank_score"),
                },
                verified=True,
                verification=result.checks,
            )
        )
    if citations:
        notes = []
    elif gated_all:
        notes = ["no relevant passages above threshold: answer must abstain"]
    else:
        notes = ["no verified passages: answer must abstain"]
    from app.services.retrieval_diagnostics import log_v2_selection

    if citations:
        selection = "selected"
    elif gated_all:
        selection = "gate_rejected_all"
    elif not candidates_count:
        selection = "no_candidates"
    else:
        selection = "no_verified_passages"
    log_v2_selection(selection, candidates_count)
    return SearchResult(
        query=query,
        citations=citations,
        context=format_context(citations),
        dropped_unverified=dropped,
        candidates=candidates_count,
        notes=[*leg_notes, *notes],
        query_variants=queries[1:],
    )

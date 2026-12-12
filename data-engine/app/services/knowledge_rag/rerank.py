"""Hook de reranker CPU pequeno (opcional) como postprocesador de LlamaIndex."""

from __future__ import annotations

from typing import Any, Protocol

from llama_index.core.postprocessor.types import BaseNodePostprocessor
from llama_index.core.schema import NodeWithScore, QueryBundle
from pydantic import ConfigDict


class Reranker(Protocol):
    # Cuerpo de Protocol: nunca se ejecuta, solo define la firma (no medible).
    def score(self, query: str, passages: list[str]) -> list[float]: ...  # pragma: no cover


# Pasajes por llamada al cross-encoder. Con candidates=100 y chunks legacy
# de hasta ~2.500 caracteres, un solo batch de 100 dispara las activaciones
# ONNX: medido en la VM (2026-12-12, eval de doctrina A18) el proceso murio
# por OOM en el cgroup de 4 GiB de worker-knowledge con e5-large co-residente
# (RSS 3,84 GiB troceado). El score de un par (query, pasaje) no depende del
# resto del batch, asi que trocear no cambia el ranking, solo acota el pico.
RERANK_BATCH_SIZE = 8


class FastembedReranker:
    """Cross-encoder ONNX via fastembed. ``Xenova/ms-marco-MiniLM-L-6-v2`` (~80 MB,
    Apache-2.0) es SOLO ingles; para espanol hace falta un multilingue
    (p. ej. ``BAAI/bge-reranker-v2-m3-int8``, ~570 MB: ver docs/knowledge-rag.md).
    """

    def __init__(
        self,
        model: str = "Xenova/ms-marco-MiniLM-L-6-v2",
        batch_size: int = RERANK_BATCH_SIZE,
    ) -> None:
        self.model = model
        self.batch_size = max(1, batch_size)
        self._encoder: Any = None

    def score(self, query: str, passages: list[str]) -> list[float]:
        if self._encoder is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._encoder = TextCrossEncoder(self.model)
        scores: list[float] = []
        for start in range(0, len(passages), self.batch_size):
            chunk = passages[start : start + self.batch_size]
            scores.extend(float(s) for s in self._encoder.rerank(query, chunk))
        return scores


class RerankPostprocessor(BaseNodePostprocessor):
    """Reordena nodos por el score del reranker; conserva el score RRF en metadata."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    reranker: Any
    top_n: int = 10
    query_variants: tuple[str, ...] = ()

    @classmethod
    def class_name(cls) -> str:
        return "KnowledgeRerankPostprocessor"

    def _postprocess_nodes(
        self, nodes: list[NodeWithScore], query_bundle: QueryBundle | None = None
    ) -> list[NodeWithScore]:
        if not nodes or query_bundle is None:
            return nodes
        queries: list[str] = []
        seen_q: set[str] = set()
        for raw_q in (
            query_bundle.query_str,
            *(query_bundle.custom_embedding_strs or ()),
            *self.query_variants,
        ):
            q = " ".join((raw_q or "").split())
            if q and q.casefold() not in seen_q:
                seen_q.add(q.casefold())
                queries.append(q)
        if not queries:
            return nodes
        passages = [n.node.get_content() for n in nodes]
        all_scores: list[list[float]] = []
        for q in queries:
            q_scores = [float(s) for s in self.reranker.score(q, passages)]
            if len(q_scores) != len(nodes):
                raise ValueError(
                    f"reranker returned {len(q_scores)} scores for {len(nodes)} nodes"
                )
            all_scores.append(q_scores)
        scores = [
            max(q_scores[idx] for q_scores in all_scores) for idx in range(len(nodes))
        ]
        out: list[NodeWithScore] = []
        for node, score in zip(nodes, scores, strict=True):
            node.node.metadata["rrf_score"] = node.score
            node.node.metadata["rerank_score"] = float(score)
            out.append(NodeWithScore(node=node.node, score=float(score)))
        out.sort(key=lambda n: (-(n.score or 0.0), n.node.node_id))
        return out[: self.top_n]

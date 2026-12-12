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
        passage_chars: int = 0,
    ) -> None:
        self.model = model
        self.batch_size = max(1, batch_size)
        # 0 = pasaje completo. Los chunks legacy directos miden ~1.900
        # caracteres de media: truncar acota el coste del cross-encoder
        # (A18: rerankear 100 pasajes completos tardaba minutos en la VM).
        self.passage_chars = max(0, passage_chars)
        self._encoder: Any = None

    def score(self, query: str, passages: list[str]) -> list[float]:
        if self._encoder is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._encoder = TextCrossEncoder(self.model)
        # Truncar antes de trocear: el pico ONNX queda acotado por
        # batch_size x passage_chars (union #8144 + #8150, ronda 9).
        if self.passage_chars:
            passages = [p[: self.passage_chars] for p in passages]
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
    # Solo los primeros `pool` candidatos RRF llegan al cross-encoder
    # (0 = todos). Rerankear los 100 candidatos con pasajes legacy largos
    # tardaba minutos por consulta en la VM ARM (A18); el pool acota el
    # coste a cambio de no rescatar aciertos RRF mas alla del corte.
    pool: int = 0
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
        if self.pool and len(nodes) > self.pool:
            nodes = nodes[: self.pool]
        passages = [n.node.get_content() for n in nodes]
        # UNA sola query al cross-encoder (A21): antes se rerankeaba por
        # cada variante (original ES + expansion glosario + traduccion EN)
        # y se tomaba el maximo: 2-3x el coste dominante de la busqueda
        # (medido en prod 2026-12-12 a 2 CPU: rerank 32x1024 = 38-42 s en
        # caliente; pregunta ES realista con 1 variante = 102,6 s con la VM
        # cargada, frente a deadline de pata de 20 s). Las variantes ya
        # cumplieron en la recuperacion denso+sparse+RRF, que es donde el
        # cross-lingual importa para TRAER candidatos; el reranker
        # (bge-reranker-v2-m3, multilingue) puntua con la ultima variante
        # —la traduccion completa cuando existe, que es la que search_knowledge
        # anade al final— y sin variantes con la original, como en la eval
        # golden A18 (recall@6 0,852 intacto por construccion).
        rerank_query = queries[-1]
        scores = [float(s) for s in self.reranker.score(rerank_query, passages)]
        if len(scores) != len(nodes):
            raise ValueError(
                f"reranker returned {len(scores)} scores for {len(nodes)} nodes"
            )
        out: list[NodeWithScore] = []
        for node, score in zip(nodes, scores, strict=True):
            node.node.metadata["rrf_score"] = node.score
            node.node.metadata["rerank_score"] = float(score)
            out.append(NodeWithScore(node=node.node, score=float(score)))
        out.sort(key=lambda n: (-(n.score or 0.0), n.node.node_id))
        return out[: self.top_n]

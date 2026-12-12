"""FastembedReranker (carga perezosa) y RerankPostprocessor (bordes)."""

from __future__ import annotations

import pytest
from llama_index.core.schema import NodeWithScore, QueryBundle, TextNode

from app.services.knowledge_rag.rerank import FastembedReranker, RerankPostprocessor


class _FakeCrossEncoder:
    inits = 0

    def __init__(self, model: str):
        type(self).inits += 1
        self.model = model

    def rerank(self, query: str, passages: list[str]):
        # El cross-encoder real devuelve numpy floats, no float de Python.
        import numpy as np

        return iter([np.float32(len(passages) - i) for i in range(len(passages))])


def test_fastembed_reranker_loads_encoder_once_and_returns_floats(monkeypatch):
    _FakeCrossEncoder.inits = 0
    monkeypatch.setattr(
        "fastembed.rerank.cross_encoder.TextCrossEncoder", _FakeCrossEncoder
    )
    reranker = FastembedReranker("modelo-x")
    first = reranker.score("q", ["a", "b"])
    second = reranker.score("q", ["a"])
    assert _FakeCrossEncoder.inits == 1
    assert first == [2.0, 1.0] and all(isinstance(s, float) for s in first)
    assert second == [1.0]


def test_fastembed_reranker_chunks_batches_preserving_order(monkeypatch):
    # A18: batch=100 con chunks largos OOM-mato la eval en el cgroup de
    # 4 GiB de la VM; el troceado acota el pico sin cambiar scores ni orden.
    batches: list[int] = []

    class _RecordingEncoder:
        def __init__(self, model: str):
            self.model = model

        def rerank(self, query: str, passages: list[str]):
            batches.append(len(passages))
            return iter([float(len(p)) for p in passages])

    monkeypatch.setattr(
        "fastembed.rerank.cross_encoder.TextCrossEncoder", _RecordingEncoder
    )
    reranker = FastembedReranker("modelo-x", batch_size=8)
    passages = ["x" * i for i in range(20)]
    assert reranker.score("q", passages) == [float(i) for i in range(20)]
    assert batches == [8, 8, 4]
    assert reranker.score("q", []) == []


def test_postprocessor_class_name_and_empty_inputs():
    assert RerankPostprocessor.class_name() == "KnowledgeRerankPostprocessor"
    post = RerankPostprocessor(reranker=object(), top_n=3)
    assert post._postprocess_nodes([], QueryBundle(query_str="q")) == []
    node = NodeWithScore(node=TextNode(text="hola"), score=0.5)
    out = post._postprocess_nodes([node], None)
    assert out == [node]
    assert "rerank_score" not in node.node.metadata


def test_postprocessor_orders_by_rerank_and_keeps_rrf_in_metadata():
    nodes = [
        NodeWithScore(node=TextNode(text="peor"), score=0.9),
        NodeWithScore(node=TextNode(text="mejor"), score=0.1),
    ]
    stub = type("Stub", (), {"score": lambda self, q, ps: [float(len(ps) - i) for i in range(len(ps))]})()
    post = RerankPostprocessor(reranker=stub, top_n=2)
    out = post._postprocess_nodes(nodes, QueryBundle(query_str="q"))
    assert [n.node.get_content() for n in out] == ["peor", "mejor"]
    assert out[0].node.metadata["rrf_score"] == 0.9
    assert out[0].node.metadata["rerank_score"] == 2.0
    assert out[0].score == 2.0


def _scoring_stub(scores):
    return type("Stub", (), {"score": lambda self, q, ps: list(scores)})()


def test_postprocessor_truncates_to_top_n():
    nodes = [NodeWithScore(node=TextNode(text=f"n{i}"), score=0.1 * i) for i in range(4)]
    stub = _scoring_stub([4.0, 3.0, 2.0, 1.0])
    post = RerankPostprocessor(reranker=stub, top_n=2)
    out = post._postprocess_nodes(nodes, QueryBundle(query_str="q"))
    assert len(out) == 2
    assert [n.node.get_content() for n in out] == ["n0", "n1"]


def test_postprocessor_raises_when_scores_length_differs():
    nodes = [
        NodeWithScore(node=TextNode(text="a"), score=0.1),
        NodeWithScore(node=TextNode(text="b"), score=0.2),
    ]
    stub = _scoring_stub([1.0])  # 1 score para 2 nodos
    post = RerankPostprocessor(reranker=stub, top_n=5)
    with pytest.raises(ValueError):
        post._postprocess_nodes(nodes, QueryBundle(query_str="q"))


def test_postprocessor_breaks_ties_by_node_id_deterministically():
    # Mismo score de rerank: el orden lo fija node_id, no el orden de entrada.
    nodes = [
        NodeWithScore(node=TextNode(text="segundo", id_="id-b"), score=0.9),
        NodeWithScore(node=TextNode(text="primero", id_="id-a"), score=0.8),
    ]
    stub = _scoring_stub([5.0, 5.0])
    post = RerankPostprocessor(reranker=stub, top_n=2)
    out = post._postprocess_nodes(nodes, QueryBundle(query_str="q"))
    assert [n.node.get_content() for n in out] == ["primero", "segundo"]


def test_postprocessor_pool_limits_reranked_candidates():
    # A18: solo los primeros `pool` candidatos RRF llegan al cross-encoder.
    seen: list[int] = []

    def score(q, ps):
        seen.append(len(ps))
        return [float(len(ps) - i) for i in range(len(ps))]

    stub = type("Stub", (), {"score": lambda self, q, ps: score(q, ps)})()
    nodes = [
        NodeWithScore(node=TextNode(text=f"n{i}", id_=f"id-{i}"), score=1.0 - i * 0.01)
        for i in range(10)
    ]
    post = RerankPostprocessor(reranker=stub, top_n=3, pool=4)
    out = post._postprocess_nodes(nodes, QueryBundle(query_str="q"))
    assert seen == [4]
    assert [n.node.get_content() for n in out] == ["n0", "n1", "n2"]


def test_fastembed_reranker_truncates_passages(monkeypatch):
    seen: list[list[str]] = []

    class _RecordingEncoder:
        def __init__(self, model: str):
            self.model = model

        def rerank(self, query: str, passages: list[str]):
            seen.append(list(passages))
            return iter([1.0] * len(passages))

    monkeypatch.setattr(
        "fastembed.rerank.cross_encoder.TextCrossEncoder", _RecordingEncoder
    )
    reranker = FastembedReranker("modelo-x", passage_chars=5)
    assert reranker.score("q", ["123456789", "ab"]) == [1.0, 1.0]
    assert seen == [["12345", "ab"]]


def test_postprocessor_rerankea_con_una_sola_query_la_ultima_variante():
    """A21: variantes ES+EN no multiplican el coste del cross-encoder."""
    seen_queries: list[str] = []

    def score(q, ps):
        seen_queries.append(q)
        return [1.0] * len(ps)

    stub = type("Stub", (), {"score": lambda self, q, ps: score(q, ps)})()
    nodes = [NodeWithScore(node=TextNode(text="pasaje", id_="id-0"), score=0.5)]
    post = RerankPostprocessor(reranker=stub, top_n=1)
    bundle = QueryBundle(
        query_str="margen de seguridad",
        custom_embedding_strs=["margen de seguridad", "margin of safety"],
    )
    out = post._postprocess_nodes(nodes, bundle)
    assert seen_queries == ["margin of safety"]
    assert out[0].node.metadata["rerank_score"] == 1.0

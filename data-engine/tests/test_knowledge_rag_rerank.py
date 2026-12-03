"""FastembedReranker (carga perezosa) y RerankPostprocessor (bordes)."""

from __future__ import annotations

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

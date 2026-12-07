"""Migracion e5-large del RAG legacy (W-G4): prefijos E5, fallback ST con el
modelo configurado, reranker en search(), coleccion versionada v2 y harness
de evals con el modelo configurable.

Todo hermetico: fastembed/Qdrant/reranker se mockean; ningun test descarga
modelos ni toca la red.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.services.rag as rag
from app.services import hybrid_retrieval as hr
from app.services.rag import RAGIndex

E5_MODEL = "intfloat/multilingual-e5-large"
RERANKER_MODEL = "BAAI/bge-reranker-v2-m3-int8"

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_caches(monkeypatch):
    """Cada test parte sin breaker, sin ST y sin reranker cacheados."""
    monkeypatch.setattr(RAGIndex, "_fastembed_error", None)
    monkeypatch.setattr(RAGIndex, "_st_model", None)
    monkeypatch.setattr(RAGIndex, "_st_error", None)
    monkeypatch.setattr(RAGIndex, "_reranker", None)
    monkeypatch.setattr(RAGIndex, "_reranker_model_name", None)


def _index(monkeypatch, **settings_overrides):
    defaults = {
        "qdrant_url": "http://qdrant:6333",
        "rag_dense_model": "sentence-transformers/all-MiniLM-L6-v2",
        "rag_dense_dims": 384,
        "rag_collection": None,
        "rag_hybrid_enabled": False,
        "rag_embedding_backend": "fastembed",
        "rag_reranker_model": "",
        "rag_reranker_candidates": 100,
    }
    defaults.update(settings_overrides)
    settings = SimpleNamespace(**defaults)
    monkeypatch.setattr(rag, "get_settings", lambda: settings)
    return rag.RAGIndex()


def _hit(point_id, score, text):
    return SimpleNamespace(
        id=point_id,
        score=score,
        payload={
            "text": text,
            "ticker": None,
            "document_id": 1,
            "knowledge_document_id": None,
            "collection_id": None,
            "page_number": None,
            "source_type": "sec_filing",
            "title": "Titulo",
            "entity_type": "document_chunk",
            "entity_id": 10,
            "chunk_index": 0,
        },
    )


class _FakeQdrant:
    def __init__(self, hits=()):
        self.hits = list(hits)
        self.queries: list[dict] = []

    def get_collections(self):
        return SimpleNamespace(collections=[SimpleNamespace(name="portfolio_research_documents")])

    def get_collection(self, name):
        return SimpleNamespace(payload_schema={})

    def query_points(self, **kwargs):
        self.queries.append(kwargs)
        return SimpleNamespace(points=list(self.hits))


def _wire_search(index, monkeypatch, fake, embed_texts=None):
    """search() con embedder y Qdrant falsos; captura los textos embebidos."""
    seen: dict = {"texts": embed_texts if embed_texts is not None else []}

    def fake_embed(texts, model, batch_size=5):
        seen["texts"].extend(texts)
        return [[0.1] * 1024 for _ in texts]

    monkeypatch.setattr(hr, "embed_dense", fake_embed)
    monkeypatch.setattr(index, "client", lambda: fake)
    monkeypatch.setattr(index, "_ensure_collection", lambda client: None)
    return seen


# -- prefijos E5 ---------------------------------------------------------------


def test_dense_vectors_pone_passage_a_documentos_e5(monkeypatch):
    idx = _index(monkeypatch, rag_dense_model=E5_MODEL, rag_dense_dims=1024)
    seen = _wire_search(idx, monkeypatch, _FakeQdrant())
    idx._dense_vectors(["texto uno", "texto dos"])
    assert seen["texts"] == ["passage: texto uno", "passage: texto dos"]


def test_query_text_pone_query_a_consultas_e5(monkeypatch):
    idx = _index(monkeypatch, rag_dense_model=E5_MODEL)
    assert idx._query_text("¿que es el margen?") == "query: ¿que es el margen?"


def test_sin_prefijos_con_minilm(monkeypatch):
    idx = _index(monkeypatch)
    seen = _wire_search(idx, monkeypatch, _FakeQdrant())
    assert idx._query_text("hola") == "hola"
    idx._dense_vectors(["hola"])
    assert seen["texts"] == ["hola"]


def test_needs_e5_prefixes_solo_familia_e5():
    from app.services.hybrid_retrieval import needs_e5_prefixes

    assert needs_e5_prefixes("intfloat/multilingual-e5-large") is True
    assert needs_e5_prefixes("intfloat/e5-small-v2") is True
    assert needs_e5_prefixes("sentence-transformers/all-MiniLM-L6-v2") is False
    assert needs_e5_prefixes("BAAI/bge-m3") is False


# -- fallback ST con el modelo configurado ------------------------------------


def test_warm_fallback_carga_el_modelo_configurado(monkeypatch):
    built = {}

    class FakeST:
        def __init__(self, name):
            built["name"] = name

    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = FakeST
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    got = RAGIndex.warm_fallback(E5_MODEL)
    assert isinstance(got, FakeST)
    assert built["name"] == E5_MODEL


def test_warm_fallback_sin_arg_lee_settings(monkeypatch):
    built = {}

    class FakeST:
        def __init__(self, name):
            built["name"] = name

    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = FakeST
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)
    monkeypatch.setattr(
        rag, "get_settings", lambda: SimpleNamespace(rag_dense_model=E5_MODEL)
    )
    RAGIndex.warm_fallback()
    assert built["name"] == E5_MODEL


# -- coleccion versionada y status --------------------------------------------


def test_coleccion_v2_nombrada_y_distinta_de_la_historica():
    assert RAGIndex.collection_name == "portfolio_research_documents"
    assert RAGIndex.collection_name_v2 == "portfolio_research_documents_v2"
    assert RAGIndex.collection_name_v2 != RAGIndex.collection_name


def test_status_reporta_dims_y_reranker(monkeypatch):
    idx = _index(
        monkeypatch,
        rag_dense_model=E5_MODEL,
        rag_dense_dims=1024,
        rag_collection="portfolio_research_documents_v2",
        rag_reranker_model=RERANKER_MODEL,
    )
    monkeypatch.setattr(idx, "client", lambda: _FakeQdrant())
    status = idx.status()
    assert status["collection"] == "portfolio_research_documents_v2"
    assert status["dense_model"] == E5_MODEL
    assert status["dense_dims"] == 1024
    assert status["reranker_model"] == RERANKER_MODEL


# -- reranker en search() ------------------------------------------------------


def _fake_reranker_module(monkeypatch, scores):
    """FastembedReranker falso: puntua por orden inverso o por lista dada."""

    class FakeReranker:
        instances: list = []

        def __init__(self, model):
            self.model = model
            FakeReranker.instances.append(self)

        def score(self, query, passages):
            return list(scores)

    module = types.ModuleType("app.services.knowledge_rag.rerank")
    module.FastembedReranker = FakeReranker
    monkeypatch.setitem(sys.modules, "app.services.knowledge_rag.rerank", module)
    return FakeReranker


def test_search_con_reranker_reordena_y_traz_score(monkeypatch):
    idx = _index(
        monkeypatch,
        rag_dense_model=E5_MODEL,
        rag_dense_dims=1024,
        rag_reranker_model=RERANKER_MODEL,
        rag_reranker_candidates=10,
    )
    fake = _FakeQdrant(hits=[
        _hit("p1", 0.91, "texto uno"),
        _hit("p2", 0.85, "texto dos"),
        _hit("p3", 0.80, "texto tres"),
    ])
    _wire_search(idx, monkeypatch, fake)
    _fake_reranker_module(monkeypatch, [0.1, 0.9, 0.5])
    rows = idx.search("consulta", limit=2, tenant_id=99)
    # El reranker invierte el orden denso (p2 > p3 > p1) y se queda el top 2.
    assert [r["point_id"] for r in rows] == ["p2", "p3"]
    assert rows[0]["score"] == pytest.approx(0.9)
    assert rows[0]["scores"]["rerank"] == pytest.approx(0.9)
    assert rows[0]["scores"]["dense"] == pytest.approx(0.85)
    # La ventana de candidatos es la configurada, no el limit.
    assert fake.queries[0]["limit"] == 10


def test_search_sin_reranker_no_toca_el_contrato(monkeypatch):
    idx = _index(monkeypatch)
    fake = _FakeQdrant(hits=[_hit("p1", 0.91, "texto uno"), _hit("p2", 0.42, "texto dos")])
    _wire_search(idx, monkeypatch, fake)
    rows = idx.search("consulta", limit=2, tenant_id=99)
    assert [r["point_id"] for r in rows] == ["p1", "p2"]
    assert "scores" not in rows[0]
    assert fake.queries[0]["limit"] == 2


def test_reranker_puntua_en_lotes_sin_cambiar_el_resultado(monkeypatch):
    """El reranker parte en lotes de 4: un solo lote de pasajes largos llego
    a 4,7 GB de RSS en la medicion; los lotes no cambian el orden final."""
    idx = _index(
        monkeypatch,
        rag_reranker_model=RERANKER_MODEL,
        rag_reranker_candidates=20,
    )
    hits = [_hit(f"p{i:02d}", 0.9 - i * 0.01, f"texto {i}") for i in range(20)]
    _wire_search(idx, monkeypatch, _FakeQdrant(hits=hits))

    calls: list[int] = []

    class BatchingReranker:
        def __init__(self, model):
            pass

        def score(self, query, passages):
            calls.append(len(passages))
            # Puntua por el indice global del texto: el orden final tiene
            # que ser el de la concatenacion, no el de los lotes.
            return [float(p.rsplit(" ", 1)[-1]) for p in passages]

    module = types.ModuleType("app.services.knowledge_rag.rerank")
    module.FastembedReranker = BatchingReranker
    monkeypatch.setitem(sys.modules, "app.services.knowledge_rag.rerank", module)
    rows = idx.search("consulta", limit=20, tenant_id=99)
    assert calls == [4, 4, 4, 4, 4]
    assert [r["point_id"] for r in rows] == [f"p{i:02d}" for i in range(19, -1, -1)]
    assert rows[0]["scores"]["rerank"] == pytest.approx(19.0)
    assert rows[-1]["scores"]["rerank"] == pytest.approx(0.0)


def test_reranker_caido_devuelve_el_orden_previo(monkeypatch, caplog):
    idx = _index(monkeypatch, rag_reranker_model=RERANKER_MODEL)
    fake = _FakeQdrant(hits=[_hit("p1", 0.91, "texto uno"), _hit("p2", 0.42, "texto dos")])
    _wire_search(idx, monkeypatch, fake)

    class BrokenReranker:
        def __init__(self, model):
            pass

        def score(self, query, passages):
            raise RuntimeError("onnx roto")

    module = types.ModuleType("app.services.knowledge_rag.rerank")
    module.FastembedReranker = BrokenReranker
    monkeypatch.setitem(sys.modules, "app.services.knowledge_rag.rerank", module)
    with caplog.at_level("WARNING"):
        rows = idx.search("consulta", limit=2, tenant_id=99)
    assert [r["point_id"] for r in rows] == ["p1", "p2"]
    assert rows[0]["score"] == pytest.approx(0.91)
    assert "rerank" not in (rows[0].get("scores") or {})


def test_search_hibrido_con_reranker_fusiona_y_reordena(monkeypatch):
    idx = _index(
        monkeypatch,
        rag_hybrid_enabled=True,
        rag_reranker_model=RERANKER_MODEL,
        rag_reranker_candidates=10,
    )
    fake = _FakeQdrant(hits=[_hit("p1", 0.91, "texto uno"), _hit("p2", 0.85, "texto dos")])
    _wire_search(idx, monkeypatch, fake)
    monkeypatch.setattr(
        idx, "_sparse_embeddings", lambda texts: [hr.SparseEmbedding(indices=[1], values=[0.5])]
    )
    _fake_reranker_module(monkeypatch, [0.2, 0.8])
    rows = idx.search("consulta", limit=1, tenant_id=99)
    assert [r["point_id"] for r in rows] == ["p2"]
    assert rows[0]["scores"]["rerank"] == pytest.approx(0.8)
    assert rows[0]["scores"]["rrf"] > 0


# -- script de reindexado ------------------------------------------------------


def _load_reindex_script():
    spec = importlib.util.spec_from_file_location(
        "reindex_tenant_vectors_wg4", ROOT / "scripts" / "reindex_tenant_vectors.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_reindex_resolve_target_v2():
    script = _load_reindex_script()
    assert script.resolve_target("v2") == {
        "collection": "portfolio_research_documents_v2",
        "model": E5_MODEL,
        "dims": 1024,
    }
    assert script.resolve_target("legacy") == {
        "collection": None,
        "model": None,
        "dims": None,
    }
    with pytest.raises(SystemExit):
        script.resolve_target("nope")


def test_reindex_apply_target_env():
    script = _load_reindex_script()
    variables = ("RAG_COLLECTION", "RAG_DENSE_MODEL", "RAG_DENSE_DIMS")
    saved = {var: os.environ.get(var) for var in variables}
    try:
        script.apply_target_env(script.resolve_target("v2"))
        assert os.environ["RAG_COLLECTION"] == "portfolio_research_documents_v2"
        assert os.environ["RAG_DENSE_MODEL"] == E5_MODEL
        assert os.environ["RAG_DENSE_DIMS"] == "1024"
        script.apply_target_env(script.resolve_target("legacy"))
        assert os.environ["RAG_COLLECTION"] == "portfolio_research_documents_v2"
    finally:
        # apply_target_env escribe en os.environ directamente y monkeypatch
        # no lo deshace: sin este finally, RAG_DENSE_MODEL=e5 se filtraria
        # al resto de la suite y varios tests de defaults fallarian.
        for var, value in saved.items():
            if value is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = value


# -- harness de evals: modelo configurable ------------------------------------


def test_harness_nombre_refleja_el_modelo_configurado(monkeypatch):
    from evals.rag import rag_harness

    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: SimpleNamespace(rag_dense_model=E5_MODEL),
    )
    assert rag_harness._dense_model_label() == "qdrant_multilingual-e5-large"


def test_harness_model_is_cached_mira_fastembed_cache(monkeypatch, tmp_path):
    from evals.rag import rag_harness

    cache = tmp_path / "fastembed"
    (cache / "models--Qdrant--multilingual-e5-large-onnx").mkdir(parents=True)
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(cache))
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: SimpleNamespace(rag_dense_model=E5_MODEL),
    )
    assert rag_harness.RealRetriever._model_is_cached() is True
    monkeypatch.setattr(
        "app.core.config.get_settings",
        lambda: SimpleNamespace(rag_dense_model="sentence-transformers/all-MiniLM-L6-v2"),
    )
    assert rag_harness.RealRetriever._model_is_cached() is False


def test_harness_isolate_collection_fuerza_eval_aunque_haya_override(monkeypatch):
    from evals.rag import rag_harness

    original_collection = rag.RAGIndex._collection
    original_name = rag.RAGIndex.collection_name
    try:
        monkeypatch.setattr(
            rag, "get_settings",
            lambda: SimpleNamespace(
                qdrant_url="http://qdrant:6333",
                rag_collection="portfolio_research_documents_v2",
            ),
        )
        rag_harness.isolate_collection()
        assert rag.RAGIndex.collection_name == "rag_eval_v1_documents"
        assert rag.RAGIndex()._collection() == "rag_eval_v1_documents"
    finally:
        rag.RAGIndex._collection = original_collection
        rag.RAGIndex.collection_name = original_name


# -- consulta e5: solo "query: ", nunca "passage: query: " (bug medido en #7179) --


def test_search_completo_embebe_la_consulta_exactamente_como_query(monkeypatch):
    idx = _index(monkeypatch, rag_dense_model=E5_MODEL, rag_dense_dims=1024)
    seen = _wire_search(idx, monkeypatch, _FakeQdrant())
    idx.search("margen operativo", tenant_id=1, hybrid=False)
    assert seen["texts"] == ["query: margen operativo"]


def test_documento_que_empieza_por_query_sigue_recibiendo_passage(monkeypatch):
    idx = _index(monkeypatch, rag_dense_model=E5_MODEL, rag_dense_dims=1024)
    seen = _wire_search(idx, monkeypatch, _FakeQdrant())
    idx._dense_vectors(["query: texto de un documento"])
    assert seen["texts"] == ["passage: query: texto de un documento"]


def test_search_hibrido_e5_tambien_embebe_query(monkeypatch):
    idx = _index(monkeypatch, rag_dense_model=E5_MODEL, rag_dense_dims=1024)
    seen = _wire_search(idx, monkeypatch, _FakeQdrant())
    monkeypatch.setattr(idx, "_sparse_embeddings", lambda texts: [SimpleNamespace(indices=[1], values=[1.0]) for _ in texts], raising=False)
    idx.search("margen operativo", tenant_id=1, hybrid=True)
    assert seen["texts"][0] == "query: margen operativo"

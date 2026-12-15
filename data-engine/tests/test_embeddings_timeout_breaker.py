"""Timeout de embeddings en readiness + saturacion de inferencia (frente 8).

Causa medida en main b731910b: readiness degradado con
``embeddings: error:TimeoutError`` (la cuota LLM es otro check). La sonda
repetia en cada ronda un ``os.walk(followlinks=True)`` sin cota por modelo
y por carril duplicado, con deadline de 1 s y la CPU compartida con
busquedas/backfill; el hilo seguia ocupado tras el deadline. Ademas la
inferencia densa no tenia puerta: busquedas + ingest/backfill apilaban
sesiones ONNX sin cota, y en la biblioteca v2 la caida de una pata
(denso o sparse) tumbaba la busqueda entera.
"""
from __future__ import annotations

import sys
import types
from datetime import date
from pathlib import Path

import pytest

from app.services import hybrid_retrieval as hr


def _fake_fastembed(monkeypatch, record: list | None = None):
    module = types.ModuleType("fastembed")

    class FakeDense:
        def __init__(self, model):
            self.model = model

        def embed(self, texts, batch_size=None):
            if record is not None:
                record.append((list(texts), batch_size))
            return iter([[0.1, 0.2] for _ in texts])

    module.TextEmbedding = FakeDense
    monkeypatch.setitem(sys.modules, "fastembed", module)
    hr.clear_model_cache()
    return module


def _model_dir(root: Path, model: str, payload: str | None = "model.onnx") -> Path:
    snapshot = root / ("models--" + model.replace("/", "--")) / "snapshots" / "abc"
    snapshot.mkdir(parents=True)
    if payload:
        (snapshot / payload).write_bytes(b"weights")
    return snapshot


# -- sonda de readiness: escaneo acotado, dedupe y cache de presencia -------


def test_payload_probe_finds_snapshot_weights_without_full_walk(tmp_path):
    snapshot = _model_dir(tmp_path, "org/model")
    model_dir = tmp_path / "models--org--model"
    assert hr._model_payload_present(str(model_dir), "dense") is True
    # Pesos enterrados mas alla del layout HF (profundidad > 3) no cuentan:
    # el barrido es acotado para caber en el deadline de 1 s de la sonda.
    (snapshot / "model.onnx").unlink()
    deep = snapshot / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (deep / "model.onnx").write_bytes(b"weights")
    assert hr._model_payload_present(str(model_dir), "dense") is False


def test_embedding_status_dedupes_required_models(tmp_path, monkeypatch):
    configured = tmp_path / "runtime"
    baked = tmp_path / "baked"
    configured.mkdir()
    baked.mkdir()
    _model_dir(configured, "org/model", payload=None)
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(configured))
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(baked))
    hr.clear_model_cache()
    calls = {"n": 0}

    def counting_probe(model_dir, kind):
        calls["n"] += 1
        return False

    monkeypatch.setattr(hr, "_model_payload_present", counting_probe)
    required = [("dense", "org/model")] * 3  # legacy + conocimiento + noticias
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"
    assert calls["n"] == 1, "cada duplicado repetia el escaneo de disco"


def test_embedding_status_caches_present_but_not_missing(tmp_path, monkeypatch):
    configured = tmp_path / "runtime"
    baked = tmp_path / "baked"
    configured.mkdir()
    baked.mkdir()
    monkeypatch.setenv("FASTEMBED_CACHE_PATH", str(configured))
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(baked))
    hr.clear_model_cache()
    required = [("dense", "org/model")]
    # Ausente no se cachea: poblar la cache se ve sin reiniciar.
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"
    snapshot = _model_dir(configured, "org/model")
    assert hr.embedding_models_status(required) == "ok"
    # Presente si se cachea (TTL): la sonda no re-escanea disco cada ronda.
    (snapshot / "model.onnx").unlink()
    assert hr.embedding_models_status(required) == "ok"
    hr.clear_model_cache()
    assert hr.embedding_models_status(required) == "error:embedding_model_missing"


# -- puerta de inferencia: fail-fast en consultas, lotes que ceden ---------


def test_query_fails_fast_when_dense_gate_saturated(monkeypatch):
    _fake_fastembed(monkeypatch)
    monkeypatch.setattr(hr, "_EMBED_QUERY_WAIT_SECONDS", 0.05)
    assert hr._EMBED_GATE.acquire(blocking=False)
    assert hr._EMBED_GATE.acquire(blocking=False)
    try:
        with hr.embedding_query_scope(), pytest.raises(hr.EmbeddingBusy):
            hr.embed_dense(["consulta"])
    finally:
        hr._EMBED_GATE.release()
        hr._EMBED_GATE.release()
    # Liberada la puerta, la misma consulta entra: es transitorio.
    with hr.embedding_query_scope():
        assert hr.embed_dense(["consulta"]) == [[0.1, 0.2]]


def test_document_batches_release_gate_between_chunks(monkeypatch):
    record: list = []
    _fake_fastembed(monkeypatch, record)
    out = hr.embed_dense([f"chunk-{i}" for i in range(12)], batch_size=5)
    assert len(out) == 12
    assert [len(texts) for texts, _ in record] == [5, 5, 2]
    # batch_size desbocado se acota (memoria + retencion de la puerta).
    record.clear()
    hr.embed_dense([f"chunk-{i}" for i in range(40)], batch_size=10_000)
    assert [len(texts) for texts, _ in record] == [32, 8]


def test_embedding_busy_does_not_trip_rag_breaker_or_st_fallback(monkeypatch):
    from app.services.rag import RAGIndex

    rag = RAGIndex.__new__(RAGIndex)
    monkeypatch.setattr(RAGIndex, "_fastembed_error", None, raising=False)
    monkeypatch.setattr(RAGIndex, "_setting", lambda self, k, d=None: d, raising=False)

    def busy_embed(texts, model=hr.DEFAULT_DENSE_MODEL, batch_size=5):
        raise hr.EmbeddingBusy("gate saturated")

    def forbidden_fallback(cls):
        raise AssertionError("EmbeddingBusy no debe caer al fallback ST")

    monkeypatch.setattr(hr, "embed_dense", busy_embed)
    monkeypatch.setattr(RAGIndex, "warm_fallback", classmethod(forbidden_fallback))
    with pytest.raises(hr.EmbeddingBusy):
        rag._dense_vectors(["consulta"])
    assert RAGIndex._fastembed_error is None, "la saturacion no es averia permanente"


# -- biblioteca v2: degradacion por pata, no caida entera -------------------


def _ingested_store(tmp_path):
    from qdrant_client import QdrantClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.database import Base
    from app.services.knowledge_rag.chunking import ChunkConfig
    from app.services.knowledge_rag.domain import (
        Block,
        DocType,
        ExtractedDocument,
        Section,
        SourceMetadata,
        sha256_hex,
    )
    from app.services.knowledge_rag.ingest import index_source, register_source
    from app.services.knowledge_rag.store import KnowledgeStore
    from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = 1
    store = KnowledgeStore(QdrantClient(":memory:"), "knowledge_test")
    store.ensure_collection()
    text = "El margen de seguridad protege contra la perdida permanente de capital."
    path = tmp_path / "carta.txt"
    path.write_text(text)
    meta = SourceMetadata(
        title="Carta",
        source_uri="https://example.org/carta.txt",
        language="es",
        doc_type=DocType.LETTER,
        author="Autor",
        published_date=date(1990, 3, 1),
        rights="public_domain",
    )
    reg = register_source(db, path=path, relative_path="carta.txt", meta=meta, tenant_id=1)
    doc = ExtractedDocument(
        sections=[Section(("Cap 1",), [Block(text, page=1)])], extractor="fake"
    )
    index_source(
        db,
        reg.source.id,
        path=path,
        store=store,
        embedder=FakeEmbedder(),
        extractor=lambda _p: doc,
        counter=fake_count,
        config=ChunkConfig(child_max_tokens=50, child_overlap_tokens=8, parent_max_tokens=160),
    )
    assert sha256_hex(text)
    return db, store


def test_library_search_abstains_without_dense_scores_when_dense_gate_is_active(tmp_path):
    from app.services.knowledge_rag.ingest import parent_resolver
    from app.services.knowledge_rag.retrieval import search_knowledge
    from tests.knowledge_rag_helpers import FakeEmbedder

    db, store = _ingested_store(tmp_path)

    class DenseDown(FakeEmbedder):
        def dense_query(self, text):
            raise hr.EmbeddingBusy("gate saturated")

    result = search_knowledge(
        "margen de seguridad",
        tenant_id=1,
        store=store,
        embedder=DenseDown(),
        resolve_parents=parent_resolver(db),
    )
    assert not result.citations, "BM25 solo no supera un umbral denso activo"
    assert "dense_unavailable:EmbeddingBusy" in result.notes
    db.close()


def test_library_search_raises_when_both_legs_fail(tmp_path):
    from app.services.knowledge_rag.ingest import parent_resolver
    from app.services.knowledge_rag.retrieval import search_knowledge
    from tests.knowledge_rag_helpers import FakeEmbedder

    db, store = _ingested_store(tmp_path)

    class BothDown(FakeEmbedder):
        def dense_query(self, text):
            raise RuntimeError("dense down")

        def sparse_query(self, text):
            raise RuntimeError("sparse down")

    with pytest.raises(RuntimeError, match="dense down"):
        search_knowledge(
            "margen de seguridad",
            tenant_id=1,
            store=store,
            embedder=BothDown(),
            resolve_parents=parent_resolver(db),
        )
    db.close()

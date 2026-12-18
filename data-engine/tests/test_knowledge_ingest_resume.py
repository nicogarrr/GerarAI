"""Regresion 18-dic-2026: cola knowledge atascada (readiness queue_stuck).

En prod quedaban 6 fuentes de biblioteca en ``processing`` con 12 mensajes
(duplicados) en la cola: libros de ~1.000 hijos que a 0,50 CPU/replica
tardan mas que el TimeLimit de 1 h del actor. Cada intento empezaba con
``delete_source`` + re-embed completo, asi que el progreso se borraba y la
fuente no terminaba nunca; ademas el TimeLimit en la via de biblioteca no
marcaba ``failed`` y el reintento se descartaba como already_processing.

La ingesta debe ser reanudable: saltar los lotes ya persistidos en Qdrant
con el payload exacto, podar los puntos de versiones anteriores al final
y dejar la fuente en ``failed`` cuando el actor corta por tiempo.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from dramatiq.middleware.time_limit import TimeLimitExceeded
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_rag import jobs as ingest_jobs
from app.services.knowledge_rag.chunking import ChunkConfig
from app.services.knowledge_rag.domain import (
    Block,
    DocType,
    ExtractedDocument,
    Section,
    SourceMetadata,
)
from app.services.knowledge_rag.ingest import EMBED_BATCH, index_source, register_source
from app.services.knowledge_rag.store import KnowledgeStore
from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

CFG = ChunkConfig(child_max_tokens=50, child_overlap_tokens=8, parent_max_tokens=160)
# Libro sintetico: bastantes hijos para varios lotes de EMBED_BATCH.
TEXT = " ".join(
    f"El capitulo {i} explica el margen de seguridad y la paciencia del inversor prudente."
    for i in range(240)
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    yield session
    session.close()


@pytest.fixture
def store():
    s = KnowledgeStore(QdrantClient(":memory:"), "knowledge_test")
    s.ensure_collection()
    return s


class _CountingEmbedder(FakeEmbedder):
    """Cuenta textos embebidos y puede morir tras N lotes (TimeLimit/deploy)."""

    def __init__(self, fail_after_batches: int | None = None) -> None:
        self.embedded = 0
        self.batches = 0
        self.fail_after_batches = fail_after_batches

    def dense_docs(self, texts: list[str], batch_size: int = 5) -> list[list[float]]:
        self.batches += 1
        if self.fail_after_batches is not None and self.batches > self.fail_after_batches:
            raise RuntimeError("worker cortado a mitad de ingesta")
        self.embedded += len(texts)
        return super().dense_docs(texts, batch_size=batch_size)


def _meta() -> SourceMetadata:
    return SourceMetadata(
        title="Libro largo",
        source_uri="https://example.org/libro-largo.pdf",
        language="es",
        doc_type=DocType.BOOK,
        author="Autora Ejemplo",
        published_date=date(2000, 1, 1),
        rights="public_domain",
    )


def _index(db, store, path: Path, source_id: int, embedder: _CountingEmbedder) -> dict:
    return index_source(
        db,
        source_id,
        path=path,
        store=store,
        embedder=embedder,
        extractor=lambda _p: ExtractedDocument(
            sections=[Section(("Cap 1",), [Block(TEXT, page=1)])], extractor="fake"
        ),
        counter=fake_count,
        config=CFG,
    )


def test_ingest_resumes_from_persisted_batches_instead_of_restarting(db, store, tmp_path) -> None:
    path = tmp_path / "libro.txt"
    path.write_text(TEXT)
    reg = register_source(db, path=path, relative_path="libro.txt", meta=_meta(), tenant_id=1)

    # Primer intento: muere tras persistir el primer lote.
    with pytest.raises(RuntimeError, match="cortado"):
        _index(db, store, path, reg.source.id, _CountingEmbedder(fail_after_batches=1))
    persisted = store.client.count("knowledge_test").count
    assert persisted == EMBED_BATCH
    assert reg.source.status == "failed"

    # Punto obsoleto de una version anterior: debe podarse al completar.
    store.upsert(
        ["00000000-0000-5000-8000-000000000001"],
        [[0.0] * 384],
        _CountingEmbedder().sparse_docs(["obsoleto"]),
        [{"tenant_id": 1, "source_id": reg.source.id, "source_sha256": "viejo"}],
    )

    # Reintento: solo embebe lo que falta, no el libro entero otra vez.
    retry = _CountingEmbedder()
    result = _index(db, store, path, reg.source.id, retry)
    assert result["status"] == "ok"
    assert result["resumed_chunks"] == EMBED_BATCH
    assert retry.embedded == result["chunks"] - EMBED_BATCH
    assert result["embedded_chunks"] == retry.embedded
    assert reg.source.status == "indexed"
    assert reg.source.chunk_count == result["chunks"]
    # Ni duplicados ni el punto obsoleto: exactamente los hijos actuales.
    assert store.client.count("knowledge_test").count == result["chunks"]


def test_library_time_limit_marks_failed_so_retry_can_claim(db, monkeypatch) -> None:
    source = KnowledgeRagSource(
        tenant_id=1,
        sha256="a" * 64,
        title="Libro biblioteca",
        source_uri="app://knowledge-documents/85",
        filename="db:knowledge-document:85",
        language="es",
        doc_type="book",
        corpus="evergreen",
        rights="private_use",
        status="processing",
    )
    db.add(source)
    db.commit()

    def _cut(*_args, **_kwargs):
        raise TimeLimitExceeded()

    monkeypatch.setattr(
        "app.services.knowledge_rag.library_index.index_library_document", _cut
    )
    settings = SimpleNamespace(knowledge_rag_enabled=True)
    with pytest.raises(TimeLimitExceeded):
        ingest_jobs.run_ingest_job(db, source.id, settings)
    db.refresh(source)
    # Sin este failed, el reintento se descartaba como already_processing
    # y la fuente esperaba el lease de 2 h del drenaje en cada ciclo.
    assert source.status == "failed"
    assert "TimeLimitExceeded" in (source.error or "")

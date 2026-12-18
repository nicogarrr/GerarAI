"""Claim atomico de ingesta knowledge entre replicas (worker-knowledge x2).

Evidencia ops 2026-12-18: las 2 replicas hacian DELETE/PUT en Qdrant en
los mismos segundos. La via de biblioteca ya descartaba la entrega
duplicada (FOR UPDATE + estado), pero ``index_source`` (fichero /
exportaciones internas / fuentes oficiales) leia el estado y ponia
``processing`` sin condicion: dos entregas del mismo mensaje indexaban
la misma fuente a la vez. Estos tests fijan el reclamo con un unico
UPDATE condicional + lease.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.knowledge_rag import KnowledgeRagParent, KnowledgeRagSource
from app.services.knowledge_rag.chunking import ChunkConfig
from app.services.knowledge_rag.domain import (
    Block,
    DocType,
    ExtractedDocument,
    Section,
    SourceMetadata,
)
from app.services.knowledge_rag.ingest import (
    CLAIM_ALREADY_INDEXED,
    CLAIM_ALREADY_PROCESSING,
    CLAIM_CLAIMED,
    CLAIM_NOT_FOUND,
    claim_source,
    index_source,
    register_source,
)

CFG = ChunkConfig(child_max_tokens=50, child_overlap_tokens=8, parent_max_tokens=160)
TEXT = "El margen de seguridad es el principio central de la inversion en valor."


class _Store:
    def __init__(self) -> None:
        self.deletes = 0
        self.upserts = 0

    def ensure_collection(self) -> None:
        pass

    def delete_source(self, tenant_id, source_id) -> None:
        self.deletes += 1

    def upsert(self, ids, dense, sparse, payloads) -> None:
        self.upserts += 1

    def mark_not_latest(self, tenant_id, source_ids) -> None:
        pass


class _Embedder:
    def dense_docs(self, texts, batch_size=16):
        return [[0.1, 0.2, 0.3] for _ in texts]

    def sparse_docs(self, texts):
        return [None for _ in texts]


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path}/claim.db", connect_args={"timeout": 30}
    )
    KnowledgeRagSource.__table__.create(engine)
    KnowledgeRagParent.__table__.create(engine)
    return sessionmaker(engine, expire_on_commit=False)


def _register(factory, tmp_path: Path, name: str = "doc.txt") -> tuple[int, Path]:
    path = tmp_path / name
    path.write_text(TEXT)
    meta = SourceMetadata(
        title="Doc", source_uri=f"local:{name}", language="es", doc_type=DocType.MEMO
    )
    with factory() as db:
        reg = register_source(db, path=path, relative_path=name, meta=meta, tenant_id=1)
        return reg.source.id, path


def _set_state(factory, source_id: int, status: str, *, age: timedelta) -> None:
    with factory() as db:
        source = db.get(KnowledgeRagSource, source_id)
        source.status = status
        source.updated_at = datetime.now(UTC) - age
        db.commit()


def _status(factory, source_id: int) -> str:
    with factory() as db:
        return db.get(KnowledgeRagSource, source_id).status


def test_claim_gana_una_sola_vez_entre_dos_sesiones(factory, tmp_path):
    source_id, _ = _register(factory, tmp_path)
    with factory() as replica_a, factory() as replica_b:
        assert claim_source(replica_a, source_id, tenant_id=1) == CLAIM_CLAIMED
        # Entrega duplicada en la otra replica: descartada, sin tocar estado.
        assert claim_source(replica_b, source_id, tenant_id=1) == CLAIM_ALREADY_PROCESSING
    assert _status(factory, source_id) == "processing"


def test_claim_concurrente_exactamente_un_ganador(factory, tmp_path):
    source_id, _ = _register(factory, tmp_path)
    results: list[str] = []
    barrier = threading.Barrier(8)

    def contend() -> None:
        with factory() as db:
            barrier.wait(timeout=10)
            results.append(claim_source(db, source_id, tenant_id=1))

    threads = [threading.Thread(target=contend) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert results.count(CLAIM_CLAIMED) == 1
    assert results.count(CLAIM_ALREADY_PROCESSING) == 7


@pytest.mark.parametrize(
    ("status", "age", "expected"),
    [
        ("queued", timedelta(days=3), CLAIM_CLAIMED),
        ("failed", timedelta(minutes=1), CLAIM_CLAIMED),  # reintento dramatiq
        ("processing", timedelta(minutes=30), CLAIM_ALREADY_PROCESSING),
        ("processing", timedelta(hours=3), CLAIM_CLAIMED),  # lease vencido: proceso muerto
        ("indexed", timedelta(days=3), CLAIM_ALREADY_INDEXED),
    ],
)
def test_claim_segun_estado_y_lease(factory, tmp_path, status, age, expected):
    source_id, _ = _register(factory, tmp_path)
    _set_state(factory, source_id, status, age=age)
    with factory() as db:
        assert claim_source(db, source_id, tenant_id=1) == expected


def test_claim_no_cruza_tenant_ni_inventa_fuentes(factory, tmp_path):
    source_id, _ = _register(factory, tmp_path)
    with factory() as db:
        assert claim_source(db, source_id, tenant_id=2) == CLAIM_NOT_FOUND
        assert claim_source(db, 999_999, tenant_id=1) == CLAIM_NOT_FOUND
    assert _status(factory, source_id) == "queued"


def test_entrega_duplicada_no_extrae_ni_toca_qdrant_ni_marca_failed(factory, tmp_path):
    source_id, path = _register(factory, tmp_path)
    _set_state(factory, source_id, "processing", age=timedelta(minutes=5))
    store = _Store()
    extracted: list[Path] = []

    def extractor(p: Path) -> ExtractedDocument:
        extracted.append(p)
        return ExtractedDocument(
            sections=[Section(("Cap 1",), [Block(TEXT, page=1)])], extractor="fake"
        )

    with factory() as db:
        result = index_source(
            db, source_id, path=path, store=store, embedder=_Embedder(),
            extractor=extractor, counter=len, config=CFG,
        )
    assert result == {"status": "skipped", "reason": "already_processing", "source_id": source_id}
    assert extracted == [] and store.deletes == 0 and store.upserts == 0
    # El perdedor no pisa al ganador: sigue processing, sin error.
    with factory() as db:
        source = db.get(KnowledgeRagSource, source_id)
        assert source.status == "processing" and source.error is None


def test_processing_abandonado_se_reclama_e_indexa(factory, tmp_path):
    source_id, path = _register(factory, tmp_path)
    _set_state(factory, source_id, "processing", age=timedelta(hours=3))
    store = _Store()

    def extractor(p: Path) -> ExtractedDocument:
        return ExtractedDocument(
            sections=[Section(("Cap 1",), [Block(TEXT, page=1)])], extractor="fake"
        )

    with factory() as db:
        result = index_source(
            db, source_id, path=path, store=store, embedder=_Embedder(),
            extractor=extractor, counter=len, config=CFG,
        )
    assert result["status"] == "ok" and store.deletes == 1 and store.upserts >= 1
    assert _status(factory, source_id) == "indexed"

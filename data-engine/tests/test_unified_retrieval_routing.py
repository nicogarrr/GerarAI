"""Pruebas de enrutado de filtros, corpus publico y traduccion ES->EN en unified_retrieval."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.models.entities import Base, Company
from app.services import unified_retrieval
from app.services.knowledge_rag import query_translation, runtime
from app.services.knowledge_rag.chunking import ChunkConfig
from app.services.knowledge_rag.domain import Block, DocType, ExtractedDocument, Section, SourceMetadata
from app.services.knowledge_rag.ingest import index_source, register_source
from app.services.knowledge_rag.store import KnowledgeStore
from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

CFG = ChunkConfig(child_max_tokens=60, child_overlap_tokens=10, parent_max_tokens=200)


def _db() -> Session:
    # StaticPool (A20): la pata v2 corre en un hilo con sesion propia desde
    # #8161; con el pool por defecto cada hilo ve una BD en memoria distinta
    # y la resolucion de padres fallaba con OperationalError (test rojo en
    # main, invisible con Actions bloqueado por facturacion).
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    return session


def _ingest(
    db: Session,
    store: KnowledgeStore,
    tmp_path: Path,
    name: str,
    text: str,
    meta: SourceMetadata,
    *,
    tenant_id: int,
) -> None:
    p = tmp_path / f"t{tenant_id}_{name}"
    p.write_text(text, encoding="utf-8")
    reg = register_source(db, path=p, relative_path=p.name, meta=meta, tenant_id=tenant_id)
    index_source(
        db,
        reg.source.id,
        path=p,
        store=store,
        embedder=FakeEmbedder(),
        extractor=lambda _p, t=text: ExtractedDocument(
            [Section(("S",), [Block(t, page=1)])], "fake"
        ),
        counter=fake_count,
        config=CFG,
    )


def test_unified_retrieval_surfaces_dated_propicks_strategy_lab_and_public_corpus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _db()
    store = KnowledgeStore(QdrantClient(":memory:"), "k_unified_routing")
    store.ensure_collection()
    try:
        # 1) ProPicks dated privado de tenant 1
        _ingest(
            db,
            store,
            tmp_path,
            "propicks.txt",
            "Resumen del run ProPicks: HD supero el embudo cuantitativo con puntuacion alta.",
            SourceMetadata(
                title="Resumen run ProPicks 30/11/2026",
                source_uri="app://propicks/runs/1",
                language="es",
                doc_type=DocType.DATASET,
                rights="private_use",
                as_of=date(2026, 11, 30),
            ),
            tenant_id=1,
        )
        # 2) Strategy Lab dated privado de tenant 1
        _ingest(
            db,
            store,
            tmp_path,
            "lab.txt",
            "Veredicto del Strategy Lab: mom-12-1 dudoso DSR 0,42.",
            SourceMetadata(
                title="Veredicto Strategy Lab mom-12-1",
                source_uri="app://strategy-lab/verdicts/1",
                language="es",
                doc_type=DocType.DATASET,
                rights="private_use",
                as_of=date(2026, 11, 30),
            ),
            tenant_id=1,
        )
        # 3) Doctrina publica compartida ingerida por tenant 2 (debe ser visible a tenant 1)
        db.info["tenant_id"] = 2
        _ingest(
            db,
            store,
            tmp_path,
            "public_buffett.txt",
            "Share repurchases below intrinsic value create value for continuing owners.",
            SourceMetadata(
                title="Carta Buffett 1999",
                source_uri="https://example.org/buffett-1999.pdf",
                language="en",
                doc_type=DocType.LETTER,
                rights="public_domain",
                author="Warren Buffett",
                published_date=date(1999, 3, 1),
            ),
            tenant_id=2,
        )
        # 4) Documento privado de tenant 2 (NUNCA visible a tenant 1)
        _ingest(
            db,
            store,
            tmp_path,
            "secret_t2.txt",
            "Secret Strategy Lab mom-12-1 ProPicks tenant 2 memo.",
            SourceMetadata(
                title="Secreto Tenant 2",
                source_uri="app://private/secret",
                language="es",
                doc_type=DocType.DATASET,
                rights="private_use",
                as_of=date(2026, 11, 30),
            ),
            tenant_id=2,
        )
        db.info["tenant_id"] = 1

        settings = Settings(
            _env_file=None,
            knowledge_rag_enabled=True,
            knowledge_rag_collection="k_unified_routing",
            knowledge_rag_query_translation=True,
        )
        monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
        monkeypatch.setattr(runtime, "make_store", lambda _s: store)
        monkeypatch.setattr(runtime, "make_embedder", lambda _s: FakeEmbedder())
        monkeypatch.setattr(runtime, "make_postprocessors", lambda _s, _n: [])

        async def fake_english_variant(q: str, *, settings=None, provider=None):
            if "recompras" in q.lower():
                return "share repurchases intrinsic value", None
            return None, "traduccion de consulta no disponible (sin cuota)"

        monkeypatch.setattr(query_translation, "english_variant", fake_english_variant)

        # ProPicks dated
        propicks = unified_retrieval.retrieve_unified(
            "¿Qué valores pasaron ProPicks en el embudo?",
            tenant_id=1,
            db=db,
            legacy_search=lambda q, t, n: [],
            include_lexical=False,
        )
        assert any("ProPicks" in (p.title or "") for p in propicks.passages)
        assert "traduccion de consulta no disponible (sin cuota)" in propicks.notes
        assert "knowledge_rag_v2_translation_unavailable" in propicks.degraded
        assert all("Secreto" not in (p.title or "") for p in propicks.passages)

        # Strategy Lab dated
        lab = unified_retrieval.retrieve_unified(
            "¿Qué veredicto dio el Strategy Lab para mom-12-1?",
            tenant_id=1,
            db=db,
            legacy_search=lambda q, t, n: [],
            include_lexical=False,
        )
        assert any("Strategy Lab" in (p.title or "") for p in lab.passages)
        assert all("Secreto" not in (p.title or "") for p in lab.passages)

        # Public corpus cross-tenant + ES->EN translation + author extraction
        doctrine = unified_retrieval.retrieve_unified(
            "¿Qué dice Buffett sobre las recompras de acciones?",
            tenant_id=1,
            db=db,
            legacy_search=lambda q, t, n: [],
            include_lexical=False,
        )
        assert any(p.title == "Carta Buffett 1999" for p in doctrine.passages)

        # Ambos ámbitos usan los mismos repositorios reales de prueba:
        # búsqueda pública compartida, o documentos privados de este tenant.
        public = unified_retrieval.retrieve_unified(
            "share repurchases intrinsic value", tenant_id=1, db=db, corpus_scope="public",
        )
        private = unified_retrieval.retrieve_unified(
            "ProPicks embudo cuantitativo", tenant_id=1, db=db, corpus_scope="private",
        )
        assert {p.title for p in public.passages} == {"Carta Buffett 1999"}
        assert any(p.title == "Resumen run ProPicks 30/11/2026" for p in private.passages)
        assert {p.title for p in private.passages} <= {
            "Resumen run ProPicks 30/11/2026", "Veredicto Strategy Lab mom-12-1",
        }

    finally:
        db.close()


def test_build_knowledge_filters_extracts_author_ticker_and_corpus() -> None:
    db = _db()
    try:
        db.add(
            Company(
                ticker="AAPL",
                name="Apple Inc.",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="standard_dcf",
            )
        )
        db.commit()

        f_author = unified_retrieval._build_knowledge_filters(
            "¿Qué dice Buffett sobre las cartas de valor?", db=db
        )
        assert f_author.include_public is True
        assert f_author.corpus == "evergreen"
        assert "warren buffett" in f_author.authors

        f_ticker = unified_retrieval._build_knowledge_filters(
            "¿Qué dice el 10-K de AAPL sobre márgenes?", db=db
        )
        assert f_ticker.include_public is True
        assert f_ticker.corpus == "dated"
        assert f_ticker.ticker == "AAPL"
    finally:
        db.close()

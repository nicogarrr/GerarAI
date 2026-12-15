"""Frontera estricta de biblioteca pública compartida (API, chunks, RAG y señales)."""

from __future__ import annotations

import asyncio
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import knowledge as knowledge_routes
from app.core.database import get_db
from app.models import Document, DocumentChunk, KnowledgeChunk, KnowledgeDocument, Tenant
from app.models.entities import Base
from app.services import bottleneck_discovery_service as bds
from app.services import knowledge_chat
from app.services.knowledge_library_service import is_publicly_shareable_knowledge_doc


@pytest.fixture()
def library_db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        db.add_all(
            [
                Tenant(id=1, external_id="owner"),
                Tenant(id=2, external_id="reader"),
                Tenant(id=3, external_id="mirror"),
            ]
        )
        db.flush()

        pub_1 = KnowledgeDocument(
            id=1,
            tenant_id=1,
            title="Berkshire Letter 2024",
            author="Warren Buffett",
            document_type="fund_letter",
            source_url="https://berkshirehathaway.com/letters/2024ltr.pdf",
            publication_date=date(2025, 2, 22),
            status="ready",
            checksum="sha-berkshire-2024",
            metadata_={
                "public": True,
                "public_license": "public_investor_letter",
                "visibility": "public",
            },
        )
        # Duplicado idéntico en tenant 3: debe deduplicarse al servir compartido.
        pub_dup = KnowledgeDocument(
            id=2,
            tenant_id=3,
            title="Berkshire Letter 2024",
            author="Warren Buffett",
            document_type="fund_letter",
            source_url="https://berkshirehathaway.com/letters/2024ltr.pdf",
            publication_date=date(2025, 2, 22),
            status="ready",
            checksum="sha-berkshire-2024",
            metadata_={
                "public": True,
                "public_license": "public_investor_letter",
                "visibility": "public",
            },
        )
        # Libro con derechos (caso Stripe Press / Poor Charlie's Almanack)
        book_priv = KnowledgeDocument(
            id=3,
            tenant_id=1,
            title="Poor Charlie's Almanack",
            author="Peter Kaufman",
            document_type="book",
            source_url="https://www.stripe.press/poor-charlies-almanack/book",
            publication_date=date(2023, 12, 5),
            status="ready",
            checksum="sha-poor-charlie",
            metadata_={
                "visibility": "tenant_private",
                "rights_notice": "Private personal research only; no redistribution.",
            },
        )
        # Carta sin flag public=True
        letter_unflagged = KnowledgeDocument(
            id=4,
            tenant_id=1,
            title="Private Client Letter Unmarked",
            document_type="fund_letter",
            status="ready",
            checksum="sha-unmarked",
            metadata_={"parser": "pypdf"},
        )
        # Marcado public=True pero SIN licencia/permiso explícito
        letter_no_license = KnowledgeDocument(
            id=5,
            tenant_id=1,
            title="Flagged Without License",
            document_type="fund_letter",
            status="ready",
            checksum="sha-no-license",
            metadata_={"public": True},
        )
        own_thesis = KnowledgeDocument(
            id=6,
            tenant_id=1,
            title="My Secret Thesis AAPL",
            document_type="own_thesis",
            status="ready",
            checksum="sha-own-thesis",
            metadata_={"public": True, "public_license": "custom"},
        )
        personal_note = KnowledgeDocument(
            id=7,
            tenant_id=1,
            title="Personal Margin Note",
            document_type="personal_note",
            status="ready",
            checksum="sha-personal-note",
            metadata_={"public": True, "public_license": "custom"},
        )
        personal_postmortem = KnowledgeDocument(
            id=8,
            tenant_id=1,
            title="Personal Mistake Postmortem",
            document_type="personal_postmortem",
            status="ready",
            checksum="sha-postmortem",
            metadata_={"public": True, "public_license": "custom"},
        )
        db.add_all(
            [
                pub_1,
                pub_dup,
                book_priv,
                letter_unflagged,
                letter_no_license,
                own_thesis,
                personal_note,
                personal_postmortem,
            ]
        )
        db.flush()

        db.add_all(
            [
                KnowledgeChunk(
                    id=101,
                    tenant_id=1,
                    knowledge_document_id=1,
                    chunk_index=0,
                    content="Buffett stresses durable margin of safety and capital allocation discipline.",
                ),
                KnowledgeChunk(
                    id=102,
                    tenant_id=3,
                    knowledge_document_id=2,
                    chunk_index=0,
                    content="Buffett stresses durable margin of safety and capital allocation discipline.",
                ),
                KnowledgeChunk(
                    id=103,
                    tenant_id=1,
                    knowledge_document_id=3,
                    chunk_index=0,
                    content="Copyrighted margin of safety discussion from Stripe Press book.",
                ),
                KnowledgeChunk(
                    id=104,
                    tenant_id=1,
                    knowledge_document_id=4,
                    chunk_index=0,
                    content="Private unmarked fund letter margin of safety view.",
                ),
                KnowledgeChunk(
                    id=105,
                    tenant_id=1,
                    knowledge_document_id=5,
                    chunk_index=0,
                    content="Unlicensed doc mentioning margin of safety.",
                ),
                KnowledgeChunk(
                    id=106,
                    tenant_id=1,
                    knowledge_document_id=6,
                    chunk_index=0,
                    content="Secret own thesis notes on margin of safety.",
                ),
                KnowledgeChunk(
                    id=107,
                    tenant_id=1,
                    knowledge_document_id=7,
                    chunk_index=0,
                    content="Private personal note mentioning margin of safety.",
                ),
            ]
        )

        # Documentos de empresa en Document/DocumentChunk (público vs subida privada)
        public_filing = Document(
            id=201,
            tenant_id=1,
            title="10-K Chip Supply",
            source_type="sec_filing",
            source_url="https://sec.example/10k",
        )
        private_upload = Document(
            id=202,
            tenant_id=1,
            title="Private Broker PDF",
            source_type="manual_upload",
            source_url="https://private.example/broker.pdf",
        )
        db.add_all([public_filing, private_upload])
        db.flush()
        db.add_all(
            [
                DocumentChunk(
                    id=301,
                    tenant_id=1,
                    document_id=201,
                    chunk_index=0,
                    text="Semiconductor wafer tightness expected.",
                ),
                DocumentChunk(
                    id=302,
                    tenant_id=1,
                    document_id=202,
                    chunk_index=0,
                    text="Confidential client-only broker memo.",
                ),
            ]
        )
        db.commit()
        db.info["tenant_id"] = 2
        yield db
    engine.dispose()


def _client_req(db: Session, method: str, path: str, json_body: dict | None = None):
    app = FastAPI()
    app.include_router(knowledge_routes.router, prefix="/api/knowledge")
    app.dependency_overrides[get_db] = lambda: db

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, json=json_body)

    return asyncio.run(run())


def test_is_publicly_shareable_knowledge_doc_requires_explicit_flag_and_license(library_db: Session):
    docs = {d.id: d for d in library_db.query(KnowledgeDocument).execution_options(include_all_tenants=True)}
    assert is_publicly_shareable_knowledge_doc(docs[1]) is True
    assert is_publicly_shareable_knowledge_doc(docs[3]) is False  # visibility=tenant_private
    assert is_publicly_shareable_knowledge_doc(docs[4]) is False  # sin metadata.public
    assert is_publicly_shareable_knowledge_doc(docs[5]) is False  # public sin licencia
    assert is_publicly_shareable_knowledge_doc(docs[6]) is False  # own_thesis aunque diga public
    assert is_publicly_shareable_knowledge_doc(docs[7]) is False  # personal_note
    assert is_publicly_shareable_knowledge_doc(docs[8]) is False  # personal_postmortem


def test_shared_library_api_dedupes_and_blocks_private_docs(library_db: Session):
    page_res = _client_req(library_db, "GET", "/api/knowledge/documents/page")
    assert page_res.status_code == 200
    page = page_res.json()
    assert page["scope"] == "shared"
    assert page["total"] == 1
    assert [d["title"] for d in page["items"]] == ["Berkshire Letter 2024"]
    assert page["items"][0]["shared"] is True

    search_res = _client_req(library_db, "GET", "/api/knowledge/documents/search?q=Berkshire")
    assert search_res.status_code == 200
    assert search_res.json()["scope"] == "shared"
    assert [d["title"] for d in search_res.json()["items"]] == ["Berkshire Letter 2024"]

    # Buscar un libro con derechos o nota privada en tenant vacío devuelve 0 resultados
    assert _client_req(library_db, "GET", "/api/knowledge/documents/search?q=Charlie").json()["items"] == []
    assert _client_req(library_db, "GET", "/api/knowledge/documents/search?q=Unmarked").json()["items"] == []

    # Detalle y fragmentos del documento público funcionan (solo lectura); mutaciones -> 404
    detail_pub = _client_req(library_db, "GET", "/api/knowledge/documents/1")
    assert detail_pub.status_code == 200 and detail_pub.json()["shared"] is True
    chunks_pub = _client_req(library_db, "GET", "/api/knowledge/documents/1/chunks")
    assert chunks_pub.status_code == 200 and len(chunks_pub.json()) == 1

    assert _client_req(library_db, "PATCH", "/api/knowledge/documents/1", {"ticker": "BRK-B"}).status_code == 404
    assert _client_req(library_db, "DELETE", "/api/knowledge/documents/1").status_code == 404
    assert _client_req(library_db, "POST", "/api/knowledge/documents/1/extract-principles").status_code == 404

    # Libros con derechos, cartas sin flag/licencia y notas/tesis privadas -> 404 siempre
    for blocked_id in (3, 4, 5, 6, 7, 8):
        assert _client_req(library_db, "GET", f"/api/knowledge/documents/{blocked_id}").status_code == 404
        assert _client_req(library_db, "GET", f"/api/knowledge/documents/{blocked_id}/chunks").status_code == 404


def test_shared_library_rag_chat_and_resolve_evidence_never_leak(library_db: Session):
    rows, mode = knowledge_chat.retrieve(library_db, "What does Buffett say about margin of safety?", scope="library")
    assert mode == "solo_texto"
    returned_doc_ids = {doc.id for _, doc in rows}
    assert returned_doc_ids <= {1, 2}
    assert returned_doc_ids & {3, 4, 5, 6, 7, 8} == set()

    # resolve_evidence(allow_shared_public=True) bloquea libros privados, docs sin flag y manual_upload
    resolved = bds.resolve_evidence(
        library_db,
        [
            "knowledge_chunk:101",
            "knowledge_chunk:103",
            "knowledge_chunk:104",
            "knowledge_chunk:105",
            "knowledge_chunk:106",
            "document_chunk:301",
            "document_chunk:302",
        ],
        allow_shared_public=True,
    )
    assert "knowledge_chunk:101" in resolved
    assert "document_chunk:301" in resolved
    for leaked in ("knowledge_chunk:103", "knowledge_chunk:104", "knowledge_chunk:105", "knowledge_chunk:106", "document_chunk:302"):
        assert leaked not in resolved


def test_own_tenant_documents_take_precedence_over_shared(library_db: Session):
    library_db.add(
        KnowledgeDocument(
            id=50,
            tenant_id=2,
            title="My Own Research Note",
            document_type="personal_note",
            status="ready",
            checksum="sha-t2-own",
            metadata_={},
        )
    )
    library_db.commit()

    page = knowledge_routes.documents_page(db=library_db)
    assert page.get("scope", "tenant") == "tenant"
    assert page["total"] == 1
    assert [d["title"] for d in page["items"]] == ["My Own Research Note"]
    assert page["items"][0]["shared"] is False


def test_documents_page_filters_by_type_and_language_before_pagination(library_db: Session):
    """Filtro Biblioteca en servidor: total filtrado != total biblioteca.

    Antes el filtro era local sobre la página de 20 en el frontend:
    «Libros» podía decir sin resultados habiendo libros en otra página.
    Y un filtro sin resultados con biblioteca propia no debe enseñar
    el catálogo compartido como si fuera propio.
    """
    library_db.add_all([
        KnowledgeDocument(id=60, tenant_id=2, title="Libro ES", document_type="book",
                          language="es", status="ready", checksum="sha-book-es", metadata_={}),
        KnowledgeDocument(id=61, tenant_id=2, title="Book EN", document_type="book",
                          language="en", status="ready", checksum="sha-book-en", metadata_={}),
        KnowledgeDocument(id=62, tenant_id=2, title="Carta ES", document_type="fund_letter",
                          language="es", status="ready", checksum="sha-letter-es", metadata_={}),
    ])
    library_db.commit()

    page = knowledge_routes.documents_page(document_type="book", language="es", db=library_db)
    assert [d["title"] for d in page["items"]] == ["Libro ES"]
    assert page["total"] == 1
    assert page["library_total"] == 3

    theses = knowledge_routes.documents_page(
        document_type="own_thesis,third_party_thesis", db=library_db,
    )
    assert theses["items"] == []
    assert theses["total"] == 0
    assert theses["library_total"] == 3


def test_shared_chunk_response_omits_private_locators_and_metadata(library_db: Session):
    chunk = library_db.scalar(select(KnowledgeChunk).where(KnowledgeChunk.knowledge_document_id == 1)
                              .execution_options(include_all_tenants=True))
    chunk.source_locator = {"storage_uri": "synthetic-private-object", "page": 2}
    chunk.metadata_ = {"parser_debug": "synthetic-private-debug"}
    library_db.commit()
    path = "/api/knowledge/documents/1/chunks"
    shared = _client_req(library_db, "GET", path).json()[0]
    assert shared["content"] == chunk.content
    assert shared["source_locator"] == {} and shared["metadata"] == {}
    library_db.info["tenant_id"] = 1
    own = _client_req(library_db, "GET", path).json()[0]
    assert own["source_locator"]["storage_uri"] == "synthetic-private-object"
    assert own["metadata"]["parser_debug"] == "synthetic-private-debug"

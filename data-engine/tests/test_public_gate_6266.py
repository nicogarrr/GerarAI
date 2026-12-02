"""Gate de licencia publica de #6266: cada condicion del gate tiene su test (solo tests).

Cada caso parametrizado rompe UNA sola condicion sobre un documento valido, de
modo que quitar esa condicion del gate hace fallar el caso.
"""

from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import knowledge as knowledge_routes
from app.core.database import get_db
from app.models import Document, DocumentChunk, KnowledgeChunk, KnowledgeDocument, Tenant
from app.models.entities import Base
from app.services import bottleneck_discovery_service as bds
from app.services import knowledge_chat
from app.services.knowledge_library_service import (
    PUBLIC_KNOWLEDGE_DOCUMENT_TYPES,
    KnowledgeLibraryService,
    is_publicly_shareable_knowledge_doc,
)

GOOD_META = {"public": True, "public_license": "cc-by"}


def _doc(document_type="fund_letter", metadata=GOOD_META):
    return SimpleNamespace(document_type=document_type, metadata_=metadata)


def test_gate_accepts_a_valid_document_of_every_public_type():
    for doc_type in sorted(PUBLIC_KNOWLEDGE_DOCUMENT_TYPES):
        assert is_publicly_shareable_knowledge_doc(_doc(doc_type)) is True


def test_gate_accepts_license_under_either_key_and_ignores_case_of_visibility():
    assert is_publicly_shareable_knowledge_doc(_doc(metadata={"public": True, "license": "mit"})) is True
    # public_license no-str cae a license
    assert is_publicly_shareable_knowledge_doc(
        _doc(metadata={"public": True, "public_license": 5, "license": "mit"})
    ) is True
    assert is_publicly_shareable_knowledge_doc(
        _doc(metadata={**GOOD_META, "visibility": "public"})
    ) is True


@pytest.mark.parametrize(
    "document",
    [
        pytest.param(_doc("research_memo"), id="tipo-no-listado"),
        pytest.param(_doc(""), id="tipo-vacio"),
        pytest.param(_doc(None), id="tipo-ausente"),
        pytest.param(_doc("own_thesis"), id="tipo-privado-own_thesis"),
        pytest.param(_doc("personal_note"), id="tipo-privado-personal_note"),
        pytest.param(_doc("personal_postmortem"), id="tipo-privado-personal_postmortem"),
        pytest.param(_doc(metadata=None), id="meta-none"),
        pytest.param(_doc(metadata="public"), id="meta-str"),
        pytest.param(_doc(metadata=["public"]), id="meta-lista"),
        pytest.param(_doc(metadata={}), id="meta-vacia"),
        pytest.param(_doc(metadata={"public_license": "cc-by"}), id="flag-ausente"),
        pytest.param(_doc(metadata={"public": False, "public_license": "cc-by"}), id="flag-false"),
        pytest.param(_doc(metadata={"public": None, "public_license": "cc-by"}), id="flag-none"),
        pytest.param(_doc(metadata={"public": "true", "public_license": "cc-by"}), id="flag-str-true"),
        pytest.param(_doc(metadata={"public": 1, "public_license": "cc-by"}), id="flag-entero-1"),
        pytest.param(_doc(metadata={"public": True}), id="sin-licencia"),
        pytest.param(_doc(metadata={"public": True, "public_license": ""}), id="licencia-vacia"),
        pytest.param(_doc(metadata={"public": True, "public_license": "   "}), id="licencia-blanca"),
        pytest.param(_doc(metadata={"public": True, "public_license": 123}), id="licencia-no-str"),
        pytest.param(_doc(metadata={"public": True, "license": None}), id="license-none"),
        pytest.param(_doc(metadata={**GOOD_META, "visibility": "tenant_private"}), id="visibilidad-privada"),
        pytest.param(_doc(metadata={**GOOD_META, "visibility": "  Tenant_Private "}), id="visibilidad-privada-mayus"),
    ],
)
def test_gate_rejects_when_any_single_condition_fails(document):
    assert is_publicly_shareable_knowledge_doc(document) is False


@pytest.mark.parametrize(
    ("source_type", "metadata", "expected"),
    [
        ("sec_filing", None, True),
        (" SEC_FILING ", None, True),
        ("manual_upload", None, False),
        (None, None, False),
        ("sec_filing", {"visibility": "tenant_private"}, False),
        ("sec_filing", {"visibility": " Tenant_Private "}, False),
        ("sec_filing", {"public": False}, False),
        ("manual_upload", {"public": True, "public_license": "cc-by"}, True),
        ("manual_upload", {"public": True, "license": "mit"}, True),
        ("manual_upload", {"public": True}, False),
        ("manual_upload", {"public": True, "public_license": "  "}, False),
        ("sec_filing", {"public": True}, True),  # sin licencia cae a la fuente listada
        ("manual_upload", {"public": "true", "public_license": "x"}, False),
        ("sec_filing", "no-dict", True),
    ],
)
def test_company_document_gate_for_shared_evidence(source_type, metadata, expected):
    doc = SimpleNamespace(source_type=source_type, metadata_=metadata)
    assert bds._is_public_company_document(doc) is expected


@pytest.fixture()
def lib():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        db.add_all([Tenant(id=1, external_id="owner"), Tenant(id=2, external_id="reader")])
        db.flush()
        specs = {
            # id: (tipo, metadata, collection_id, autor)
            1: ("fund_letter", GOOD_META, None, "Buffett"),
            2: ("book", GOOD_META, None, "Autor Libro"),
            3: ("book", {"visibility": "tenant_private"}, None, "X"),
            4: ("fund_letter", {"parser": "pypdf"}, None, "X"),
            5: ("fund_letter", {"public": True}, None, "X"),
            6: ("own_thesis", GOOD_META, None, "X"),
            7: ("research_memo", GOOD_META, None, "X"),
            8: ("fund_letter", {**GOOD_META, "visibility": "tenant_private"}, None, "X"),
            9: ("fund_letter", "no-dict", None, "X"),
        }
        db.info["tenant_id"] = 1
        for doc_id, (doc_type, meta, collection, author) in specs.items():
            db.add(KnowledgeDocument(
                id=doc_id, tenant_id=1, title=f"Doc {doc_id}", author=author, document_type=doc_type,
                status="ready", checksum=f"sha-{doc_id}", metadata_=meta, collection_id=collection,
                publication_date=date(2025, 1, doc_id),
            ))
        db.flush()
        for doc_id in specs:
            db.add(KnowledgeChunk(
                id=100 + doc_id, tenant_id=1, knowledge_document_id=doc_id, chunk_index=0,
                content=f"margin of safety contenido {doc_id}",
            ))
        db.commit()
        db.info["tenant_id"] = 2
        yield db
    engine.dispose()


def _get(db: Session, path: str):
    app = FastAPI()
    app.include_router(knowledge_routes.router, prefix="/api/knowledge")
    app.dependency_overrides[get_db] = lambda: db

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    return asyncio.run(run())


@pytest.mark.parametrize("document_id", [1, 2])
def test_shared_chunks_route_serves_public_documents_of_other_tenant(lib, document_id):
    res = _get(lib, f"/api/knowledge/documents/{document_id}/chunks")
    assert res.status_code == 200
    body = res.json()
    assert [c["knowledge_document_id"] for c in body] == [document_id]
    assert body[0]["content"] == f"margin of safety contenido {document_id}"


@pytest.mark.parametrize("document_id", [3, 4, 5, 6, 7, 8, 9, 999])
def test_shared_chunks_route_is_404_for_private_or_ungated_documents(lib, document_id):
    assert _get(lib, f"/api/knowledge/documents/{document_id}/chunks").status_code == 404


def test_own_private_document_chunks_still_served_to_its_owner(lib):
    lib.info["tenant_id"] = 1
    for document_id in (3, 6):
        res = _get(lib, f"/api/knowledge/documents/{document_id}/chunks")
        assert res.status_code == 200 and len(res.json()) == 1


def test_shared_chunks_respect_limit_and_offset(lib):
    lib.info["tenant_id"] = 1
    lib.add(KnowledgeChunk(id=500, tenant_id=1, knowledge_document_id=1, chunk_index=1, content="segundo"))
    lib.commit()
    lib.info["tenant_id"] = 2
    assert [c["content"] for c in KnowledgeLibraryService.get_shared_document_chunks(lib, 1, limit=1, offset=1)] == ["segundo"]
    assert len(KnowledgeLibraryService.get_shared_document_chunks(lib, 1, limit=10)) == 2


def test_without_tenant_nothing_is_shared(lib):
    lib.info.pop("tenant_id")
    assert KnowledgeLibraryService.get_shared_document_chunks(lib, 1) is None
    assert KnowledgeLibraryService._shared_public_documents(lib) == []
    assert bds.resolve_evidence(lib, ["knowledge_chunk:101"], allow_shared_public=True) == {}


def test_shared_catalog_lists_only_gated_documents(lib):
    ids = {d.id for d in KnowledgeLibraryService._shared_public_documents(lib)}
    assert ids == {1, 2}
    assert KnowledgeLibraryService.get_document(lib, 1)["shared"] is True
    for blocked in (3, 4, 5, 6, 7, 8, 9):
        assert KnowledgeLibraryService.get_document(lib, blocked) is None


def test_chat_fallback_serves_shared_public_chunks_without_collection(lib):
    rows, mode = knowledge_chat.retrieve(lib, "margin of safety", scope="library")
    assert mode == "solo_texto"
    assert {doc.id for _, doc in rows} == {1, 2}


def test_chat_with_collection_id_never_falls_back_to_shared(lib):
    rows, _ = knowledge_chat.retrieve(lib, "margin of safety", scope="library", collection_id=77)
    assert rows == []


def test_chat_shared_fallback_honors_scope_author_and_document_filters(lib):
    letters, _ = knowledge_chat.retrieve(lib, "margin of safety", scope="letters")
    assert {doc.id for _, doc in letters} == {1}
    by_author, _ = knowledge_chat.retrieve(lib, "margin of safety", scope="library", author="Autor Libro")
    assert {doc.id for _, doc in by_author} == {2}
    by_doc, _ = knowledge_chat.retrieve(lib, "margin of safety", scope="library", document_id=2)
    assert {doc.id for _, doc in by_doc} == {2}
    # un documento privado pedido por id no se rescata por el fallback compartido
    assert knowledge_chat.retrieve(lib, "margin of safety", scope="library", document_id=3)[0] == []


def test_chat_without_tenant_returns_no_data(lib):
    lib.info.pop("tenant_id")
    assert knowledge_chat.retrieve(lib, "margin of safety", scope="library") == ([], "sin_datos")


def test_shared_company_documents_resolve_only_public_sources(lib):
    lib.info["tenant_id"] = 1
    lib.add_all([
        Document(id=201, tenant_id=1, title="10-K", source_type="sec_filing", source_url="https://sec.example/10k"),
        Document(id=202, tenant_id=1, title="Broker", source_type="manual_upload", source_url="https://p.example/b"),
        Document(id=203, tenant_id=1, title="Lic", source_type="manual_upload", metadata_=GOOD_META),
        Document(id=204, tenant_id=1, title="Priv", source_type="sec_filing", metadata_={"visibility": "tenant_private"}),
    ])
    lib.flush()
    for doc_id in (201, 202, 203, 204):
        lib.add(DocumentChunk(id=300 + doc_id, tenant_id=1, document_id=doc_id, chunk_index=0, text=f"t{doc_id}"))
    lib.commit()
    lib.info["tenant_id"] = 2
    resolved = bds.resolve_evidence(
        lib, [f"document_chunk:{300 + i}" for i in (201, 202, 203, 204)], allow_shared_public=True
    )
    assert set(resolved) == {"document_chunk:501", "document_chunk:503"}
    # sin el flag compartido el otro tenant no ve nada
    assert bds.resolve_evidence(lib, ["document_chunk:501"]) == {}


def test_shared_knowledge_evidence_resolves_only_gated_documents(lib):
    ids = [f"knowledge_chunk:{100 + i}" for i in range(1, 10)]
    resolved = bds.resolve_evidence(lib, ids, allow_shared_public=True)
    # 3 privado, 4 sin flag, 5 sin licencia, 6 own_thesis, 7 tipo no listado,
    # 8 visibilidad privada, 9 meta no dict: ninguno sale.
    assert set(resolved) == {"knowledge_chunk:101", "knowledge_chunk:102"}
    assert bds.resolve_evidence(lib, ids) == {}

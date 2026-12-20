from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.search import router
from app.core.database import Base, get_db
from app.models import KnowledgeChunk, KnowledgeDocument, Tenant


def test_library_filters_apply_to_lexical_and_vector_candidates(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant = Tenant(external_id="library-filter-test", name="Prueba")
        db.add(tenant)
        db.flush()
        tenant_id = tenant.id
        ids = {}
        document_ids = {}
        for title, kind, language, text in [
            ("Carta española", "fund_letter", "es", "margen de seguridad"),
            ("Carta inglesa", "fund_letter", "en", "margen de seguridad"),
            ("Libro español", "book", "es", "margen de seguridad"),
            ("Carta española semántica", "fund_letter", "es", "valor intrínseco"),
            ("Libro vectorial", "book", "es", "valor fundamental"),
        ]:
            doc = KnowledgeDocument(tenant_id=tenant_id, title=title, document_type=kind, language=language)
            db.add(doc)
            db.flush()
            chunk = KnowledgeChunk(tenant_id=tenant_id, knowledge_document_id=doc.id, chunk_index=0, content=text)
            db.add(chunk)
            db.flush()
            ids[title] = chunk.id
            document_ids[title] = doc.id
        db.commit()

    def override():
        with Session(engine) as session:
            session.info["tenant_id"] = tenant_id
            yield session

    app = FastAPI()
    app.include_router(router, prefix="/search")
    app.dependency_overrides[get_db] = override
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    # Los resultados con tipos/idiomas ajenos agotan el top-K si Qdrant
    # corta antes de recibir la lista de documentos elegibles.
    noise = [{"entity_type": "knowledge_chunk", "entity_id": ids["Libro vectorial"], "score": 0.9}] * 160
    hit = {"entity_type": "knowledge_chunk", "entity_id": ids["Carta española semántica"], "score": 0.8}
    allowed = {document_ids["Carta española"], document_ids["Carta española semántica"]}

    def mock_search(_query, **kwargs):
        if set(kwargs.get("knowledge_document_ids") or ()) == allowed:
            return [hit]
        return (noise + [hit])[:kwargs["limit"]]

    with patch("app.services.rag.RAGIndex") as index:
        index.return_value.search.side_effect = mock_search
        with TestClient(app) as client:
            res = client.post("/search", json={
                "query": "margen de seguridad",
                "document_types": ["fund_letter"], "document_language": "es",
            })
    assert res.status_code == 200
    body = res.json()
    assert body["page_info"]["total_items"] == 2
    assert {r["title"] for r in body["items"]} == {"Carta española", "Carta española semántica"}


def test_vector_lento_no_reteniene_los_fragmentos_lexicos(monkeypatch):
    """La pata vectorial tiene deadline: el FTS ya calculado se devuelve.

    Regresion Biblioteca 2026-12-20: buscar por autor devolvia los
    documentos pero «no se pudieron cargar los fragmentos», porque la
    respuesta entera esperaba a embeber la consulta y a Qdrant (sin
    timeout) con la cola de indexado saturando la CPU.
    """
    import time

    import app.services.universal_search_service as search_service
    from app.services.universal_search_service import UniversalSearchService

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant = Tenant(external_id="vector-timeout-test", name="Prueba")
        db.add(tenant)
        db.flush()
        db.info["tenant_id"] = tenant.id
        doc = KnowledgeDocument(
            tenant_id=tenant.id, title="Cartas de una autora",
            author="Autora Ejemplo", document_type="fund_letter", status="ready",
        )
        db.add(doc)
        db.flush()
        db.add(KnowledgeChunk(
            tenant_id=tenant.id, knowledge_document_id=doc.id, chunk_index=0,
            content="El margen de seguridad protege al inversor paciente.",
        ))
        db.commit()
        monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
        monkeypatch.setattr(search_service, "VECTOR_SEARCH_TIMEOUT_SECONDS", 0.05)

        def slow_search(*_args, **_kwargs):
            time.sleep(0.6)
            return []

        with patch("app.services.rag.RAGIndex") as index:
            index.return_value.search.side_effect = slow_search
            started = time.monotonic()
            result = UniversalSearchService().search(
                db, "Autora Ejemplo", entity_types={"knowledge_chunk"},
                statuses={"ready"},
            )
            elapsed = time.monotonic() - started
    assert elapsed < 0.45
    assert [row["title"] for row in result["results"]] == ["Cartas de una autora"]
    assert result["retrieval"]["mode"] == "lexical_only"
    assert result["retrieval"]["vector_status"] == "unavailable:TimeoutError"

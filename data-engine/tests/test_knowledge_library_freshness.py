"""Frescura visible de /knowledge (W-G7): fecha de ingesta, nº de chunks,
indice RAG y distintivo de desactualizado.

Sin migracion: la fecha de ingesta ES created_at (la fila se crea en
ingest_bytes) y los chunks se cuentan desde KnowledgeChunk. Los tests usan
SQLite en memoria, como test_knowledge_chat_retrieval.py.
"""

from datetime import date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.entities import Base
from app.services.knowledge_library_service import (
    STALE_AFTER_DAYS,
    KnowledgeLibraryService,
    document_freshness,
)


def _db():
    db = Session(create_engine("sqlite://"))
    Base.metadata.create_all(db.get_bind())
    db.info["tenant_id"] = 1
    return db


def _doc(db, *, doc_type="fund_letter", publication_date=None, created_at=None, ticker=None):
    doc = KnowledgeDocument(
        tenant_id=1,
        title="Doc",
        author="Autor",
        document_type=doc_type,
        status="ready",
        publication_date=publication_date,
        ticker=ticker,
    )
    if created_at is not None:
        doc.created_at = created_at
    db.add(doc)
    db.flush()
    return doc


def _chunks(db, doc, *, total=3, indexed=2):
    for index in range(total):
        db.add(
            KnowledgeChunk(
                tenant_id=1,
                knowledge_document_id=doc.id,
                chunk_index=index,
                content=f"fragmento {index} con contenido suficiente",
                qdrant_point_id=f"point-{doc.id}-{index}" if index < indexed else None,
            )
        )
    db.commit()


def test_ingested_at_es_created_at_y_no_se_inventa():
    db = _db()
    created = datetime(2024, 3, 5, 10, 0, 0)
    doc = _doc(db, created_at=created)
    fresh = document_freshness(doc)
    assert fresh["ingested_at"] == created
    assert KnowledgeLibraryService.document_dict(doc)["ingested_at"] == created


def test_carta_vieja_es_desactualizada_y_libro_viejo_no():
    old = date(2010, 1, 1)
    assert document_freshness(
        _doc(_db(), doc_type="fund_letter", publication_date=old)
    )["stale"] is True
    assert document_freshness(
        _doc(_db(), doc_type="book", publication_date=old)
    )["stale"] is False
    assert document_freshness(
        _doc(_db(), doc_type="own_thesis", publication_date=old)
    )["stale"] is True
    assert document_freshness(
        _doc(_db(), doc_type="personal_note", publication_date=old)
    )["stale"] is False


def test_carta_reciente_no_es_desactualizada():
    recent = date.today()
    assert document_freshness(
        _doc(_db(), doc_type="fund_letter", publication_date=recent)
    )["stale"] is False


def test_sin_fecha_de_publicacion_la_referencia_es_la_ingesta():
    db = _db()
    old_ingest = _doc(db, doc_type="sector_report", created_at=datetime(2015, 1, 1))
    fresh = document_freshness(old_ingest)
    assert fresh["stale"] is True
    assert fresh["stale_reference_date"] == date(2015, 1, 1)
    recent_ingest = _doc(db, doc_type="sector_report", created_at=datetime.now())
    assert document_freshness(recent_ingest)["stale"] is False


def test_umbral_de_caducidad_en_dias():
    # Justo en el limite no caduca; un dia mas, si.
    from datetime import timedelta

    today = date.today()
    limit = today - timedelta(days=STALE_AFTER_DAYS)
    assert document_freshness(
        _doc(_db(), doc_type="article", publication_date=limit), today=today
    )["stale"] is False
    assert document_freshness(
        _doc(_db(), doc_type="article", publication_date=limit - timedelta(days=1)),
        today=today,
    )["stale"] is True


def test_chunk_count_y_rag_indexados_se_cuentan_desde_los_chunks():
    db = _db()
    doc = _doc(db)
    _chunks(db, doc, total=3, indexed=2)
    freshness = KnowledgeLibraryService._documents_freshness(db, [doc])
    assert freshness[doc.id]["chunk_count"] == 3
    assert freshness[doc.id]["rag_indexed_chunks"] == 2
    # La coleccion es la del indice de busqueda que responde (RAGIndex),
    # no la del RAG de conocimiento v2 (knowledge_rag, e5-large), que es un
    # sistema aparte y apagado por defecto.
    assert freshness[doc.id]["rag_collection"] == "portfolio_research_documents"
    serialized = KnowledgeLibraryService.document_dict(doc, freshness=freshness)
    assert serialized["chunk_count"] == 3
    assert serialized["rag_indexed_chunks"] == 2
    assert serialized["rag_collection"] == "portfolio_research_documents"
    assert serialized["ingested_at"] == doc.created_at
    assert serialized["stale"] is False


def test_stale_sobrevive_al_camino_serializado():
    """Un documento viejo llega stale=True hasta document_dict: un stale
    siempre-false en _documents_freshness o en la serializacion rompe este
    test (el test de contadores solo ve un documento reciente)."""
    db = _db()
    doc = _doc(db, publication_date=date(2015, 1, 1))
    _chunks(db, doc)
    freshness = KnowledgeLibraryService._documents_freshness(db, [doc])
    serialized = KnowledgeLibraryService.document_dict(doc, freshness=freshness)
    assert serialized["stale"] is True
    assert serialized["stale_reference_date"] == date(2015, 1, 1)


def test_sin_mapa_de_frescura_los_contadores_quedan_sin_calcular_no_en_cero():
    db = _db()
    doc = _doc(db)
    _chunks(db, doc, total=2, indexed=2)
    serialized = KnowledgeLibraryService.document_dict(doc)
    assert serialized["chunk_count"] is None
    assert serialized["rag_indexed_chunks"] is None


def test_get_document_incluye_frescura():
    db = _db()
    doc = _doc(db)
    _chunks(db, doc, total=4, indexed=1)
    got = KnowledgeLibraryService.get_document(db, doc.id)
    assert got is not None
    assert got["chunk_count"] == 4
    assert got["rag_indexed_chunks"] == 1
    assert got["rag_collection"] == "portfolio_research_documents"
    assert got["ingested_at"] is not None

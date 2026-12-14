"""Estado honesto de la Biblioteca (auditoria 2026-12-14).

14 colecciones / 850 documentos: Howard Marks figuraba «lista» con
0 de 998 fragmentos buscables y la extraccion fallida, habia 3.194
fragmentos pendientes y 2 documentos sin texto, y nada de eso se veia
salvo recorriendo paginas. El ``status`` persistido no cambia (lo usan
lector y extraccion); el derivado ``display_status`` dice la verdad y
``library_index_totals`` agrega toda la biblioteca del tenant.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.entities import Base
from app.services.knowledge_library_service import (
    KnowledgeLibraryService,
    document_display_status,
    pending_chunk_count,
)


def _db():
    db = Session(create_engine("sqlite://"))
    Base.metadata.create_all(db.get_bind())
    db.info["tenant_id"] = 1
    return db


def _doc(db, *, tenant_id=1, title="Doc", status="ready", chunks=0, indexed=0):
    doc = KnowledgeDocument(
        tenant_id=tenant_id, title=title, document_type="book", status=status
    )
    db.add(doc)
    db.flush()
    for index in range(chunks):
        db.add(
            KnowledgeChunk(
                tenant_id=tenant_id,
                knowledge_document_id=doc.id,
                chunk_index=index,
                content=f"fragmento {index} con contenido suficiente",
                qdrant_point_id=f"point-{doc.id}-{index}" if index < indexed else None,
            )
        )
    db.commit()
    return doc


def test_lista_solo_si_todo_es_buscable():
    assert document_display_status("ready", 998, 998) == "ready"
    # El caso Howard Marks de la auditoria: nunca mas «lista».
    assert document_display_status("ready", 998, 0) == "not_searchable"
    assert document_display_status("ready", 998, 12) == "partially_searchable"
    assert document_display_status("ready", 0, 0) == "no_text"
    assert document_display_status("ready", None, None) == "index_unknown"
    # Estados persistidos no-ready se respetan tal cual.
    assert document_display_status("failed", 10, 0) == "failed"
    assert document_display_status("pending", 0, 0) == "pending"
    assert pending_chunk_count(998, 0) == 998
    assert pending_chunk_count(10, 10) == 0
    assert pending_chunk_count(None, 0) is None


def test_document_dict_expone_display_status_y_pendientes():
    db = _db()
    doc = _doc(db, chunks=3, indexed=0)
    freshness = KnowledgeLibraryService._documents_freshness(db, [doc])
    serialized = KnowledgeLibraryService.document_dict(doc, freshness=freshness)
    assert serialized["status"] == "ready"  # persistido, sin tocar
    assert serialized["display_status"] == "not_searchable"
    assert serialized["pending_chunks"] == 3
    sin_conteos = KnowledgeLibraryService.document_dict(doc)
    assert sin_conteos["display_status"] == "index_unknown"
    assert sin_conteos["pending_chunks"] is None


def test_totales_de_toda_la_biblioteca_solo_del_tenant():
    db = _db()
    _doc(db, title="No buscable", chunks=5, indexed=0)
    _doc(db, title="Parcial", chunks=4, indexed=1)
    _doc(db, title="Lista", chunks=2, indexed=2)
    _doc(db, title="Sin texto", chunks=0, indexed=0)
    _doc(db, tenant_id=2, title="Otro tenant", chunks=7, indexed=0)
    totals = KnowledgeLibraryService.library_index_totals(db)
    assert totals == {
        "documents": 4,
        "chunks": 11,
        "indexed_chunks": 3,
        "pending_chunks": 8,
        "documents_without_text": 1,
        "documents_not_fully_searchable": 2,
    }

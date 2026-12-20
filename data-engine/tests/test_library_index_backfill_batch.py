"""Lote seguro de backfill de Biblioteca (botón «Indexar ahora»).

El aviso de fragmentos pendientes no tenía salida en la app. El lote que
lo repara acota documentos y fragmentos a re-embeber, garantiza progreso
con un documento mayor que el tope y nunca borra el índice (eso lo hace
``backfill_missing_documents``, no ``rebuild_tenant``).
"""

from __future__ import annotations

import pytest

from app.services.rag import select_backfill_batch

CANDIDATES = [
    ("knowledge", 1, 998),
    ("knowledge", 2, 120),
    ("document", 3, 80),
    ("knowledge", 4, 50),
]


def test_sin_limites_entra_todo_en_orden():
    assert select_backfill_batch(CANDIDATES) == CANDIDATES


def test_tope_de_documentos():
    assert select_backfill_batch(CANDIDATES, limit_documents=2) == CANDIDATES[:2]


def test_tope_de_fragmentos_no_parte_documentos():
    batch = select_backfill_batch(CANDIDATES[1:], limit_chunks=200)
    assert batch == CANDIDATES[1:3]


def test_documento_mayor_que_el_tope_entra_solo_y_hace_progreso():
    # Sin esto, el documento de 998 bloquearía el lote para siempre.
    batch = select_backfill_batch(CANDIDATES, limit_chunks=300)
    assert batch == CANDIDATES[:1]


def test_limites_invalidos_rechazados():
    with pytest.raises(ValueError):
        select_backfill_batch(CANDIDATES, limit_documents=0)
    with pytest.raises(ValueError):
        select_backfill_batch(CANDIDATES, limit_chunks=0)


def test_el_que_no_cabe_se_salta_y_entra_uno_menor_detras():
    # Antes el lote cortaba en el primer documento que no cabía y el
    # presupuesto quedaba sin usar aunque detrás hubiera uno pequeño.
    candidates = [("knowledge", 1, 120), ("knowledge", 2, 150), ("knowledge", 3, 50)]
    assert select_backfill_batch(candidates, limit_chunks=200) == [candidates[0], candidates[2]]


def test_parse_exclude_aparta_solo_pares_validos():
    from app.api.routes.knowledge import _parse_backfill_exclude

    assert _parse_backfill_exclude("knowledge:12,document:3") == {
        ("knowledge", 12),
        ("document", 3),
    }
    assert _parse_backfill_exclude("basura,knowledge:x,otro:1,knowledge:") == set()
    assert _parse_backfill_exclude("") == set()


def test_backfill_solo_embebe_faltantes_y_acota_el_documento(monkeypatch):
    """Un parcial grande no re-embebe lo indexado ni entra entero de golpe.

    Antes cada lote re-embebia el documento completo: con miles de
    pendientes y documentos grandes, una llamada sincrona agotaba el
    presupuesto del cliente, el drenaje paraba y el candado del lote
    vivo bloqueaba la siguiente pulsacion.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.core.database import Base
    from app.models import KnowledgeChunk, KnowledgeDocument, Tenant
    from app.services.rag import RAGIndex

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    embedded: list[str] = []
    upserted: list = []

    class FakeClient:
        def upsert(self, *, collection_name, points):
            upserted.extend(points)

    index = RAGIndex()
    monkeypatch.setattr(
        index, "_dense_vectors",
        lambda texts: embedded.extend(texts) or [[0.1] * index._dims() for _ in texts],
    )
    monkeypatch.setattr(index, "client", lambda: FakeClient())
    monkeypatch.setattr(index, "_ensure_collection", lambda _client: None)
    monkeypatch.setattr(index, "_hybrid_wanted", lambda _hybrid: False)

    with Session(engine) as db:
        tenant = Tenant(external_id="backfill-missing-test", name="Prueba")
        db.add(tenant)
        db.flush()
        db.info["tenant_id"] = tenant.id
        doc = KnowledgeDocument(
            tenant_id=tenant.id, title="Libro parcial",
            document_type="book", status="ready",
        )
        db.add(doc)
        db.flush()
        for i in range(5):
            db.add(KnowledgeChunk(
                tenant_id=tenant.id, knowledge_document_id=doc.id, chunk_index=i,
                content=f"fragmento {i}",
                qdrant_point_id=f"point-{i}" if i < 3 else None,
            ))
        db.commit()

        first = index.backfill_missing_documents(db, limit_documents=10, limit_chunks=1)
        assert first["chunks_indexed"] == 1
        assert first["knowledge_chunks_missing_after"] == 1
        second = index.backfill_missing_documents(db, limit_documents=10, limit_chunks=300)
        assert second["chunks_indexed"] == 1
        assert second["knowledge_chunks_missing_after"] == 0
    # Solo los dos faltantes se embebieron, nunca los tres ya indexados.
    assert embedded == ["fragmento 3", "fragmento 4"]
    assert len(upserted) == 2

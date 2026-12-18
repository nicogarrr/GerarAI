"""CBR-03/04: completitud por documento y drenaje reanudable de Biblioteca.

El hueco: ``complete`` exigía cero fuentes ``failed``/pendientes de
Biblioteca, así que un fallo de una versión anterior, un documento sin
texto o un ``processing`` abandonado lo bloqueaban para siempre y el
aviso de búsqueda parcial no podía apagarse aunque el drenaje hubiera
terminado. Y nada reencolaba documentos sin fuente, fallidos o
abandonados: el drenaje se paraba en silencio.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.knowledge_rag import KnowledgeRagSource
from app.services.knowledge_rag.completeness import (
    LibrarySourceState,
    classify_library_completeness,
    library_completeness,
)
from app.services.knowledge_rag.library_index import drain_library_index, queue_library_document

NOW = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)
FRESH = NOW - timedelta(minutes=5)
STALE = NOW - timedelta(hours=3)


def _classify(ready, with_chunks, sources):
    return classify_library_completeness(
        ready_ids=set(ready), with_chunks_ids=set(with_chunks), sources=sources, now=NOW,
    )


def _source(document_id, status, *, error=None, updated_at=FRESH):
    return LibrarySourceState(document_id=document_id, status=status, error=error, updated_at=updated_at)


def test_complete_cuando_todo_indexado_o_sin_texto():
    # Los 2 documentos sin texto extraíble no bloquean: son no-indexables
    # con motivo, no pendientes eternos.
    result = _classify([1, 2, 3], [1], [_source(1, "indexed")])
    assert result["complete"] is True
    assert result["documents_indexed"] == 1
    assert result["non_indexable_document_ids"] == [2, 3]
    assert result["non_indexable_reasons"] == {2: "no_extractable_text", 3: "no_extractable_text"}
    assert result["actionable_document_ids"] == []


def test_fallo_superado_y_fuente_de_documento_retirado_no_bloquean():
    result = _classify(
        [1], [1],
        [
            _source(1, "indexed"),
            _source(1, "failed", error="RuntimeError: snapshot anterior"),
            _source(99, "failed", error="documento retirado"),
            _source(98, "queued", updated_at=STALE),
        ],
    )
    assert result["complete"] is True
    assert result["superseded_library_sources"] == 1
    assert result["stale_library_sources"] == 2
    assert result["library_sources_failed"] == 0


def test_pendiente_abandonado_superado_por_indexado_no_bloquea():
    # Entrega perdida de un snapshot viejo + versión vigente indexada:
    # nadie va a ejecutar el abandonado; no puede bloquear para siempre.
    result = _classify([1], [1], [_source(1, "indexed"), _source(1, "processing", updated_at=STALE)])
    assert result["complete"] is True
    assert result["superseded_library_sources"] == 1
    assert result["actionable_document_ids"] == []


def test_pendiente_fresco_bloquea_aunque_haya_indexado_anterior():
    result = _classify([1], [1], [_source(1, "indexed"), _source(1, "queued")])
    assert result["complete"] is False
    assert result["pending_document_ids"] == [1]
    assert result["actionable_document_ids"] == []  # trabajo vivo: no duplicar


def test_accionables_sin_fuente_fallido_y_abandonado():
    result = _classify(
        [1, 2, 3, 4], [1, 2, 3, 4],
        [
            _source(2, "failed", error="ConnectionError: qdrant"),
            _source(3, "processing", updated_at=STALE),
            _source(4, "queued"),
        ],
    )
    assert result["complete"] is False
    assert result["missing_source_document_ids"] == [1]
    assert result["failed_document_ids"] == [2]
    assert result["abandoned_document_ids"] == [3]
    assert result["pending_document_ids"] == [3, 4]
    assert result["actionable_document_ids"] == [1, 3, 2]  # sin fuente, abandonado (3 h), fallido reciente
    # Compatibilidad #9952: missing = con fragmentos y sin indexar.
    assert result["missing_document_ids"] == [1, 2, 3, 4]


def test_sin_chunks_producidos_es_no_indexable_no_fallo_eterno():
    result = _classify(
        [1], [1],
        [_source(1, "failed", error="ValueError: no chunks produced from the document")],
    )
    assert result["complete"] is True
    assert result["documents_non_indexable"] == 1
    assert result["actionable_document_ids"] == []


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info.update(tenant_id=1, user_id="fixture-operator")
    yield session
    session.close()


@pytest.fixture
def sent(monkeypatch):
    dispatched: list[int] = []
    import app.workers.knowledge_rag_actors as actors

    monkeypatch.setattr(
        actors.ingest_knowledge_source, "send", lambda sid, **_k: dispatched.append(sid)
    )
    monkeypatch.setattr(
        "app.services.knowledge_rag.runtime.get_settings",
        lambda: SimpleNamespace(knowledge_rag_enabled=True),
    )
    return dispatched


def _doc(db, title, *, chunk_text: str | None = "Texto buscable sobre margen de seguridad."):
    doc = KnowledgeDocument(
        tenant_id=1, title=title, author="Autor", document_type="book", status="ready"
    )
    db.add(doc)
    db.flush()
    if chunk_text is not None:
        db.add(KnowledgeChunk(
            tenant_id=1, knowledge_document_id=doc.id, chunk_index=0,
            content=chunk_text, page_number=1,
        ))
    db.commit()
    return doc


def test_drenaje_reencola_accionables_sin_duplicar_y_marca_sin_texto(db, sent):
    missing = _doc(db, "Sin fuente")
    failed = _doc(db, "Fallido")
    assert queue_library_document(db, failed.id) == "queued"
    source = db.scalar(select(KnowledgeRagSource))
    source.status = "failed"
    source.error = "ConnectionError: qdrant"
    db.commit()
    whitespace = _doc(db, "Solo espacios", chunk_text="   \n  ")
    no_text = _doc(db, "Sin fragmentos", chunk_text=None)
    sent.clear()

    result = drain_library_index(db, limit=25)
    assert result["actionable_before"] == 3
    assert result["attempted"] == 3
    assert result["outcomes"] == {"queued": 2, "non_indexable": 1}
    assert len(sent) == 2

    after = library_completeness(db, 1)
    assert after["pending_document_ids"] == sorted([missing.id, failed.id])
    assert after["non_indexable_document_ids"] == sorted([whitespace.id, no_text.id])
    assert after["complete"] is False  # quedan dos pendientes frescos

    # Reanudar no duplica trabajo vivo: ya no hay accionables.
    again = drain_library_index(db, limit=25)
    assert again["actionable_before"] == 0
    assert again["attempted"] == 0
    assert len(sent) == 2


def test_drenaje_reencola_queued_abandonado(db, sent):
    doc = _doc(db, "Entrega perdida")
    assert queue_library_document(db, doc.id) == "queued"
    # Fresco: no se duplica.
    assert queue_library_document(db, doc.id) == "already_queued"
    assert len(sent) == 1
    source = db.scalar(select(KnowledgeRagSource))
    source.updated_at = datetime.now(UTC) - timedelta(hours=3)
    db.commit()

    result = drain_library_index(db, limit=25)
    assert result["outcomes"] == {"queued": 1}
    assert len(sent) == 2
    assert library_completeness(db, 1)["pending_document_ids"] == [doc.id]


def test_accionables_ordenados_por_ultimo_intento_no_por_id():
    # Bloqueo de cabecera: con orden por id, el documento 1 (recién
    # fallado) encabezaba cada lote y el resto no se intentaba nunca.
    # Sin fuente primero; después, el intento más antiguo primero.
    result = _classify(
        [1, 2, 3, 4], [1, 2, 3, 4],
        [
            _source(1, "failed", error="ConnectionError: qdrant", updated_at=FRESH),
            _source(2, "failed", error="ConnectionError: qdrant", updated_at=NOW - timedelta(hours=5)),
            _source(4, "processing", updated_at=STALE),
        ],
    )
    assert result["actionable_document_ids"] == [3, 2, 4, 1]
    assert result["missing_source_document_ids"] == [3]
    assert result["failed_document_ids"] == [1, 2]
    assert result["abandoned_document_ids"] == [4]


def test_drenaje_aparta_excluidos_y_mide_accionables_despues(db, sent):
    first = _doc(db, "Apartado uno")
    second = _doc(db, "Apartado dos")
    third = _doc(db, "Intentado")
    result = drain_library_index(db, limit=25, exclude_document_ids=[first.id, second.id, 999_999])
    assert result["actionable_before"] == 3
    assert result["excluded_document_ids"] == [first.id, second.id]
    assert result["attempted_document_ids"] == [third.id]
    assert result["progressed_document_ids"] == [third.id]
    assert result["unprogressed_document_ids"] == []
    assert result["actionable_after"] == 2
    assert result["complete_after"] is False
    # Los dos que quedan están apartados en esta pasada: nada más que
    # intentar hasta la siguiente, aunque sigan accionables.
    assert result["has_more"] is False
    assert len(sent) == 1


def test_drenaje_rota_al_que_acaba_de_fallar(db, sent):
    recent = _doc(db, "Falló hace nada")
    old = _doc(db, "Falló hace horas")
    for doc, when in ((recent, datetime.now(UTC)), (old, datetime.now(UTC) - timedelta(hours=5))):
        assert queue_library_document(db, doc.id) == "queued"
        source = db.scalars(select(KnowledgeRagSource)).all()[-1]
        source.status = "failed"
        source.error = "ConnectionError: qdrant"
        source.updated_at = when
        db.commit()
    sent.clear()
    # Lote de uno: toca el intento más antiguo, no el id menor.
    result = drain_library_index(db, limit=1)
    assert result["attempted_document_ids"] == [old.id]
    assert result["outcomes"] == {"queued": 1}
    assert result["has_more"] is True


def test_pasada_de_drenaje_avanza_tras_un_sin_progreso(db, sent, monkeypatch):
    import app.services.knowledge_rag.library_index as library_index

    blocked = _doc(db, "Siempre falla al despachar")
    behind = _doc(db, "Detrás del bloqueado")
    monkeypatch.setattr(
        library_index, "queue_library_document",
        lambda _db, doc_id: "failed" if doc_id == blocked.id else "queued",
    )
    first = drain_library_index(db, limit=1)
    assert first["attempted_document_ids"] == [blocked.id]
    assert first["unprogressed_document_ids"] == [blocked.id]
    assert first["next_exclude_document_ids"] == [blocked.id]
    assert first["has_more"] is True
    # La siguiente llamada de la pasada aparta el bloqueado y llega al
    # documento de detrás en vez de reintentar la cabecera.
    second = drain_library_index(
        db, limit=1, exclude_document_ids=first["next_exclude_document_ids"]
    )
    assert second["attempted_document_ids"] == [behind.id]
    assert second["progressed_document_ids"] == [behind.id]


def test_entrega_duplicada_ya_indexada_no_reindexa(db, sent):
    # Ack perdido / doble despacho: la segunda entrega llega con la fuente
    # ya ``indexed`` y el mismo snapshot. Reentrar pagaba el escaneo de
    # payloads y la reescritura de padres en la cola que drena; la via de
    # fichero ya descartaba ``already_indexed`` y la de biblioteca no.
    from app.services.knowledge_rag.library_index import index_library_document

    doc = _doc(db, "Ya indexado")
    assert queue_library_document(db, doc.id) == "queued"
    source = db.scalar(select(KnowledgeRagSource))
    source.status = "indexed"
    db.commit()

    class _Explota:
        def __getattr__(self, name):
            raise AssertionError(f"no debe tocarse el pipeline: {name}")

    result = index_library_document(
        db, source, SimpleNamespace(),
        store=_Explota(), embedder=_Explota(), counter=_Explota(),
    )
    assert result == {
        "status": "skipped", "reason": "already_indexed", "source_id": source.id,
    }
    db.expire_all()
    assert db.get(KnowledgeRagSource, source.id).status == "indexed"

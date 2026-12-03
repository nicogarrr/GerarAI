"""Con el vectorial ON y 0 contextos, la biblioteca cae a la ruta lexica (SQL).

Prod va hoy con CAVAAI_ENABLE_VECTOR_CHAT=0 por defecto: es blindaje, no urgencia.
La puerta de deploy exporta =1 con Qdrant vacio en tests."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, KnowledgeChunk, KnowledgeDocument
from app.services.library_context import retrieve_library_context
from app.services.rag import RAGIndex

PAD = "Texto de relleno sobre la gestion del fondo y su historia. " * 30
RETURNS = "Rentabilidad desde su inicio en julio de 2017: el fondo acumula un +202%, un 13,6% anual."
QUESTION = "¿Cuánto ha rentado Numantia desde su inicio?"


@pytest.fixture()
def db():
    session = Session(create_engine("sqlite://"))
    Base.metadata.create_all(session.get_bind())
    session.info["tenant_id"] = 1
    doc = KnowledgeDocument(
        tenant_id=1, title="Numantia Patrimonio - Carta 2025", author="Numantia Patrimonio",
        document_type="fund_letter", status="ready",
    )
    session.add(doc)
    session.flush()
    session.add(KnowledgeChunk(
        tenant_id=1, knowledge_document_id=doc.id, chunk_index=0, content=PAD + RETURNS, page_number=1,
        qdrant_point_id="safe-point",
    ))
    session.commit()
    session.info["chunk_id"] = session.query(KnowledgeChunk).one().id
    return session


def test_vectorial_sin_hits_cae_a_lexico(db, monkeypatch):
    monkeypatch.setattr(RAGIndex, "search", lambda *a, **k: [])
    rows = retrieve_library_context(db, QUESTION, vector=True, lexical_fallback=True)
    assert rows and "+202%" in rows[0]["text"]


def test_vectorial_que_falla_cae_a_lexico(db, monkeypatch):
    def unavailable(*a, **k):
        raise RuntimeError("qdrant caido")

    monkeypatch.setattr(RAGIndex, "search", unavailable)
    rows = retrieve_library_context(db, QUESTION, vector=True, lexical_fallback=True)
    assert rows and "+202%" in rows[0]["text"]


def test_vectorial_con_hits_no_mezcla_lexico(db, monkeypatch):
    chunk_id = db.info["chunk_id"]
    monkeypatch.setattr(RAGIndex, "search", lambda *a, **k: [
        {"entity_type": "knowledge_chunk", "entity_id": chunk_id, "point_id": "safe-point"}])
    import app.services.library_context as lib

    def boom(*a, **k):
        raise AssertionError("no debe consultar el lexico si el vectorial trajo contextos")

    monkeypatch.setattr(lib, "lexical_library_context", boom)
    assert retrieve_library_context(db, QUESTION, vector=True, lexical_fallback=True)


def test_fallback_respeta_tenant_y_charla(db, monkeypatch):
    monkeypatch.setattr(RAGIndex, "search", lambda *a, **k: [])
    assert retrieve_library_context(db, "hola", vector=True, lexical_fallback=True) == []
    db.info["tenant_id"] = 2
    assert retrieve_library_context(db, QUESTION, vector=True, lexical_fallback=True) == []


def test_sin_lexical_fallback_el_vectorial_vacio_sigue_vacio(db, monkeypatch):
    # Contexto de tesis (thesis_context) no pide el respaldo: comportamiento previo.
    monkeypatch.setattr(RAGIndex, "search", lambda *a, **k: [])
    assert retrieve_library_context(db, QUESTION, vector=True) == []
    assert retrieve_library_context(db, QUESTION, vector=False)


def test_el_chat_pide_el_respaldo_lexical(db, monkeypatch):
    import app.services.chat_service as chat

    seen = {}

    def spy(db, question, **kwargs):
        seen.update(kwargs)
        return []

    monkeypatch.setattr(chat, "retrieve_library_context", spy)
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_CHAT", "1")
    chat.ChatService(provider=object())._deterministic_answer(db, QUESTION, "portfolio", None)  # type: ignore[arg-type]
    assert seen.get("lexical_fallback") is True and seen.get("vector") is True

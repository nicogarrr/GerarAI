"""Frontera unificada: v2 verificado primero, legacy despues, lexico al final.

Dobles hermeticos (sin modelos ni Qdrant): cada pata se inyecta.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, KnowledgeChunk, KnowledgeDocument
from app.services.unified_retrieval import (
    RetrievedPassage,
    UnifiedResult,
    retrieve_unified,
    to_library_row,
)


def _v2(text="El margen de seguridad protege contra el error.", label="kr:abc"):
    return RetrievedPassage(
        origin="knowledge_rag_v2", text=text, title="Carta 1990", author="Buffett",
        label=label, verified=True, verification="citation_hash",
        scores={"rrf": 0.05}, source_id=7, point_id="abc",
    )


def _legacy(text="El margen de seguridad protege contra el error.", entity_id=3):
    return RetrievedPassage(
        origin="legacy_vector", text=text, title="Carta 1990",
        label=f"kc:{entity_id}", verified=False, verification="qdrant_payload",
        entity_id=entity_id, point_id="point-3", knowledge_document_id=9,
        chunk_index=0, page_number=1,
    )


def _lexical(text="Texto lexico sobre el margen de seguridad."):
    return RetrievedPassage(
        origin="lexical", text=text, title="Carta 1990", label="kc:5",
        verified=False, verification="sql_lexical", entity_id=5,
    )


def test_v2_primero_y_dedup_entre_patas():
    """El mismo texto en v2 y legacy se sirve una sola vez, desde v2."""
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([_v2()], 0),
        legacy_search=lambda q, t, n: [_legacy()],
        lexical_search=lambda q, n: [_lexical()],
        include_lexical=True,
    )
    assert not result.abstain
    assert [p.origin for p in result.passages] == ["knowledge_rag_v2", "lexical"]
    assert result.passages[0].verified is True
    assert result.passages[0].verification == "citation_hash"
    assert result.origins == ["knowledge_rag_v2", "lexical"]


def test_sin_pasajes_abstencion_con_nota():
    result = retrieve_unified(
        "pregunta sin respuesta",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([], 0),
        legacy_search=lambda q, t, n: [],
        lexical_search=lambda q, n: [],
    )
    assert result.abstain
    assert result.passages == []
    assert any("abstenerse" in note for note in result.notes)


def test_pata_caida_no_tumba_la_consulta():
    def _boom(q, t, n):
        raise ConnectionError("qdrant caido")

    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=_boom,
        legacy_search=lambda q, t, n: [_legacy()],
        lexical_search=lambda q, n: [],
    )
    assert not result.abstain
    assert result.passages[0].origin == "legacy_vector"
    assert any("knowledge_rag_v2 no disponible" in note for note in result.notes)


def test_citas_descartadas_por_no_verificar_se_cuentan():
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([_v2()], 2),
        legacy_search=lambda q, t, n: [],
        lexical_search=lambda q, n: [],
    )
    assert result.dropped_unverified == 2
    assert len(result.passages) == 1


def test_limite_top_k():
    passages = [
        RetrievedPassage(origin="lexical", text=f"pasaje {i}", label=f"kc:{i}")
        for i in range(10)
    ]
    result = retrieve_unified(
        "pregunta",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([], 0),
        legacy_search=lambda q, t, n: [],
        lexical_search=lambda q, n: passages,
        limit=6,
    )
    assert len(result.passages) == 6


def test_settings_v2_off_callable_por_defecto_omite_la_pata_v2(monkeypatch):
    """KNOWLEDGE_RAG_ENABLED=off: el callable POR DEFECTO de busqueda v2 se
    omite con nota (kill-switch) y las patas legacy/lexica no cambian."""
    from app.core.config import get_settings

    monkeypatch.setenv("KNOWLEDGE_RAG_ENABLED", "false")
    get_settings.cache_clear()
    try:
        result = retrieve_unified(
            "margen de seguridad",
            tenant_id=1,
            db=object(),
            legacy_search=lambda q, t, n: [_legacy()],
            lexical_search=lambda q, n: [_lexical()],
        )
    finally:
        get_settings.cache_clear()
    assert not result.abstain
    assert [p.origin for p in result.passages] == ["legacy_vector", "lexical"]
    assert any("kill-switch" in note for note in result.notes)


def test_la_pata_v2_viene_apagada_por_defecto():
    """El piloto de 2026-12-07 no paso citation_precision ni abstencion:
    la pata v2 se enciende solo tras un piloto aprobado."""
    from app.core.config import Settings

    assert Settings.model_fields["knowledge_rag_enabled"].default is False


def test_umbral_rerank_sin_modelo_se_salta_en_la_pata_v2():
    """Regresion (A12): la guarda de #7887 solo cubre POST /query; la pata
    v2 del cerebro llega a search_knowledge por _default_knowledge_search y
    pasaba el umbral directo, lo que abstendria siempre sin reranker
    (en prod el compose fija MIN_RERANK_SCORE=-0.0 con el modelo vacio)."""
    from app.core.config import Settings
    from app.services.knowledge_rag.runtime import effective_min_rerank_score

    skipped, note = effective_min_rerank_score(
        Settings(
            _env_file=None,
            knowledge_rag_min_rerank_score=-0.0,
            knowledge_rag_reranker_model="",
        )
    )
    assert skipped is None
    assert note is not None and "rerank threshold skipped" in note


def test_umbral_rerank_con_modelo_se_respeta():
    from app.core.config import Settings
    from app.services.knowledge_rag.runtime import effective_min_rerank_score

    kept, note = effective_min_rerank_score(
        Settings(
            _env_file=None,
            knowledge_rag_min_rerank_score=0.0,
            knowledge_rag_reranker_model="BAAI/bge-reranker-v2-m3-int8",
        )
    )
    assert kept == 0.0
    assert note is None


def test_sin_umbral_rerank_no_hay_nota():
    from app.core.config import Settings
    from app.services.knowledge_rag.runtime import effective_min_rerank_score

    kept, note = effective_min_rerank_score(
        Settings(_env_file=None, knowledge_rag_min_rerank_score=None)
    )
    assert kept is None
    assert note is None


def test_sin_tenant_no_se_recupera_nada():
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=0,
        knowledge_search=lambda q, t, n: ([_v2()], 0),
        legacy_search=lambda q, t, n: [_legacy()],
        lexical_search=lambda q, n: [_lexical()],
    )
    assert result.abstain and result.passages == []


def test_pregunta_vacia_es_error():
    with pytest.raises(ValueError, match="query is empty"):
        retrieve_unified("  ", tenant_id=1)


def test_to_library_row_v2_no_inventa_documento():
    row = to_library_row(_v2())
    assert row["id"] == "kr:abc"
    assert row["knowledge_document_id"] is None
    assert row["retrieval_origin"] == "knowledge_rag_v2"
    assert row["verified"] is True


def test_to_library_row_legacy_conserva_ids_para_hidratar():
    row = to_library_row(_legacy())
    assert row["id"] == "kc:3"
    assert row["chunk_id"] == 3
    assert row["point_id"] == "point-3"
    assert row["knowledge_document_id"] == 9


def _sqlite_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    return session


def test_vector_library_context_usa_pasajes_v2(monkeypatch):
    """La pata v2 llega al chat general como fila, sin pasar por Postgres."""
    from app.services import library_context

    session = _sqlite_session()
    monkeypatch.setattr(
        "app.services.unified_retrieval.retrieve_unified",
        lambda *a, **k: UnifiedResult(passages=[_v2()], notes=[]),
    )
    try:
        rows = library_context._vector_library_context(
            session, "margen de seguridad", limit=3, tenant_id=1
        )
    finally:
        session.close()
    assert len(rows) == 1
    assert rows[0]["id"] == "kr:abc"
    assert "margen de seguridad" in rows[0]["text"]
    assert rows[0]["evidence_role"] == "investment_doctrine_not_company_fact"


def test_vector_library_context_hidrata_legacy_desde_sql(monkeypatch):
    """La pata legacy sigue exigiendo punto Qdrant == chunk antes de citar."""
    from app.services import library_context

    session = _sqlite_session()
    doc = KnowledgeDocument(
        tenant_id=1, title="Carta 1990", author="Buffett",
        document_type="fund_letter", status="ready",
    )
    session.add(doc)
    session.flush()
    chunk = KnowledgeChunk(
        tenant_id=1, knowledge_document_id=doc.id, chunk_index=0,
        content="El margen de seguridad protege contra el error.",
        page_number=1, qdrant_point_id="point-3",
    )
    session.add(chunk)
    session.commit()
    monkeypatch.setattr(
        "app.services.unified_retrieval.retrieve_unified",
        lambda *a, **k: UnifiedResult(passages=[_legacy(entity_id=chunk.id)], notes=[]),
    )
    try:
        rows = library_context._vector_library_context(
            session, "margen de seguridad", limit=3, tenant_id=1
        )
    finally:
        session.close()
    assert len(rows) == 1
    assert rows[0]["id"] == chunk.id
    assert rows[0]["text"].startswith("El margen de seguridad")


def test_vector_library_context_descarta_punto_que_no_coincide(monkeypatch):
    """Un punto legacy que no es el del chunk no se cita (defensa en profundidad)."""
    from app.services import library_context

    session = _sqlite_session()
    doc = KnowledgeDocument(
        tenant_id=1, title="Carta 1990", author="Buffett",
        document_type="fund_letter", status="ready",
    )
    session.add(doc)
    session.flush()
    chunk = KnowledgeChunk(
        tenant_id=1, knowledge_document_id=doc.id, chunk_index=0,
        content="El margen de seguridad protege contra el error.",
        page_number=1, qdrant_point_id="point-otro",
    )
    session.add(chunk)
    session.commit()
    monkeypatch.setattr(
        "app.services.unified_retrieval.retrieve_unified",
        lambda *a, **k: UnifiedResult(passages=[_legacy(entity_id=chunk.id)], notes=[]),
    )
    try:
        rows = library_context._vector_library_context(
            session, "margen de seguridad", limit=3, tenant_id=1
        )
    finally:
        session.close()
    assert rows == []

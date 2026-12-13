"""Gate de umbral del RAG legacy + señal estructurada de degradación + frescura.

Auditoría 2026-12-10 (P1 #3/#4, P2 RAG):

- ``rag_min_score`` (0.0 = off) corta candidatos densos por debajo del umbral,
  en el camino denso y en el fallback denso del híbrido. La fusión RRF no se
  corta: su escala (~1/(k+rank)) no es comparable con el coseno denso.
- ``rag_min_rerank_score`` (None = off) exige score de rerank finito por
  encima del umbral, misma regla que el gate de knowledge_rag.
- ``thesis_context`` registra la causa cuando la pata RAG cae: una caída de
  Qdrant ya no es indistinguible de "sin evidencia".
- ``UnifiedResult.degraded`` marca las patas caídas sin parsear ``notes``;
  una pata omitida por configuración no es degradación.
- ``to_library_row`` mapea ``published_date`` -> ``year``.

Todo hermético: sin Qdrant real ni modelos.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, Tenant
from app.models.entities import Base
from app.services import thesis_context, unified_retrieval
from app.services.rag import RAGIndex


def _payload(**overrides):
    base = {
        "text": "texto",
        "ticker": "SRCH",
        "document_id": 1,
        "knowledge_document_id": None,
        "collection_id": None,
        "page_number": None,
        "source_type": "sec_filing",
        "title": "Titulo",
        "entity_type": "document_chunk",
        "entity_id": 10,
        "chunk_index": 0,
        "tenant_id": 99,
    }
    base.update(overrides)
    return base


def _hit(point_id, score, **payload_overrides):
    return SimpleNamespace(id=point_id, score=score, payload=_payload(**payload_overrides))


class _FakePoints:
    def __init__(self, points):
        self.points = points


class _FakeClient:
    def __init__(self, points):
        self._points = points

    def query_points(self, **_kwargs):
        return _FakePoints(self._points)


def _index(monkeypatch, points, **settings):
    idx = RAGIndex()
    monkeypatch.setattr(idx, "_dense_vectors", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(idx, "client", lambda: _FakeClient(points))
    monkeypatch.setattr(idx, "_ensure_collection", lambda client: None)
    monkeypatch.setattr(idx, "_query_filter", lambda *a, **k: None)
    monkeypatch.setattr(idx, "_setting", lambda name, default: settings.get(name, default))
    return idx


def test_min_score_cero_no_corta_nada(monkeypatch):
    idx = _index(monkeypatch, [_hit("p1", 0.05), _hit("p2", 0.9)], rag_min_score=0.0)
    rows = idx.search("consulta", tenant_id=99, hybrid=False)
    assert [r["point_id"] for r in rows] == ["p1", "p2"]


def test_min_score_corta_candidatos_bajos(monkeypatch):
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.05), _hit("p2", 0.9), _hit("p3", None)],
        rag_min_score=0.12,
    )
    rows = idx.search("consulta", tenant_id=99, hybrid=False)
    assert [r["point_id"] for r in rows] == ["p2"]


def test_min_score_aplica_en_fallback_denso_del_hibrido(monkeypatch):
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.05), _hit("p2", 0.9)],
        rag_min_score=0.12,
    )
    monkeypatch.setattr(idx, "_sparse_embeddings", lambda texts: None)
    rows = idx.search("consulta", tenant_id=99, hybrid=True)
    assert [r["point_id"] for r in rows] == ["p2"]


def test_rerank_floor_exige_score_finito_sobre_el_umbral(monkeypatch):
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.9), _hit("p2", 0.8)],
        rag_reranker_model="fake-model",
        rag_min_rerank_score=0.5,
    )
    rows = [
        {"point_id": "p1", "score": 0.9, "scores": {"rerank": 0.9}},
        {"point_id": "p2", "score": 0.1, "scores": {"rerank": 0.1}},
    ]
    monkeypatch.setattr(idx, "_rerank", lambda query, r: rows)
    out = idx.search("consulta", tenant_id=99, hybrid=False)
    assert [r["point_id"] for r in out] == ["p1"]


def test_rerank_floor_no_descarta_candidato_nunca_rerankeado(monkeypatch):
    """Un solo candidato no pasa por el reranker (atajo de ``_rerank``): el
    umbral no lo descarta en silencio por no tener score de rerank."""
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.9)],
        rag_reranker_model="fake-model",
        rag_min_rerank_score=0.5,
    )
    out = idx.search("consulta", tenant_id=99, hybrid=False)
    assert [r["point_id"] for r in out] == ["p1"]


def test_min_score_rechaza_scores_no_finitos(monkeypatch):
    idx = _index(
        monkeypatch,
        [_hit("p1", float("nan")), _hit("p2", float("inf")), _hit("p3", 0.9)],
        rag_min_score=0.12,
    )
    rows = idx.search("consulta", tenant_id=99, hybrid=False)
    assert [r["point_id"] for r in rows] == ["p3"]


def test_rerank_sin_umbral_no_descarta(monkeypatch):
    idx = _index(monkeypatch, [_hit("p1", 0.9)], rag_reranker_model="fake-model")
    monkeypatch.setattr(idx, "_rerank", lambda query, rows: rows)
    out = idx.search("consulta", tenant_id=99, hybrid=False)
    assert [r["point_id"] for r in out] == ["p1"]


def test_min_score_corta_el_fallback_denso_del_hibrido(monkeypatch):
    """La rama sparse falla -> fallback denso: el umbral tambien aplica ahi."""
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.05), _hit("p2", 0.9)],
        rag_min_score=0.12,
    )
    monkeypatch.setattr(idx, "_sparse_embeddings", lambda texts: [object()])

    def _boom(*a, **k):
        raise RuntimeError("sparse caido")

    monkeypatch.setattr("app.services.hybrid_retrieval.sparse_search_points", _boom)
    rows = idx.search("consulta", tenant_id=99, hybrid=True)
    assert [r["point_id"] for r in rows] == ["p2"]


def test_min_score_corta_hits_fusionados_por_componente_denso(monkeypatch):
    """La fusion RRF no se corta (otra escala); si su componente denso."""
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.05), _hit("p2", 0.9)],
        rag_min_score=0.12,
    )
    monkeypatch.setattr(idx, "_sparse_embeddings", lambda texts: [object()])
    monkeypatch.setattr("app.services.hybrid_retrieval.to_qdrant_sparse", lambda v: v)
    # p1 llega tambien por la rama sparse; p3 solo por sparse.
    sparse_hits = [_hit("p1", 10.0), _hit("p3", 9.0)]
    monkeypatch.setattr(
        "app.services.hybrid_retrieval.sparse_search_points", lambda *a, **k: sparse_hits
    )
    rows = idx.search("consulta", tenant_id=99, hybrid=True)
    assert [r["point_id"] for r in rows] == ["p2"]


def test_min_score_se_aplica_antes_del_recorte_a_limit(monkeypatch):
    """Con limit=1: el mejor hit RRF tiene denso bajo el umbral y el segundo
    no; cortar despues de truncar dejaria la respuesta vacia."""
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.05), _hit("p2", 0.9)],
        rag_min_score=0.12,
    )
    monkeypatch.setattr(idx, "_sparse_embeddings", lambda texts: [object()])
    monkeypatch.setattr("app.services.hybrid_retrieval.to_qdrant_sparse", lambda v: v)
    # p1 gana la fusion por la rama sparse pero su denso no pasa el umbral.
    sparse_hits = [_hit("p1", 10.0), _hit("p2", 1.0)]
    monkeypatch.setattr(
        "app.services.hybrid_retrieval.sparse_search_points", lambda *a, **k: sparse_hits
    )
    rows = idx.search("consulta", tenant_id=99, limit=1, hybrid=True)
    assert [r["point_id"] for r in rows] == ["p2"]


def test_sin_umbral_los_hits_solo_bm25_se_conservan(monkeypatch):
    idx = _index(
        monkeypatch,
        [_hit("p1", 0.9)],
        rag_min_score=0.0,
    )
    monkeypatch.setattr(idx, "_sparse_embeddings", lambda texts: [object()])
    monkeypatch.setattr("app.services.hybrid_retrieval.to_qdrant_sparse", lambda v: v)
    sparse_hits = [_hit("p3", 10.0)]
    monkeypatch.setattr(
        "app.services.hybrid_retrieval.sparse_search_points", lambda *a, **k: sparse_hits
    )
    rows = idx.search("consulta", tenant_id=99, hybrid=True)
    assert {r["point_id"] for r in rows} == {"p1", "p3"}


def test_error_de_qdrant_devuelve_vacio_por_defecto(monkeypatch, caplog):
    class _FailClient:
        def query_points(self, **_kwargs):
            raise RuntimeError("qdrant caido")

    idx = RAGIndex()
    monkeypatch.setattr(idx, "_dense_vectors", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(idx, "client", lambda: _FailClient())
    monkeypatch.setattr(idx, "_ensure_collection", lambda client: None)
    monkeypatch.setattr(idx, "_query_filter", lambda *a, **k: None)
    with caplog.at_level(logging.WARNING, logger="app.services.rag"):
        assert idx.search("consulta", tenant_id=99, hybrid=False) == []
    assert any("RAG search failed" in r.getMessage() for r in caplog.records)


def test_error_de_qdrant_propaga_con_raise_on_error(monkeypatch):
    class _FailClient:
        def query_points(self, **_kwargs):
            raise RuntimeError("qdrant caido")

    idx = RAGIndex()
    monkeypatch.setattr(idx, "_dense_vectors", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(idx, "client", lambda: _FailClient())
    monkeypatch.setattr(idx, "_ensure_collection", lambda client: None)
    monkeypatch.setattr(idx, "_query_filter", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="qdrant caido"):
        idx.search("consulta", tenant_id=99, hybrid=False, raise_on_error=True)


def test_unified_marca_degraded_cuando_qdrant_cae_de_verdad(monkeypatch):
    """Error sintetico realista en la interfaz Qdrant (no doble inyectado en
    la frontera): la excepcion atraviesa ``_default_legacy_search`` y la pata
    queda marcada como degradada."""

    class _FailClient:
        def query_points(self, **_kwargs):
            raise RuntimeError("qdrant caido")

    idx = RAGIndex()
    monkeypatch.setattr(idx, "_dense_vectors", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(idx, "client", lambda: _FailClient())
    monkeypatch.setattr(idx, "_ensure_collection", lambda client: None)
    monkeypatch.setattr(idx, "_query_filter", lambda *a, **k: None)
    monkeypatch.setattr("app.services.rag.RAGIndex", lambda: idx)

    result = unified_retrieval.retrieve_unified(
        "pregunta", tenant_id=1, db=None, include_lexical=False
    )
    assert result.degraded == ["legacy_vector"]
    assert result.abstain is True


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="t-log", name="t")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    company = Company(
        ticker="ASTS", name="AST SpaceMobile", exchange="NASDAQ",
        currency="USD", sector="Telecom", industry="Sat",
        company_type="growth", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return db, company


def test_thesis_context_registra_la_causa_cuando_rag_cae(monkeypatch, caplog):
    db, company = _session()

    class _Boom:
        def search(self, *a, **k):
            raise RuntimeError("qdrant caido")

    monkeypatch.setattr(thesis_context, "RAGIndex", lambda: _Boom())
    monkeypatch.setattr(thesis_context, "retrieve_library_context", lambda db, q, **kwargs: [])
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_context"):
        assert thesis_context.retrieve_thesis_context(db, company) == []
    messages = [r.getMessage() for r in caplog.records]
    assert any("RAG legacy de tesis no disponible" in m and "RuntimeError" in m for m in messages)


def test_unified_marca_patas_caidas_en_degraded():
    def boom(*a, **k):
        raise RuntimeError("x")

    result = unified_retrieval.retrieve_unified(
        "pregunta",
        tenant_id=1,
        db=None,
        knowledge_search=boom,
        legacy_search=boom,
        include_lexical=False,
    )
    assert result.degraded == ["knowledge_rag_v2", "legacy_vector"]
    assert result.abstain is True
    assert any("legacy_vector no disponible" in n for n in result.notes)


def test_unified_pata_omitida_por_configuracion_no_es_degradacion():
    result = unified_retrieval.retrieve_unified(
        "pregunta",
        tenant_id=1,
        db=None,
        knowledge_search=None,  # sin sesión: pata omitida, no caída
        legacy_search=lambda q, t, l: [],
        include_lexical=False,
    )
    assert result.degraded == []
    assert any("knowledge_rag_v2 omitido" in n for n in result.notes)


def test_to_library_row_mapea_published_date_a_year():
    passage = unified_retrieval.RetrievedPassage(
        origin="knowledge_rag_v2", text="t", published_date="2023-05-01"
    )
    assert unified_retrieval.to_library_row(passage)["year"] == 2023
    passage = unified_retrieval.RetrievedPassage(
        origin="knowledge_rag_v2", text="t", published_date="2023-05"
    )
    assert unified_retrieval.to_library_row(passage)["year"] == 2023


def test_to_library_row_year_none_sin_fecha_iso():
    passage = unified_retrieval.RetrievedPassage(origin="legacy_vector", text="t")
    assert unified_retrieval.to_library_row(passage)["year"] is None
    for invalida in ("s/f", "2023", "2023x", "0000-01-01", "9999-12-31", "2023-5", "2023-13", "2023-02-30x", "2023-02-00"):
        passage = unified_retrieval.RetrievedPassage(
            origin="knowledge_rag_v2", text="t", published_date=invalida
        )
        assert unified_retrieval.to_library_row(passage)["year"] is None

"""Umbrales del handoff RAG v2: la env -0.12 debe ser aceptada.

docker-compose.prod.yml fija KNOWLEDGE_RAG_MIN_DENSE_SCORE=-0.12 en backend y
worker-knowledge (handoff RAG: la puerta densa queda abierta y discrimina el
reranker). Con la cota anterior ge=0.0 pydantic-settings rechazaba el valor y
los servicios no arrancaban. La cota es ahora ge=-1.0 (el score denso de e5
puede ser negativo).
"""

import pytest

from app.core.config import Settings


def test_env_menos_012_se_acepta(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_RAG_MIN_DENSE_SCORE", "-0.12")
    assert Settings().knowledge_rag_min_dense_score == pytest.approx(-0.12)


def test_default_historico_se_mantiene(monkeypatch):
    monkeypatch.delenv("KNOWLEDGE_RAG_MIN_DENSE_SCORE", raising=False)
    assert Settings().knowledge_rag_min_dense_score == pytest.approx(0.12)


def test_env_menos_0_rerank_se_acepta(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_RAG_MIN_RERANK_SCORE", "-0.0")
    assert Settings().knowledge_rag_min_rerank_score == pytest.approx(0.0)

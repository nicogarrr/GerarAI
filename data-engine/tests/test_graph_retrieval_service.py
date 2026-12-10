"""GraphRAG core: peer edges in sync + typed second-order graph retrieval.

Cubre: arista peer_of con evidencia trazable (sin rationale en texto),
re-sync idempotente, guarda de tenant y de evento, aislamiento cruz-tenant,
"no_evidence" distinto de "degraded", exclusion de aristas futuras (as-of)
y stale, clasificacion discovery con proveniencia de registro (nunca sello
observed), y candidatos como descubrimiento nunca direccional.
Todo sintetico en sqlite.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    Company,
    KnowledgeGraphEdge,
    NewsEvent,
    PeerRelationship,
    Tenant,
)
from app.models.entities import Base
from app.services.graph_retrieval_service import (
    GraphRetrievalError,
    second_order_graph_candidates,
)
from app.services.knowledge_graph_service import KnowledgeGraphService


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="owner"))
        db.commit()
        db.info.update(tenant_id=1, user_id="owner")
        yield db
    engine.dispose()


def _company(db, ticker, name):
    company = Company(
        ticker=ticker,
        name=name,
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Software",
        company_type="growth",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _event(db, company_id, date=None):
    event = NewsEvent(
        company_id=company_id,
        date=date or datetime.now(UTC),
        title="Noticia",
        source="manual",
        summary="",
        event_type="news",
    )
    db.add(event)
    db.flush()
    return event


def _peer(db, company_id, peer_id, source="automatic"):
    rel = PeerRelationship(
        company_id=company_id,
        peer_company_id=peer_id,
        score=Decimal("0.8"),
        source=source,
        rationale=["mismo sector"],
        selected=True,
        selection_trace={},
    )
    db.add(rel)
    db.flush()
    return rel


def test_sync_crea_arista_peer_of_con_evidencia_trazable(db):
    a = _company(db, "AAA", "Alpha")
    b = _company(db, "BBB", "Beta")
    rel = _peer(db, a.id, b.id)
    KnowledgeGraphService().sync(db)
    edge = db.scalar(select(KnowledgeGraphEdge).where(KnowledgeGraphEdge.edge_type == "peer_of"))
    assert edge is not None and edge.status == "active"
    evidence = edge.evidence[0]
    assert evidence["peer_relationship_id"] == rel.id
    assert evidence["source"] == "automatic"
    assert "rationale" not in evidence  # el texto nunca viaja como instruccion


def test_sync_re_sync_es_idempotente(db):
    a = _company(db, "AAA", "Alpha")
    b = _company(db, "BBB", "Beta")
    _peer(db, a.id, b.id)
    KnowledgeGraphService().sync(db)
    KnowledgeGraphService().sync(db)
    edges = list(db.scalars(select(KnowledgeGraphEdge).where(KnowledgeGraphEdge.edge_type == "peer_of")))
    assert len(edges) == 1 and edges[0].status == "active"


def test_requiere_tenant(db):
    db.info.pop("tenant_id")
    event = _event(db, None)
    with pytest.raises(GraphRetrievalError):
        second_order_graph_candidates(db, news_event_id=event.id)


def test_evento_inexistente(db):
    with pytest.raises(GraphRetrievalError):
        second_order_graph_candidates(db, news_event_id=999)


def test_evento_de_otro_tenant_invisible(db):
    event = _event(db, None)
    db.info["tenant_id"] = 2
    with pytest.raises(GraphRetrievalError):
        second_order_graph_candidates(db, news_event_id=event.id)


def test_evento_sin_empresa_es_degraded(db):
    event = _event(db, None)
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "degraded"
    assert result["candidates"] == []


def test_empresa_sin_sincronizar_es_degraded(db):
    company = _company(db, "AAA", "Alpha")
    event = _event(db, company.id)
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "degraded"


def test_empresa_sin_peers_es_no_evidence(db):
    a = _company(db, "AAA", "Alpha")
    _company(db, "BBB", "Beta")
    KnowledgeGraphService().sync(db)
    event = _event(db, a.id)
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"
    assert result["candidates"] == []


def test_peer_devuelve_candidato_con_camino_trazable(db):
    a = _company(db, "AAA", "Alpha")
    b = _company(db, "BBB", "Beta")
    _peer(db, a.id, b.id)
    KnowledgeGraphService().sync(db)
    event = _event(db, a.id)
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "ok"
    assert result["discovery_only"] is True
    assert len(result["candidates"]) == 1
    candidate = result["candidates"][0]
    assert candidate["company_id"] == b.id
    assert candidate["hypothesis"] == "candidate_by_graph_relationship"
    step = candidate["path"][0]
    assert step["edge_type"] == "peer_of"
    assert step["classification"] == "discovery"
    assert step["provenance"] == "automatic"
    assert "evidence_status" not in step
    assert step["date"] is not None
    assert step["confidence"] == 0.8


def test_arista_futura_excluida_de_claims_as_of(db):
    a = _company(db, "AAA", "Alpha")
    b = _company(db, "BBB", "Beta")
    _peer(db, a.id, b.id)
    KnowledgeGraphService().sync(db)
    # La noticia es de 2020: cualquier arista fechada despues no la respalda.
    event = _event(db, a.id, date=datetime(2020, 1, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"


def test_arista_stale_excluida(db):
    a = _company(db, "AAA", "Alpha")
    b = _company(db, "BBB", "Beta")
    _peer(db, a.id, b.id)
    KnowledgeGraphService().sync(db)
    edge = db.scalar(select(KnowledgeGraphEdge).where(KnowledgeGraphEdge.edge_type == "peer_of"))
    edge.status = "stale"
    db.flush()
    event = _event(db, a.id)
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"


def test_fuente_manual_es_proveniencia_nunca_sello_observed(db):
    a = _company(db, "AAA", "Alpha")
    b = _company(db, "BBB", "Beta")
    _peer(db, a.id, b.id, source="manual")
    KnowledgeGraphService().sync(db)
    event = _event(db, a.id)
    result = second_order_graph_candidates(db, news_event_id=event.id)
    step = result["candidates"][0]["path"][0]
    assert step["classification"] == "discovery"
    assert step["provenance"] == "manual"
    assert "evidence_status" not in step


def test_ambiguedad_varios_peers_todos_candidatos_sin_direccion(db):
    a = _company(db, "AAA", "Alpha")
    b = _company(db, "BBB", "Beta")
    c = _company(db, "CCC", "Gamma")
    _peer(db, a.id, b.id)
    _peer(db, a.id, c.id)
    KnowledgeGraphService().sync(db)
    event = _event(db, a.id)
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "ok"
    assert {cand["company_id"] for cand in result["candidates"]} == {b.id, c.id}
    assert all(cand["hypothesis"] == "candidate_by_graph_relationship" for cand in result["candidates"])

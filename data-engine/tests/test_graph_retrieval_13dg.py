"""GraphRAG 13D/G: recorrido owns_stake con corte as-of (auditoria 10-dic).

Cubre: filing anterior al evento respalda candidato con clasificacion
observed_filing; filing futuro nunca respalda; terminacion anterior excluye y
terminacion posterior no borra el as-of (replay); grupo conjunto sin
atribucion no respalda participacion individual; seleccion por clase de valor;
direccion del camino preservada; la hipotesis nunca es beneficio causal.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    Company,
    NewsEvent,
    PeerRelationship,
    Schedule13DGFiling,
    Tenant,
)
from app.models.entities import Base
from app.services.graph_retrieval_service import second_order_graph_candidates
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


def _company(db, ticker, name, cik):
    company = Company(
        ticker=ticker,
        name=name,
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Software",
        cik=cik,
        company_type="mature",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _event(db, company_id, date, date_source="source"):
    event = NewsEvent(
        company_id=company_id,
        date=date,
        title="Noticia",
        source="manual",
        summary="",
        metadata_={"date_source": date_source},
    )
    db.add(event)
    db.commit()
    return event


def _peer(db, company_id, peer_company_id):
    row = PeerRelationship(
        company_id=company_id,
        peer_company_id=peer_company_id,
        score=0.8,
        source="automatic",
        rationale=[],
        selected=True,
        selection_trace={},
    )
    db.add(row)
    db.commit()
    return row


def _filing(
    db,
    accession,
    *,
    form="SC 13D",
    issuer_cik,
    filer_cik,
    aggregate=1_000_000.0,
    percent=7.5,
    filing_date="2026-01-10",
    report_date="2025-12-31",
    holders=None,
    is_amendment=False,
    securities_class_title="Common Stock",
):
    row = Schedule13DGFiling(
        tenant_id=1,
        accession_number=accession,
        form=form,
        is_amendment=is_amendment,
        issuer_cik=issuer_cik,
        issuer_ticker=None,
        issuer_name="Issuer",
        filer_cik=filer_cik,
        holder_name="Holder",
        aggregate_shares=aggregate,
        percent_of_class=percent,
        holders=holders or [],
        securities_class_title=securities_class_title,
        filing_date=filing_date,
        report_date=report_date,
        source_url=f"https://sec.gov/{accession}",
        index_url="https://sec.gov/idx",
        parser_version="v1",
        status="ok",
    )
    db.add(row)
    db.commit()
    return row


def _pair(db):
    issuer = _company(db, "ISS", "Issuer Co", "1750")
    holder = _company(db, "HLD", "Holder Co", "1067983")
    return issuer, holder


def test_filing_anterior_respaldado_como_observed_filing(db):
    issuer, holder = _pair(db)
    _filing(db, "A1", issuer_cik="1750", filer_cik="1067983", percent=7.5)
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "ok"
    assert result["discovery_only"] is True
    candidate = result["candidates"][0]
    assert candidate["company_id"] == holder.id
    assert candidate["hypothesis"] == "candidate_by_graph_relationship"
    step = candidate["path"][0]
    assert step["edge_type"] == "owns_stake"
    assert step["classification"] == "observed_filing"
    assert step["provenance"] == "sec_edgar_13dg"
    assert step["stakes"][0]["percent_of_class"] == 7.5
    assert step["stakes"][0]["filing_date"] == "2026-01-10"
    assert step["stakes"][0]["report_date"] == "2025-12-31"


def test_filing_futuro_nunca_respalda(db):
    issuer, holder = _pair(db)
    _filing(
        db, "A2", issuer_cik="1750", filer_cik="1067983", filing_date="2026-06-01", report_date="2026-05-31"
    )
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"
    assert result["candidates"] == []


def test_terminacion_anterior_al_evento_no_respalda(db):
    issuer, holder = _pair(db)
    _filing(db, "A3a", issuer_cik="1750", filer_cik="1067983", filing_date="2026-01-10")
    _filing(
        db,
        "A3b",
        form="SC 13D/A",
        issuer_cik="1750",
        filer_cik="1067983",
        aggregate=0.0,
        percent=0.0,
        filing_date="2026-01-20",
        report_date="2026-01-15",
        is_amendment=True,
    )
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"


def test_terminacion_posterior_al_evento_si_respalda_asof(db):
    issuer, holder = _pair(db)
    _filing(
        db,
        "A4a",
        issuer_cik="1750",
        filer_cik="1067983",
        percent=7.5,
        filing_date="2026-01-10",
        report_date="2025-12-31",
    )
    _filing(
        db,
        "A4b",
        form="SC 13D/A",
        issuer_cik="1750",
        filer_cik="1067983",
        aggregate=0.0,
        percent=0.0,
        filing_date="2026-04-01",
        report_date="2026-03-31",
        is_amendment=True,
    )
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "ok"
    step = result["candidates"][0]["path"][0]
    assert step["stakes"][0]["percent_of_class"] == 7.5


def test_grupo_conjunto_sin_atribucion_no_respalda_participacion_individual(db):
    issuer, holder = _pair(db)
    _filing(
        db,
        "A5",
        issuer_cik="1750",
        filer_cik="1067983",
        holders=[{"name": "Holder Co"}, {"name": "Socio LP"}],
    )
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"


def test_seleccion_por_clase_terminada_vs_abierta(db):
    issuer, holder = _pair(db)
    _filing(
        db,
        "A6a",
        issuer_cik="1750",
        filer_cik="1067983",
        securities_class_title="Common Stock",
        percent=7.5,
        filing_date="2026-01-10",
    )
    _filing(
        db,
        "A6b",
        issuer_cik="1750",
        filer_cik="1067983",
        securities_class_title="Class A Common Stock",
        percent=12.0,
        filing_date="2026-01-12",
    )
    _filing(
        db,
        "A6c",
        form="SC 13D/A",
        issuer_cik="1750",
        filer_cik="1067983",
        securities_class_title="Class A Common Stock",
        aggregate=0.0,
        percent=0.0,
        filing_date="2026-01-20",
        report_date="2026-01-15",
        is_amendment=True,
    )
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "ok"
    step = result["candidates"][0]["path"][0]
    assert len(step["stakes"]) == 1
    assert step["stakes"][0]["securities_class_title"] == "Common Stock"
    assert step["stakes"][0]["percent_of_class"] == 7.5


def test_direccion_del_camino_preservada_en_ambos_sentidos(db):
    issuer, holder = _pair(db)
    _filing(db, "A7", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    from app.models import KnowledgeGraphNode

    nodes = {node.id: node.company_id for node in db.scalars(select(KnowledgeGraphNode)).all()}
    # Desde el emisor (recorrido inverso): from/to siguen el recorrido pero
    # los extremos canonicos de la relacion nunca se invierten.
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    step = result["candidates"][0]["path"][0]
    assert nodes[step["from"]] == issuer.id
    assert nodes[step["to"]] == holder.id
    assert nodes[step["holder_node_id"]] == holder.id
    assert nodes[step["issuer_node_id"]] == issuer.id
    # Desde el titular (sentido canonico): coinciden ambos pares.
    event2 = _event(db, holder.id, datetime(2026, 2, 1, tzinfo=UTC))
    result2 = second_order_graph_candidates(db, news_event_id=event2.id)
    step2 = result2["candidates"][0]["path"][0]
    assert nodes[step2["from"]] == holder.id
    assert nodes[step2["to"]] == issuer.id
    assert nodes[step2["holder_node_id"]] == holder.id
    assert nodes[step2["issuer_node_id"]] == issuer.id
    assert step2["classification"] == "observed_filing"


def test_filing_sin_fecha_publica_no_respalda(db):
    issuer, holder = _pair(db)
    _filing(db, "A8", issuer_cik="1750", filer_cik="1067983", filing_date=None)
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"


def test_sin_corte_de_evento_no_hay_soporte_sec(db):
    issuer, holder = _pair(db)
    _filing(db, "A9", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    from app.models import KnowledgeGraphEdge
    from app.services.graph_retrieval_service import _owns_stake_stakes

    edge = db.scalar(select(KnowledgeGraphEdge).where(KnowledgeGraphEdge.edge_type == "owns_stake"))
    assert edge is not None
    assert _owns_stake_stakes(edge, None) == []
    assert _owns_stake_stakes(edge, "") == []


def test_fecha_de_ingesta_fallback_no_respalda_caminos_sec(db):
    issuer, holder = _pair(db)
    _filing(db, "A11", issuer_cik="1750", filer_cik="1067983", filing_date="2026-01-10")
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC), date_source="ingested_at_fallback")
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "no_evidence"
    assert result["as_of_date_source"] == "ingested_at_fallback"


def test_gdelt_first_seen_no_respalda_sec_pero_si_descubrimiento_peer(db):
    issuer, holder = _pair(db)
    peer = _company(db, "PER", "Peer Co", "3333")
    _filing(db, "A12", issuer_cik="1750", filer_cik="1067983", filing_date="2026-01-10")
    _peer(db, issuer.id, peer.id)
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2027, 1, 1, tzinfo=UTC), date_source="gdelt_first_seen")
    result = second_order_graph_candidates(db, news_event_id=event.id)
    assert result["status"] == "ok"
    assert result["as_of_date_source"] == "gdelt_first_seen"
    assert [c["company_id"] for c in result["candidates"]] == [peer.id]
    step = result["candidates"][0]["path"][0]
    assert step["edge_type"] == "peer_of"
    assert step["classification"] == "discovery"


def test_camino_mixto_peer_y_sec_con_su_clasificacion(db):
    issuer, holder = _pair(db)
    peer = _company(db, "PER", "Peer Co", "3333")
    _filing(db, "A10", issuer_cik="1750", filer_cik="1067983", filing_date="2026-01-10")
    _peer(db, holder.id, peer.id)
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2027, 1, 1, tzinfo=UTC))
    result = second_order_graph_candidates(db, news_event_id=event.id, depth=2)
    assert result["status"] == "ok"
    by_company = {c["company_id"]: c for c in result["candidates"]}
    assert holder.id in by_company and peer.id in by_company
    step_holder = by_company[holder.id]["path"][0]
    assert step_holder["edge_type"] == "owns_stake"
    assert step_holder["classification"] == "observed_filing"
    peer_path = by_company[peer.id]["path"]
    assert [s["classification"] for s in peer_path] == ["observed_filing", "discovery"]
    assert peer_path[-1]["edge_type"] == "peer_of"
    assert peer_path[-1]["provenance"] == "automatic"

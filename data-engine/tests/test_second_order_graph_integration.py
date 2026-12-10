"""GraphRAG integrado en second-order/news (candidato interno, sin produccion).

La seccion ``graph`` del analisis second-order muestra evidencia observada de
filings 13D/G (observed_filings) separada de los candidatos de descubrimiento
(discovery_candidates) y de las hipotesis por palabra clave. Un fallo del grafo
degrada a un estado explicito; nunca rompe el endpoint ni fabrica evidencia.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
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
from app.services import second_order_news_service as service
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
        title="Noticia del emisor",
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


def _filing(db, accession, *, issuer_cik, filer_cik, holders=None):
    row = Schedule13DGFiling(
        tenant_id=1,
        accession_number=accession,
        form="SC 13D",
        is_amendment=False,
        issuer_cik=issuer_cik,
        issuer_ticker=None,
        issuer_name="Issuer",
        filer_cik=filer_cik,
        holder_name="Holder",
        aggregate_shares=1_000_000.0,
        percent_of_class=7.5,
        holders=holders or [],
        securities_class_title="Common Stock",
        filing_date="2026-01-10",
        report_date="2025-12-31",
        source_url=f"https://sec.gov/{accession}",
        index_url="https://sec.gov/idx",
        parser_version="v1",
        status="ok",
    )
    db.add(row)
    db.commit()
    return row


def test_observed_filing_shown_distinct_from_discovery(db):
    issuer = _company(db, "ISS", "Issuer Co", "1750")
    holder = _company(db, "HLD", "Holder Co", "1067983")
    peer = _company(db, "PEER", "Peer Co", "999")
    _peer(db, issuer.id, peer.id)
    _filing(db, "0001", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    # Event after both evidence dates (filing 2026-01-10; peer sync stamps today).
    event = _event(db, issuer.id, datetime(2027, 2, 1, tzinfo=UTC))

    result = service.analyze_second_order(db, event)

    graph = result["graph"]
    assert graph["status"] == "ok"
    assert graph["as_of_date_source"] == "source"
    assert [item["company_id"] for item in graph["observed_filings"]] == [holder.id]
    step = graph["observed_filings"][0]["path"][0]
    assert step["classification"] == "observed_filing"
    assert step["stakes"][0]["accession_number"] == "0001"
    assert step["stakes"][0]["source_url"] == "https://sec.gov/0001"
    assert step["holder_node_id"] != step["issuer_node_id"]
    assert [item["company_id"] for item in graph["discovery_candidates"]] == [peer.id]
    assert graph["discovery_candidates"][0]["path"][0]["classification"] == "discovery"
    # Keyword hypotheses stay separate and unaffected by the graph section.
    assert result["status"] in ("hipótesis_no_verificadas", "sin_datos")


def test_mixed_path_never_counts_fully_observed(db):
    issuer = _company(db, "ISS", "Issuer Co", "1750")
    holder = _company(db, "HLD", "Holder Co", "1067983")
    indirect = _company(db, "IND", "Indirect Co", "999")
    _peer(db, holder.id, indirect.id)
    _filing(db, "0003", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    # Event after both evidence dates (filing 2026-01-10; peer sync stamps today).
    event = _event(db, issuer.id, datetime(2027, 2, 1, tzinfo=UTC))

    result = service.analyze_second_order(db, event)

    graph = result["graph"]
    assert graph["status"] == "ok"
    # Holder: path of observed steps only -> observed_filings.
    assert [item["company_id"] for item in graph["observed_filings"]] == [holder.id]
    # Indirect: path mixes observed + discovery -> stays discovery; the single
    # observed edge never makes the whole chain observed.
    assert [item["company_id"] for item in graph["discovery_candidates"]] == [indirect.id]
    classes = [step["classification"] for step in graph["discovery_candidates"][0]["path"]]
    assert classes == ["observed_filing", "discovery"]


def test_joint_filing_never_appears_as_observed(db):
    issuer = _company(db, "ISS", "Issuer Co", "1750")
    _company(db, "HLD", "Holder Co", "1067983")
    _filing(
        db,
        "0002",
        issuer_cik="1750",
        filer_cik="1067983",
        holders=[{"name": "A"}, {"name": "B"}],
    )
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))

    result = service.analyze_second_order(db, event)

    graph = result["graph"]
    assert graph["status"] == "no_evidence"
    assert graph["observed_filings"] == []
    assert graph["discovery_candidates"] == []


def test_no_edges_reports_no_evidence(db):
    issuer = _company(db, "ISS", "Issuer Co", "1750")
    _company(db, "OTHER", "Other Co", "42")
    KnowledgeGraphService().sync(db)
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))

    result = service.analyze_second_order(db, event)

    graph = result["graph"]
    assert graph["status"] == "no_evidence"
    assert graph["observed_filings"] == []
    assert graph["discovery_candidates"] == []


def test_unsynced_company_reports_degraded(db):
    event = _event(db, None, datetime(2026, 2, 1, tzinfo=UTC))

    result = service.analyze_second_order(db, event)

    graph = result["graph"]
    assert graph["status"] == "degraded"
    assert graph["notes"]


def test_graph_failure_never_breaks_endpoint(db, monkeypatch):
    issuer = _company(db, "ISS", "Issuer Co", "1750")
    event = _event(db, issuer.id, datetime(2026, 2, 1, tzinfo=UTC))

    def _boom(db, **kwargs):
        raise RuntimeError("graph backend down")

    monkeypatch.setattr(service, "second_order_graph_candidates", _boom)

    result = service.analyze_second_order(db, event)

    graph = result["graph"]
    assert graph["status"] == "error"
    assert graph["observed_filings"] == []
    assert graph["discovery_candidates"] == []
    assert result["news_event_id"] == event.id

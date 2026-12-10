"""Aristas owns_stake del grafo solo desde SC 13D/G de la SEC (auditoria 10-dic).

Cubre: identidades exactas por CIK (sin fallback a ticker ni nombre), CNMV
PS-ES fuera, historial completo de filings en la evidencia (una enmienda o
salida posterior no borra lo comunicado antes), clase de valor como dimension
propia, salida comunicada como reported_exit sin atribucion actual, grupo
conjunto sin atribucion al declarante principal, interes siempre
beneficial_reported, aislamiento tenant y re-sync idempotente.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    Company,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    Schedule13DGFiling,
    Tenant,
)
from app.models.entities import Base
from app.services.knowledge_graph_service import KnowledgeGraphService


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="owner"))
        db.add(Tenant(id=2, external_id="otro"))
        db.commit()
        db.info.update(tenant_id=1, user_id="owner")
        yield db
    engine.dispose()


def _company(db, ticker, *, cik=None):
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="NASDAQ",
        sector="Tech",
        industry="Software",
        cik=cik,
        company_type="mature",
        valuation_model="dcf",
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _filing(
    db,
    accession,
    *,
    form="SC 13D",
    issuer_cik="",
    issuer_ticker=None,
    filer_cik=None,
    holder_name=None,
    aggregate=1_000_000.0,
    percent=7.5,
    filing_date="2026-11-14",
    report_date="2026-09-30",
    holders=None,
    tenant_id=1,
    is_amendment=False,
    securities_class_title="Common Stock",
    source_url="https://sec.gov/x",
):
    row = Schedule13DGFiling(
        tenant_id=tenant_id,
        accession_number=accession,
        form=form,
        is_amendment=is_amendment,
        issuer_cik=issuer_cik,
        issuer_ticker=issuer_ticker,
        issuer_name="Issuer",
        filer_cik=filer_cik,
        holder_name=holder_name,
        aggregate_shares=aggregate,
        percent_of_class=percent,
        sole_voting_power=aggregate,
        shared_voting_power=0.0,
        sole_dispositive_power=aggregate,
        shared_dispositive_power=0.0,
        holders=holders or [],
        securities_class_title=securities_class_title,
        filing_date=filing_date,
        report_date=report_date,
        source_url=source_url,
        index_url="https://sec.gov/idx",
        parser_version="v1",
        status="ok",
    )
    db.add(row)
    db.commit()
    return row


def _owns_edges(db):
    return list(
        db.scalars(select(KnowledgeGraphEdge).where(KnowledgeGraphEdge.edge_type == "owns_stake")).all()
    )


def test_arista_owns_stake_con_evidencia_completa(db):
    issuer = _company(db, "ISS", cik="1750")
    holder = _company(db, "HLD", cik="1067983")
    _filing(db, "0001-1", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    edge = edges[0]
    node_keys = {n.id: n.node_key for n in db.scalars(select(KnowledgeGraphNode)).all()}
    assert node_keys[edge.from_node_id] == f"company:{holder.id}"
    assert node_keys[edge.to_node_id] == f"company:{issuer.id}"
    assert edge.status == "active"
    assert edge.provenance == "sec_edgar_13dg"
    ev = edge.evidence[0]
    assert ev["interest"] == "beneficial_reported"
    assert ev["stake_attribution"] == "filer_cik_exact"
    assert ev["joint_filers"] is False
    assert ev["reported_exit"] is False
    assert ev["filing_date"] == "2026-11-14"
    assert ev["report_date"] == "2026-09-30"
    assert ev["percent_of_class"] == 7.5
    assert ev["securities_class_title"] == "Common Stock"
    assert ev["source_url"] == "https://sec.gov/x"
    assert ev["index_url"] == "https://sec.gov/idx"


def test_emisor_sin_cik_exacto_no_genera_arista_aunque_coincida_ticker(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "0001-2a", issuer_cik="424242", issuer_ticker="ISS", filer_cik="1067983")
    _filing(db, "0001-2b", issuer_cik="", issuer_ticker="ISS", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_titular_sin_cik_no_genera_arista_aunque_coincida_el_nombre(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="9999")
    _filing(db, "0001-3", issuer_cik="1750", filer_cik=None, holder_name="HLD Corp")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_prefijo_accesion_agente_no_define_la_identidad_del_titular(db):
    # Caso real Berkshire/OXY: el prefijo del accession (0000950170, agente de
    # filing Pacer) NO es el reporting owner (CIK 1067983 del cuerpo). La
    # identidad del titular sale solo del filer_cik del filing, nunca del
    # prefijo del accession.
    issuer = _company(db, "ISS", cik="1750")
    owner = _company(db, "BRK", cik="1067983")
    _company(db, "AGENT", cik="950170")
    _filing(db, "0000950170-25-108857", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    node_keys = {n.id: n.node_key for n in db.scalars(select(KnowledgeGraphNode)).all()}
    assert node_keys[edges[0].from_node_id] == f"company:{owner.id}"
    assert node_keys[edges[0].to_node_id] == f"company:{issuer.id}"
    assert edges[0].evidence[0]["stake_attribution"] == "filer_cik_exact"


def test_ps_es_nunca_genera_arista(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "cnmvps-1", form="PS-ES", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_enmienda_posterior_conserva_el_historial_para_replay_asof(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(
        db,
        "0001-5a",
        issuer_cik="1750",
        filer_cik="1067983",
        percent=7.5,
        filing_date="2026-01-10",
        report_date="2025-12-31",
    )
    _filing(
        db,
        "0001-5b",
        form="SC 13D/A",
        issuer_cik="1750",
        filer_cik="1067983",
        percent=9.1,
        filing_date="2026-03-05",
        report_date="2026-02-28",
        is_amendment=True,
    )
    KnowledgeGraphService().sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    assert edges[0].status == "active"
    evidence = edges[0].evidence
    assert [e["accession_number"] for e in evidence] == ["0001-5a", "0001-5b"]
    # Replay as-of a 2026-02: solo la primera comunicacion existia.
    as_of = "2026-02-01"
    replay = [e for e in evidence if (e["filing_date"] or "") <= as_of]
    assert len(replay) == 1 and replay[0]["percent_of_class"] == 7.5
    assert evidence[-1]["percent_of_class"] == 9.1
    assert evidence[-1]["is_amendment"] is True


def test_terminacion_posterior_no_borra_la_participacion_comunicada_antes(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "0001-6a", issuer_cik="1750", filer_cik="1067983", filing_date="2026-01-10")
    _filing(
        db,
        "0001-6b",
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
    edges = _owns_edges(db)
    assert len(edges) == 1
    assert edges[0].status == "active"
    evidence = edges[0].evidence
    assert evidence[0]["reported_exit"] is False
    assert evidence[0]["aggregate_shares"] == 1_000_000.0
    assert evidence[-1]["reported_exit"] is True
    assert evidence[-1]["aggregate_shares"] == 0.0


def test_clases_de_valor_distintas_no_colapsan(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(
        db,
        "0001-7a",
        issuer_cik="1750",
        filer_cik="1067983",
        securities_class_title="Common Stock",
        percent=7.5,
        filing_date="2026-01-10",
        report_date="2025-12-31",
    )
    _filing(
        db,
        "0001-7b",
        issuer_cik="1750",
        filer_cik="1067983",
        securities_class_title="Class A Common Stock",
        percent=12.0,
        filing_date="2026-02-10",
        report_date="2026-01-31",
    )
    KnowledgeGraphService().sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    clases = {e["securities_class_title"]: e["percent_of_class"] for e in edges[0].evidence}
    assert clases == {"Common Stock": 7.5, "Class A Common Stock": 12.0}


def test_grupo_conjunto_no_atribuye_participacion_al_declarante_principal(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(
        db,
        "0001-8",
        issuer_cik="1750",
        filer_cik="1067983",
        holders=[{"name": "HLD Corp"}, {"name": "Socio LP"}],
    )
    KnowledgeGraphService().sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    ev = edges[0].evidence[0]
    assert ev["joint_filers"] is True
    assert ev["stake_attribution"] == "joint_filing_group_members_unresolved"
    assert ev["aggregate_shares"] is None
    assert ev["percent_of_class"] is None
    assert ev["reported_exit"] is None


def test_aislamiento_tenant_en_las_aristas(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    db.info.update(tenant_id=2, user_id="otro")
    _filing(db, "0001-9", issuer_cik="1750", filer_cik="1067983", tenant_id=2)
    db.info.update(tenant_id=1, user_id="owner")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_autoparticipacion_no_genera_arista(db):
    _company(db, "ISS", cik="1750")
    _filing(db, "0001-10", issuer_cik="1750", filer_cik="1750")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_resync_es_idempotente(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "0001-11", issuer_cik="1750", filer_cik="1067983")
    service = KnowledgeGraphService()
    service.sync(db)
    service.sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    assert edges[0].status == "active"
    assert len(edges[0].evidence) == 1

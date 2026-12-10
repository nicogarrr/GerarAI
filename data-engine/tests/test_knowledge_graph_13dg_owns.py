"""Aristas owns_stake del knowledge graph SOLO desde SC 13D/13G de la SEC.

Reglas fijadas (auditoria 10-dic): identidades exactas por CIK/ticker (nunca
por nombre), CNMV PS-ES fuera, interes siempre beneficioso comunicado, enmiendas
como ultimo filing por fecha, salida comunicada (aggregate_shares == 0) sin
arista activa, grupo conjunto atribuido solo al declarante principal, y fechas
de filing y de reporte preservadas por separado en la evidencia.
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
    assert ev["joint_filers"] is False
    assert ev["attribution"] == "filer_cik_exact"
    assert ev["filing_date"] == "2026-11-14"
    assert ev["report_date"] == "2026-09-30"
    assert ev["percent_of_class"] == 7.5
    assert ev["source_url"] == "https://sec.gov/x"
    assert ev["index_url"] == "https://sec.gov/idx"
    assert ev["form"] == "SC 13D"
    assert ev["is_amendment"] is False


def test_sin_cik_filer_no_hay_arista_aunque_coincida_el_nombre(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="9999")
    _filing(db, "0001-2", issuer_cik="1750", filer_cik=None, holder_name="HLD Corp")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_ps_es_nunca_genera_arista(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "cnmvps-1", form="PS-ES", issuer_cik="1750", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_enmienda_sustituye_evidencia_del_filing_original(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(
        db,
        "0001-3a",
        issuer_cik="1750",
        filer_cik="1067983",
        percent=7.5,
        filing_date="2026-01-10",
        report_date="2025-12-31",
    )
    _filing(
        db,
        "0001-3b",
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
    ev = edges[0].evidence[0]
    assert ev["accession_number"] == "0001-3b"
    assert ev["is_amendment"] is True
    assert ev["percent_of_class"] == 9.1
    assert ev["filing_date"] == "2026-03-05"
    assert ev["report_date"] == "2026-02-28"


def test_salida_comunicada_deja_la_arista_stale(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "0001-4a", issuer_cik="1750", filer_cik="1067983", filing_date="2026-01-10")
    service = KnowledgeGraphService()
    service.sync(db)
    assert len(_owns_edges(db)) == 1
    _filing(
        db,
        "0001-4b",
        form="SC 13D/A",
        issuer_cik="1750",
        filer_cik="1067983",
        aggregate=0.0,
        percent=0.0,
        filing_date="2026-04-01",
        report_date="2026-03-31",
        is_amendment=True,
    )
    service.sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    assert edges[0].status == "stale"


def test_grupo_conjunto_atribuido_solo_al_declarante_principal(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(
        db,
        "0001-5",
        issuer_cik="1750",
        filer_cik="1067983",
        holders=[{"name": "HLD Corp"}, {"name": "Socio LP"}],
    )
    KnowledgeGraphService().sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    ev = edges[0].evidence[0]
    assert ev["joint_filers"] is True
    assert ev["attribution"] == "joint_filing_group_primary_filer"


def test_aislamiento_tenant_en_las_aristas(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    db.info.update(tenant_id=2, user_id="otro")
    _filing(db, "0001-6", issuer_cik="1750", filer_cik="1067983", tenant_id=2)
    db.info.update(tenant_id=1, user_id="owner")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_emisor_resuelve_por_ticker_cuando_el_cik_no(db):
    issuer = _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "0001-7", issuer_cik="424242", issuer_ticker="ISS", filer_cik="1067983")
    KnowledgeGraphService().sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    assert edges[0].to_node_id is not None
    node_keys = {n.id: n.node_key for n in db.scalars(select(KnowledgeGraphNode)).all()}
    assert node_keys[edges[0].to_node_id] == f"company:{issuer.id}"


def test_autoparticipacion_no_genera_arista(db):
    _company(db, "ISS", cik="1750")
    _filing(db, "0001-8", issuer_cik="1750", filer_cik="1750")
    KnowledgeGraphService().sync(db)
    assert _owns_edges(db) == []


def test_resync_es_idempotente(db):
    _company(db, "ISS", cik="1750")
    _company(db, "HLD", cik="1067983")
    _filing(db, "0001-9", issuer_cik="1750", filer_cik="1067983")
    service = KnowledgeGraphService()
    service.sync(db)
    service.sync(db)
    edges = _owns_edges(db)
    assert len(edges) == 1
    assert edges[0].status == "active"

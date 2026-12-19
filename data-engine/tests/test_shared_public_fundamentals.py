"""Block 3: Shared Read-Only Public Fundamentals Layer.

Verifies own-tenant-first precedence, deterministic single-donor fallback,
and strict private/manual exclusion across:
- FinancialFact / FinancialStatement / CalculatedMetric (/facts, /financial-terminal,
  /ttm, /metrics/calculated)
- CompanySnapshotService (build & build_many counts)
- PeerComparisonService & PeerAnalysisService (peer market caps & ratios)
- Official DeclaredInputValue (guidance.* / estimate.*), company_guidance,
  own_consensus, estimate_accuracy, fact-source-link
- ThesisEvidenceService (existing FinancialFact & official SEC filing reuse)
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import companies as companies_route
from app.api.routes import estimates as estimates_route
from app.core.database import get_db
from app.models.analyst_note import AnalystNote
from app.models.declared_input_value import DeclaredInputValue
from app.models.entities import (
    Base,
    CalculatedMetric,
    Company,
    Document,
    DocumentChunk,
    FactRevision,
    FinancialFact,
    FinancialStatement,
    PeerRelationship,
    Tenant,
)
from app.services.company_guidance import read_company_guidance_rows
from app.services.company_snapshot_service import CompanySnapshotService
from app.services.estimate_accuracy import company_accuracy
from app.services.expert_team.sotp_valuer import _company_guidance_outputs
from app.services.expert_team.thesis_v2 import company_guidance_rows
from app.services.financial_terminal_service import FinancialTerminalService
from app.services.own_consensus import build_company_consensus
from app.services.peer_comparison_service import PeerComparisonService
from app.services.shared_public_fundamentals import (
    shared_public_facts,
    shared_public_statements,
)
from app.services.thesis_evidence_service import (
    ThesisEvidenceService,
    annual_report_has_text,
)
from app.services.ttm_service import build_company_ttm

NOW = datetime(2026, 5, 1, 12, tzinfo=UTC)
TODAY = date(2026, 5, 1)


@pytest.fixture()
def env():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db: Session = SessionLocal()
    db.add_all(
        [
            Tenant(id=1, external_id="t1", name="Donor A", status="active", metadata_={}),
            Tenant(id=2, external_id="t2", name="Empty B", status="active", metadata_={}),
            Tenant(id=3, external_id="t3", name="Richer C", status="active", metadata_={}),
        ]
    )
    target = Company(
        id=1,
        ticker="ACME",
        name="Acme Corp",
        exchange="NASDAQ",
        currency="USD",
        cik="0000123456",
        sector="Technology",
        industry="Software",
        company_type="mature",
        valuation_model="standard_dcf",
        factor_tags=["saas"],
    )
    peers = [
        Company(
            id=10 + i,
            ticker=f"PR{i}",
            name=f"Peer {i}",
            exchange="NASDAQ",
            currency="USD",
            sector="Technology",
            industry="Software",
            company_type="mature",
            valuation_model="standard_dcf",
            factor_tags=["saas"],
        )
        for i in range(1, 5)
    ]
    db.add_all([target, *peers])
    db.commit()

    app = FastAPI()
    app.include_router(companies_route.router, prefix="/api/companies")
    app.include_router(estimates_route.router, prefix="/api/companies")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    try:
        yield client, db, target, peers
    finally:
        db.close()
        engine.dispose()


def _seed_annual_and_quarterly_facts(
    db: Session,
    tenant_id: int,
    company_id: int,
    *,
    revenue_fy25: Decimal,
    source_type: str = "SEC",
    doc_id: int | None = None,
) -> list[FinancialFact]:
    db.info["tenant_id"] = tenant_id
    facts = [
        FinancialFact(
            tenant_id=tenant_id,
            company_id=company_id,
            metric="revenue",
            value=revenue_fy25,
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_id=doc_id,
            source_type=source_type,
            is_reported=True,
            filed=date(2026, 2, 15),
            accession_number="0000123456-26-000001",
            confidence=Decimal("0.95"),
        ),
        FinancialFact(
            tenant_id=tenant_id,
            company_id=company_id,
            metric="net_income",
            value=revenue_fy25 * Decimal("0.20"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_id=doc_id,
            source_type=source_type,
            is_reported=True,
            filed=date(2026, 2, 15),
            confidence=Decimal("0.95"),
        ),
        FinancialFact(
            tenant_id=tenant_id,
            company_id=company_id,
            metric="gross_profit",
            value=revenue_fy25 * Decimal("0.70"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_id=doc_id,
            source_type=source_type,
            is_reported=True,
            filed=date(2026, 2, 15),
            confidence=Decimal("0.95"),
        ),
        FinancialFact(
            tenant_id=tenant_id,
            company_id=company_id,
            metric="operating_income",
            value=revenue_fy25 * Decimal("0.30"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_id=doc_id,
            source_type=source_type,
            is_reported=True,
            filed=date(2026, 2, 15),
            confidence=Decimal("0.95"),
        ),
        FinancialFact(
            tenant_id=tenant_id,
            company_id=company_id,
            metric="total_equity",
            value=revenue_fy25 * Decimal("1.50"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_id=doc_id,
            source_type=source_type,
            is_reported=True,
            filed=date(2026, 2, 15),
            confidence=Decimal("0.95"),
        ),
        FinancialFact(
            tenant_id=tenant_id,
            company_id=company_id,
            metric="market_cap",
            value=revenue_fy25 * Decimal("5"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_type="Finnhub",
            is_reported=True,
            confidence=Decimal("0.85"),
        ),
    ]
    db.add_all(facts)
    db.flush()
    return facts


def test_empty_tenant_sees_shared_facts_terminal_ttm_and_metrics_with_strict_precedence(env):
    client, db, target, _ = env
    db.info["tenant_id"] = 1
    sec_doc = Document(
        tenant_id=1,
        company_id=target.id,
        title="ACME 10-K 2025",
        source_type="SEC",
        source_url="https://www.sec.gov/Archives/edgar/data/123456/000012345626000001/acme-10k.htm",
        published_at=NOW,
    )
    db.add(sec_doc)
    db.flush()
    _seed_annual_and_quarterly_facts(db, 1, target.id, revenue_fy25=Decimal("1000"), doc_id=sec_doc.id)
    db.add(
        CalculatedMetric(
            tenant_id=1,
            company_id=target.id,
            metric="net_margin",
            value=Decimal("0.20000000"),
            unit="decimal",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            status="ok",
            definition_version="NET_MARGIN_V1",
            formula="net_income / revenue",
            calculation_trace={"inputs": {"revenue": {"source_type": "SEC"}}},
            confidence=Decimal("0.95"),
        )
    )
    db.commit()

    # Empty tenant 2 sees Tenant 1's public facts, terminal, TTM, and calculated metrics
    db.info["tenant_id"] = 2
    facts_res = client.get("/api/companies/ACME/facts")
    assert facts_res.status_code == 200
    facts_json = facts_res.json()
    assert len(facts_json) == 5  # el hecho Finnhub (BYOK) ya no se dona entre espacios
    rev = next(f for f in facts_json if f["metric"] == "revenue")
    assert Decimal(str(rev["value"])) == Decimal("1000")
    assert rev["source_url"] == sec_doc.source_url
    assert rev["source_title"] == "ACME 10-K 2025"

    term_res = client.get("/api/companies/ACME/financial-terminal?metrics=revenue,net_margin")
    assert term_res.status_code == 200
    term_metrics = {m["metric"]: m for m in term_res.json()["metrics"]}
    assert term_metrics["revenue"]["status"] == "available"
    assert term_metrics["revenue"]["series"][0]["source"]["url"] == sec_doc.source_url
    assert term_metrics["net_margin"]["status"] == "available"

    ttm_res = client.get("/api/companies/ACME/ttm")
    assert ttm_res.status_code == 200
    ttm_rev = next(m for m in ttm_res.json()["metrics"] if m["metric"] == "revenue")
    assert Decimal(str(ttm_rev["value"])) == Decimal("1000")

    calc_res = client.get("/api/companies/ACME/metrics/calculated")
    assert calc_res.status_code == 200
    assert calc_res.json()["status"] == "persisted"
    assert [m["metric"] for m in calc_res.json()["metrics"]] == ["net_margin"]

    # Own-tenant strict precedence: once Tenant 2 has ANY own fact for ACME,
    # Tenant 1's facts are NEVER mixed in (even for other metrics like net_income).
    db.add(
        FinancialFact(
            tenant_id=2,
            company_id=target.id,
            metric="revenue",
            value=Decimal("2222"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            fiscal_quarter="FY",
            source_type="SEC",
            is_reported=True,
        )
    )
    db.commit()

    own_facts = client.get("/api/companies/ACME/facts").json()
    assert [(f["metric"], Decimal(str(f["value"]))) for f in own_facts] == [
        ("revenue", Decimal("2222"))
    ]
    assert client.get("/api/companies/ACME/facts?metric=net_income").json() == []
    own_ttm = build_company_ttm(db, target)
    own_ttm_ni = next(m for m in own_ttm["metrics"] if m["metric"] == "net_income")
    assert own_ttm_ni["value"] is None
    own_term = FinancialTerminalService().build(db, target, metrics=["revenue", "net_income"])
    assert own_term["metrics"][1]["status"] == "missing"


def test_private_manual_revised_and_tombstoned_rows_never_leak(env):
    client, db, target, _ = env
    db.info["tenant_id"] = 1
    priv_doc = Document(
        tenant_id=1,
        company_id=target.id,
        title="Secret Own Thesis",
        source_type="own_thesis",
        source_url="https://private.local/thesis",
    )
    tomb_doc = Document(
        tenant_id=1,
        company_id=target.id,
        title="Deleted Doc",
        source_type="SEC",
        source_url="https://sec.gov/deleted",
        retention_tombstoned_at=NOW,
    )
    pub_doc = Document(
        tenant_id=1,
        company_id=target.id,
        title="Public 10-K",
        source_type="SEC",
        source_url="https://www.sec.gov/public-10k.htm",
    )
    db.add_all([priv_doc, tomb_doc, pub_doc])
    db.flush()

    revised_fact = FinancialFact(
        tenant_id=1,
        company_id=target.id,
        metric="ebitda",
        value=Decimal("999"),
        unit="USD",
        period="2025-12-31:FY",
        fiscal_year=2025,
        source_type="SEC",
        source_id=pub_doc.id,
    )
    manual_fact = FinancialFact(
        tenant_id=1,
        company_id=target.id,
        metric="revenue",
        value=Decimal("777"),
        unit="USD",
        period="2025-12-31:FY",
        fiscal_year=2025,
        source_type="manual",
    )
    priv_doc_fact = FinancialFact(
        tenant_id=1,
        company_id=target.id,
        metric="net_income",
        value=Decimal("555"),
        unit="USD",
        period="2025-12-31:FY",
        fiscal_year=2025,
        source_type="SEC",
        source_id=priv_doc.id,
    )
    tomb_fact = FinancialFact(
        tenant_id=1,
        company_id=target.id,
        metric="total_debt",
        value=Decimal("444"),
        unit="USD",
        period="2025-12-31:FY",
        fiscal_year=2025,
        source_type="SEC",
        source_id=tomb_doc.id,
    )
    db.add_all([revised_fact, manual_fact, priv_doc_fact, tomb_fact])
    db.flush()

    db.add(
        FactRevision(
            tenant_id=1,
            financial_fact_id=revised_fact.id,
            previous_value=Decimal("888"),
            new_value=Decimal("999"),
            reason="Human override",
            status="approved",
            canonical_version=1,
        )
    )
    db.add(
        CalculatedMetric(
            tenant_id=1,
            company_id=target.id,
            metric="net_margin",
            value=Decimal("0.71"),
            unit="decimal",
            period="2025-12-31:FY",
            fiscal_year=2025,
            status="ok",
            formula="net_income / revenue",
            source_fact_ids=[manual_fact.id],
            calculation_trace={"inputs": {"revenue": {"source_type": "manual"}}},
        )
    )
    db.add(
        FinancialStatement(
            tenant_id=1,
            company_id=target.id,
            statement_type="income",
            period="2025-12-31:FY",
            fiscal_year=2025,
            source_id=priv_doc.id,
            facts={"revenue": "555"},
        )
    )
    db.add(
        FinancialStatement(
            tenant_id=1,
            company_id=target.id,
            statement_type="income",
            period="2025-12-31:FY",
            fiscal_year=2025,
            source_id=pub_doc.id,
            facts={"revenue": "100"},
        )
    )
    db.commit()

    db.info["tenant_id"] = 2
    assert client.get("/api/companies/ACME/facts").json() == []
    assert client.get("/api/companies/ACME/metrics/calculated").json()["metrics"] == []
    stmts = shared_public_statements(db, target.id)
    assert len(stmts) == 1
    assert stmts[0].facts == {"revenue": "100"}


def test_deterministic_donor_selection_picks_richest_and_never_mixes_donors(env):
    _, db, target, _ = env
    # Tenant 1 has 1 metric
    db.info["tenant_id"] = 1
    db.add(
        FinancialFact(
            tenant_id=1,
            company_id=target.id,
            metric="revenue",
            value=Decimal("100"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            source_type="SEC",
        )
    )
    db.add(
        FinancialFact(
            tenant_id=1,
            company_id=target.id,
            metric="unique_to_t1",
            value=Decimal("42"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            source_type="SEC",
        )
    )
    db.commit()

    # Tenant 3 is richer (6 distinct metrics)
    _seed_annual_and_quarterly_facts(db, 3, target.id, revenue_fy25=Decimal("3000"))
    db.commit()

    db.info["tenant_id"] = 2
    facts = shared_public_facts(db, target.id)
    metrics = {f.metric for f in facts}
    assert "unique_to_t1" not in metrics
    assert {f.tenant_id for f in facts} == {3}
    rev = next(f for f in facts if f.metric == "revenue")
    assert rev.value == Decimal("3000")


def test_snapshot_counts_share_public_facts_and_calculated_metrics_with_own_precedence(env):
    _, db, target, _ = env
    db.info["tenant_id"] = 1
    _seed_annual_and_quarterly_facts(db, 1, target.id, revenue_fy25=Decimal("1000"))
    # Add a manual fact that must NOT be counted for Tenant 2
    db.add(
        FinancialFact(
            tenant_id=1,
            company_id=target.id,
            metric="manual_note_metric",
            value=Decimal("1"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            source_type="manual",
        )
    )
    db.add(
        CalculatedMetric(
            tenant_id=1,
            company_id=target.id,
            metric="roe",
            value=Decimal("0.15"),
            unit="decimal",
            period="2025-12-31:FY",
            fiscal_year=2025,
            status="ok",
            formula="net_income / total_equity",
        )
    )
    db.commit()

    db.info["tenant_id"] = 2
    svc = CompanySnapshotService()
    single = svc.build(db, target)
    batch = svc.build_many(db, [target])[target.id]
    for snap in (single, batch):
        assert snap.counts.facts == 5  # excludes the manual fact and the Finnhub BYOK fact
        assert snap.counts.calculated_metrics == 1
        assert "financial_facts" not in snap.research_health.missing
        # Private layers stay 0
        assert snap.counts.documents == 0
        assert snap.counts.claims == 0
        assert snap.in_portfolio is False

    # Own-tenant precedence
    db.add(
        FinancialFact(
            tenant_id=2,
            company_id=target.id,
            metric="revenue",
            value=Decimal("500"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_year=2025,
            source_type="SEC",
        )
    )
    db.commit()
    assert svc.build(db, target).counts.facts == 1
    assert svc.build_many(db, [target])[target.id].counts.facts == 1


def test_peer_comparison_shares_public_facts_and_respects_own_and_manual_boundaries(env):
    client, db, target, peers = env
    db.info["tenant_id"] = 1
    _seed_annual_and_quarterly_facts(db, 1, target.id, revenue_fy25=Decimal("1000"))
    for idx, peer in enumerate(peers, start=1):
        _seed_annual_and_quarterly_facts(
            db, 1, peer.id, revenue_fy25=Decimal(str(500 * idx))
        )
        # Private manual fact on peer must never leak
        db.add(
            FinancialFact(
                tenant_id=1,
                company_id=peer.id,
                metric="ebitda",
                value=Decimal("99999"),
                unit="USD",
                period="2025-12-31:FY",
                fiscal_year=2025,
                source_type="manual",
            )
        )
    # Private manual peer relationship on Tenant 1 must never leak
    db.add(
        PeerRelationship(
            tenant_id=1,
            company_id=target.id,
            peer_company_id=peers[0].id,
            score=Decimal("0.99"),
            selected=True,
            rationale=["private manual peer"],
        )
    )
    db.commit()

    db.info["tenant_id"] = 2
    res = client.get("/api/companies/ACME/peers/comparison")
    assert res.status_code == 200
    payload = res.json()
    assert payload["basis"] == "multifactor_business_model_stage_size"  # NOT manual_then_multifactor
    assert payload["peer_count"] >= 3
    assert payload["benchmarks"]["net_margin"]["peer_median"] is not None
    assert Decimal(payload["benchmarks"]["net_margin"]["target_value"]) == Decimal("0.20000000")

    # Tenant 2 adds its own facts ONLY for target (net_income = 50% of revenue)
    db.add_all(
        [
            FinancialFact(
                tenant_id=2,
                company_id=target.id,
                metric="revenue",
                value=Decimal("2000"),
                unit="USD",
                period="2025-12-31:FY",
                fiscal_year=2025,
                source_type="SEC",
            ),
            FinancialFact(
                tenant_id=2,
                company_id=target.id,
                metric="net_income",
                value=Decimal("1000"),
                unit="USD",
                period="2025-12-31:FY",
                fiscal_year=2025,
                source_type="SEC",
            ),
        ]
    )
    db.commit()
    res2 = PeerComparisonService().compare(db, target, refresh=False)
    assert Decimal(res2["benchmarks"]["net_margin"]["target_value"]) == Decimal("0.50000000")
    assert res2["peer_count"] >= 3


def test_guidance_and_own_consensus_share_official_only_never_manual_or_notes(env):
    client, db, target, _ = env
    db.info["tenant_id"] = 1
    _seed_annual_and_quarterly_facts(db, 1, target.id, revenue_fy25=Decimal("1000"))
    # Official guidance (extract/oficial) -> shareable
    db.add(
        DeclaredInputValue(
            tenant_id=1,
            company_id=target.id,
            input_key="guidance.revenue.fy2026",
            segment_key="",
            low=Decimal("1100"),
            base=Decimal("1200"),
            high=Decimal("1300"),
            unit="USD",
            status="oficial",
            method="extract",
            source_url="https://www.sec.gov/8k.htm",
            source_quote="Expects 2026 revenue of $1,100 to $1,300.",
            as_of=date(2026, 3, 1),
            metadata_={"kind": "company_guidance", "metric": "revenue", "period": "fy2026"},
        )
    )
    # Manual override on another guidance key -> MUST NEVER share
    db.add(
        DeclaredInputValue(
            tenant_id=1,
            company_id=target.id,
            input_key="guidance.ebitda.fy2026",
            segment_key="",
            base=Decimal("9999"),
            unit="USD",
            status="manual",
            method="manual",
            as_of=date(2026, 3, 1),
            metadata_={"kind": "company_guidance", "metric": "ebitda", "period": "fy2026"},
        )
    )
    # System frozen estimate -> shareable
    db.add(
        DeclaredInputValue(
            tenant_id=1,
            company_id=target.id,
            input_key="estimate.revenue.fy2026",
            segment_key="",
            low=Decimal("1050"),
            base=Decimal("1150"),
            high=Decimal("1250"),
            unit="USD",
            status="derivado",
            method="derive",
            as_of=date(2026, 1, 15),
            metadata_={"source": "modelo"},
        )
    )
    # Private analyst note -> MUST NEVER share
    db.add(
        AnalystNote(
            tenant_id=1,
            ticker="ACME",
            firm="Secret Research",
            firm_key="secret_research",
            note_date=date(2026, 3, 1),
            action="other",
            source_type="other",
            verification="verificado",
            dedupe_key="secret-research-acme-2026-03-01",
            estimates={"revenue": {"2026": 9.99}},
        )
    )
    db.commit()

    db.info["tenant_id"] = 2
    g_rows = read_company_guidance_rows(db, target.id, tenant_id=2)
    assert [r.input_key for r in g_rows] == ["guidance.revenue.fy2026"]
    assert [r["key"] for r in company_guidance_rows(db, target)] == ["guidance.revenue.fy2026"]
    sotp_g = _company_guidance_outputs(db, target, 2)
    assert len(sotp_g) == 1 and sotp_g[0].data["metric"] == "revenue"

    res = client.get("/api/companies/ACME/own-consensus")
    assert res.status_code == 200
    body = res.json()
    rev_26 = next(c for c in body["cells"] if c["key"] == "estimate.revenue.fy2026")
    assert rev_26["status"] == "estimado"
    assert rev_26["source"] == "guia"
    assert rev_26["mid"] == 1200.0
    assert "Secret Research" not in str(body)

    # Estimate accuracy sees frozen system estimate from Tenant 1
    acc = company_accuracy(db, target, 2)
    assert acc["ticker"] == "ACME"
    # Fact source link works for empty Tenant 2
    link = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert link.status_code == 200
    assert link.json()["value"] == 1000.0

    # Own manual override on Tenant 2 takes strict precedence and blocks donor guidance
    db.add(
        DeclaredInputValue(
            tenant_id=2,
            company_id=target.id,
            input_key="guidance.revenue.fy2026",
            segment_key="",
            base=Decimal("5555"),
            unit="USD",
            status="manual",
            method="manual",
            as_of=date(2026, 4, 1),
            metadata_={"kind": "company_guidance", "metric": "revenue", "period": "fy2026"},
        )
    )
    db.commit()
    consensus_own = build_company_consensus(db, target, 2, today=TODAY)
    rev_own = next(c for c in consensus_own["cells"] if c["key"] == "estimate.revenue.fy2026")
    assert rev_own["mid"] == 5555.0


def test_thesis_evidence_reuses_existing_public_facts_and_sec_filings(env):
    _, db, target, _ = env
    db.info["tenant_id"] = 1
    sec_url = "https://www.sec.gov/Archives/edgar/data/123456/000012345626000001/acme-10k.htm"
    sec_doc = Document(
        tenant_id=1,
        company_id=target.id,
        title="10-K presentado ante la SEC",
        source_type="SEC",
        source_url=sec_url,
        published_at=NOW,
        metadata_={"form": "10-K", "filing_date": "2026-02-15"},
    )
    priv_doc = Document(
        tenant_id=1,
        company_id=target.id,
        title="Private Own Thesis",
        source_type="own_thesis",
        source_url="https://private.local/own-thesis",
        published_at=NOW,
    )
    db.add_all([sec_doc, priv_doc])
    db.flush()
    db.add_all(
        [
            DocumentChunk(tenant_id=1, document_id=sec_doc.id, chunk_index=0, text="Official 10-K MD&A text"),
            DocumentChunk(tenant_id=1, document_id=priv_doc.id, chunk_index=0, text="Private notes"),
        ]
    )
    _seed_annual_and_quarterly_facts(db, 1, target.id, revenue_fy25=Decimal("1000"), doc_id=sec_doc.id)
    db.commit()

    db.info["tenant_id"] = 2
    svc = ThesisEvidenceService()
    fund = svc._ingest_fundamentals_with_fallback(db, target, target.cik)
    assert fund["status"] == "ok"
    assert fund["shared"] is True
    assert fund["facts_imported"] == 0
    assert "revenue" in fund["metrics"]

    filings = svc._ingest_filings(db, target, target.cik)
    assert filings["status"] == "ok"
    assert filings["shared"] is True
    assert filings["documents_created"] == 0
    assert filings["items"][0]["url"] == sec_url

    assert annual_report_has_text(db, target.id, sec_url) is True
    assert annual_report_has_text(db, target.id, priv_doc.source_url) is False

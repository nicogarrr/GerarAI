"""Shared read-only fallback across tenants for fair values, bottlenecks, and track record.

Public company analysis and market signals should benefit new users from minute 1:
- Tenant B sees Tenant A's ``published`` thesis fair values and ``final`` valuation models
  when Tenant B has none of its own, while never seeing Tenant A's ``draft`` or
  ``insufficient_data`` rows.
- Tenant B sees Tenant A's detected bottleneck themes (``scope="shared"``) and public
  evidence links (news, filings, fund letters), while never seeing ``own_thesis`` docs.
- Tenant B sees Tenant A's matured ``published`` track record (``scope="shared"``) when
  Tenant B has no matured samples yet, while never seeing ``draft`` track record rows.
- Own-tenant rows always take precedence over shared rows.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.bottlenecks import list_bottlenecks
from app.models import (
    BottleneckSignal,
    Company,
    FundamentalModelVersion,
    KnowledgeChunk,
    KnowledgeDocument,
    NewsEvent,
    Tenant,
    ThesisRealizedReturn,
    ThesisVersion,
    ValuationModel,
    ValuationOutput,
)
from app.models.entities import Base
from app.services import fair_value_service as fvs
from app.services.thesis_track_record_service import company_track_record, tenant_track_record


@pytest.fixture()
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        t1 = Tenant(id=1, external_id="t1", name="Owner", status="active", metadata_={})
        t2 = Tenant(id=2, external_id="t2", name="NewUser", status="active", metadata_={})
        pub = Company(
            id=1,
            ticker="PUBC",
            name="Published Co",
            exchange="NASDAQ",
            currency="USD",
            company_type="mature",
            valuation_model="dcf",
        )
        drft = Company(
            id=2,
            ticker="DRFT",
            name="Draft Co",
            exchange="NASDAQ",
            currency="USD",
            company_type="mature",
            valuation_model="dcf",
        )
        mco = Company(
            id=3,
            ticker="MFINAL",
            name="Final Model Co",
            exchange="NYSE",
            currency="USD",
            company_type="mature",
            valuation_model="dcf",
        )
        db.add_all([t1, t2, pub, drft, mco])
        db.flush()
        today = date.today()
        now = datetime.now(UTC)

        # Published thesis on T1 (should be shared with T2)
        db.add(
            ThesisVersion(
                tenant_id=1,
                company_id=1,
                version=1,
                status="published",
                rating="buy",
                executive_summary="Pub",
                thesis_markdown="# Pub",
                expected_value=Decimal("250.00"),
                valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"},
                created_at=now,
                updated_at=now,
            )
        )
        # Draft thesis on T1 (must NEVER be shared with T2)
        db.add(
            ThesisVersion(
                tenant_id=1,
                company_id=2,
                version=1,
                status="draft",
                rating="buy",
                executive_summary="Draft",
                thesis_markdown="# Draft",
                expected_value=Decimal("999.00"),
                created_at=now,
                updated_at=now,
            )
        )
        # Final ValuationModel + Output on T1 (must be shared with T2)
        vm_final = ValuationModel(
            tenant_id=1,
            company_id=3,
            model_type="dcf",
            version=1,
            status="final",
            created_at=now,
        )
        # Draft ValuationModel on T1 for company 2 (must NEVER be shared with T2)
        vm_draft = ValuationModel(
            tenant_id=1,
            company_id=2,
            model_type="dcf",
            version=1,
            status="draft",
            created_at=now,
        )
        db.add_all([vm_final, vm_draft])
        db.flush()
        db.add_all(
            [
                ValuationOutput(
                    valuation_model_id=vm_final.id,
                    tenant_id=1,
                    output_payload={"expected_value": 145.5, "base_value": 145.5, "value_currency": "USD", "value_per_share_basis": "ordinary_share"},
                ),
                ValuationOutput(
                    valuation_model_id=vm_draft.id,
                    tenant_id=1,
                    output_payload={"expected_value": 777.0, "base_value": 777.0, "value_currency": "USD", "value_per_share_basis": "ordinary_share"},
                ),
            ]
        )

        # T1: noticia con permiso explícito, noticia sin permiso, carta
        # pública con licencia y tesis propia privada.
        n1 = NewsEvent(
            tenant_id=1, title="Grid shortages", url="https://news.example/grid",
            date=now, source="press", metadata_={"public": True},
        )
        n2 = NewsEvent(
            tenant_id=1, title="Transformer queue", url="https://news.example/trafo",
            date=now, source="press",
        )
        kdoc_pub = KnowledgeDocument(
            tenant_id=1,
            title="Public Letter",
            document_type="fund_letter",
            source_url="https://letter.example/q3",
            publication_date=today,
            status="ready",
            metadata_={"public": True, "public_license": "public_investor_letter"},
        )
        kdoc_priv = KnowledgeDocument(
            tenant_id=1,
            title="Secret Own Thesis",
            document_type="own_thesis",
            source_url="https://private.example/secret",
            publication_date=today,
            status="ready",
        )
        db.add_all([n1, n2, kdoc_pub, kdoc_priv])
        db.flush()
        kc_pub = KnowledgeChunk(tenant_id=1, knowledge_document_id=kdoc_pub.id, chunk_index=0, content="Pub")
        kc_priv = KnowledgeChunk(tenant_id=1, knowledge_document_id=kdoc_priv.id, chunk_index=0, content="Priv")
        db.add_all([kc_pub, kc_priv])
        db.flush()
        db.add(
            BottleneckSignal(
                tenant_id=1,
                theme="Semiconductores",
                evidence_ids=[
                    f"news_event:{n1.id}",
                    f"news_event:{n2.id}",
                    f"knowledge_chunk:{kc_pub.id}",
                    f"knowledge_chunk:{kc_priv.id}",
                ],
                n_sources=2,
                first_seen=now,
                last_seen=now,
            )
        )

        # Track record rows on T1: 1 published (shareable), 1 draft (private)
        db.add_all(
            [
                ThesisRealizedReturn(
                    tenant_id=1,
                    thesis_version_id=1,
                    company_id=1,
                    ticker="PUBC",
                    thesis_version=1,
                    thesis_published_at=now,
                    thesis_status="published",
                    judgement_status="complete",
                    judgement_horizon="6M",
                    horizons=[
                        {
                            "horizon": "6M",
                            "status": "matured",
                            "direction_hit": True,
                            "abs_error": 0.12,
                            "signed_error": 0.12,
                            "touched": True,
                            "upside_at_entry": 0.2,
                            "realized_return": 0.18,
                        }
                    ],
                    outcome="hit",
                    computed_at=now,
                    revisions=[],
                    metadata_={},
                ),
                ThesisRealizedReturn(
                    tenant_id=1,
                    thesis_version_id=2,
                    company_id=2,
                    ticker="DRFT",
                    thesis_version=1,
                    thesis_published_at=now,
                    thesis_status="draft",
                    judgement_status="complete",
                    judgement_horizon="6M",
                    horizons=[
                        {
                            "horizon": "6M",
                            "status": "matured",
                            "direction_hit": False,
                            "abs_error": 0.9,
                            "signed_error": 0.9,
                            "touched": False,
                            "upside_at_entry": 0.5,
                            "realized_return": -0.2,
                        }
                    ],
                    outcome="miss",
                    computed_at=now,
                    revisions=[],
                    metadata_={},
                ),
            ]
        )
        db.commit()
        db.info["tenant_id"] = 2
        yield db
    engine.dispose()


def test_shared_fair_value_only_exposes_published_theses_and_final_models(world: Session):
    companies = world.query(Company).order_by(Company.id).all()
    readings = fvs.resolve_fair_values(world, companies)

    # Company 1: published thesis from T1 shared read-only
    assert readings[1]["value"] == pytest.approx(250.0)
    assert readings[1]["source"] == "tesis"
    # Company 2: T1 only had draft thesis + draft model -> withheld cleanly
    assert readings[2]["value"] is None
    assert readings[2]["source"] is None
    # Company 3: final ValuationModel from T1 shared read-only
    assert readings[3]["value"] == pytest.approx(145.5)
    assert readings[3]["source"] == "motor"

    # Own tenant wins as soon as T2 publishes its own publishable thesis on Company 1
    world.add(
        FundamentalModelVersion(
            tenant_id=2,
            company_id=1,
            version=1,
            engine_version="test",
            algorithm_version="test",
            framework_key="dcf",
            horizon_years=10,
            status="ok",
            publishable=True,
            input_fingerprint="t2-input",
            forecast_fingerprint="t2-forecast",
            market_snapshot_fingerprint="t2-market",
            valuation_snapshot_fingerprint="t2-val",
        )
    )
    world.add(
        ThesisVersion(
            tenant_id=2,
            company_id=1,
            version=1,
            status="published",
            rating="hold",
            executive_summary="Own",
            thesis_markdown="# Own",
            expected_value=Decimal("310.00"),
            valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"},
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    world.commit()
    own_reading = fvs.resolve_fair_values(world, [companies[0]])[1]
    assert own_reading["value"] == pytest.approx(310.0)


def test_shared_bottlenecks_excludes_private_own_thesis_evidence(world: Session):
    res = list_bottlenecks(world)
    assert res.scope == "shared"
    semi = res.signals[0]
    assert semi.theme == "Semiconductores"
    assert semi.status == "detectado"
    urls = {item.url for item in semi.evidence if item.url}
    assert "https://news.example/grid" in urls
    assert "https://letter.example/q3" in urls
    assert "https://news.example/trafo" not in urls
    assert "https://private.example/secret" not in urls

    # Own detected signal restores scope="tenant"
    now = datetime.now(UTC)
    world.add(
        BottleneckSignal(
            tenant_id=2,
            theme="Semiconductores",
            evidence_ids=[],
            n_sources=3,
            first_seen=now,
            last_seen=now,
        )
    )
    world.commit()
    own_res = list_bottlenecks(world)
    assert own_res.scope == "tenant"


def test_shared_track_record_serves_only_published_matured_rows(world: Session):
    agg = tenant_track_record(world)
    assert agg["scope"] == "shared"
    assert agg["status"] == "ready"
    assert agg["horizons"]["6M"]["samples"] == 1
    assert [t["ticker"] for t in agg["tickers"]] == ["PUBC"]

    pub_co = world.query(Company).filter(Company.id == 1).one()
    co_tr = company_track_record(world, pub_co)
    assert co_tr["scope"] == "shared"
    assert co_tr["status"] == "ready"
    assert co_tr["horizons"]["6M"]["hits"] == 1

    # Draft company has no published track record
    drft_co = world.query(Company).filter(Company.id == 2).one()
    drft_tr = company_track_record(world, drft_co)
    assert drft_tr["status"] == "no_data"

    # Once T2 has its own matured sample, scope flips back to "tenant"
    now = datetime.now(UTC)
    world.add(
        ThesisRealizedReturn(
            tenant_id=2,
            thesis_version_id=99,
            company_id=2,
            ticker="DRFT",
            thesis_version=1,
            thesis_published_at=now,
            thesis_status="published",
            judgement_status="complete",
            judgement_horizon="6M",
            horizons=[
                {
                    "horizon": "6M",
                    "status": "matured",
                    "direction_hit": True,
                    "abs_error": 0.05,
                    "signed_error": -0.05,
                    "touched": True,
                    "upside_at_entry": 0.15,
                    "realized_return": 0.2,
                }
            ],
            outcome="hit",
            computed_at=now,
            revisions=[],
            metadata_={},
        )
    )
    world.commit()
    own_agg = tenant_track_record(world)
    assert own_agg["scope"] == "tenant"
    assert [t["ticker"] for t in own_agg["tickers"]] == ["DRFT"]

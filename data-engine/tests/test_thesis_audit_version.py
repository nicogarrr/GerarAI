"""A source audit can only open its exact, readable publication, never /latest."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import sources, thesis
from app.core.database import get_db
from app.models.entities import Base, Company, FundamentalModelVersion, SourceAudit, Tenant, ThesisVersion


@pytest.fixture()
def history():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        db.add_all([Tenant(id=i, external_id=f"workspace-{i}") for i in (1, 2)])
        db.add_all([
            Company(id=i, ticker=ticker, name=ticker, exchange="TEST", currency="USD",
                    company_type="mature", valuation_model="dcf")
            for i, ticker in enumerate(("DEMO", "OTHER"), start=1)
        ])
        db.flush()
        for tenant_id, company_id, version, status, row_id in (
            (1, 1, 11, "published", 711),
            (1, 1, 14, "final", 714),
            (1, 2, 11, "published", 811),
            (2, 1, 11, "published", 911),
            (2, 1, 15, "draft", 915),
        ):
            db.add(ThesisVersion(id=row_id, tenant_id=tenant_id, company_id=company_id,
                                 version=version, status=status, thesis_markdown=f"memo-{row_id}",
                                 executive_summary=f"summary-{row_id}"))
            db.add(SourceAudit(tenant_id=tenant_id, thesis_version_id=row_id, passed=True))
        db.add_all([
            FundamentalModelVersion(
                tenant_id=owner, company_id=company, version=1, engine_version="test",
                algorithm_version="test", framework_key="dcf", horizon_years=10, status="ok",
                publishable=True, input_fingerprint="input", forecast_fingerprint="forecast",
                market_snapshot_fingerprint="market", valuation_snapshot_fingerprint="valuation",
            )
            for owner, company in ((1, 1), (1, 2), (2, 1))
        ])
        db.commit()
        db.info["tenant_id"] = 1
        app = FastAPI()
        app.include_router(sources.router, prefix="/api/sources")
        app.include_router(thesis.router, prefix="/api/thesis")
        app.dependency_overrides[get_db] = lambda: db
        with TestClient(app) as client:
            yield client, db
    engine.dispose()


def test_audit_lookup_uses_id_before_pagination_not_the_version_number(history):
    client, db = history
    audits = client.get("/api/sources/audits?ticker=DEMO").json()
    assert sorted((a["thesis_version"], a["thesis_version_id"], a["thesis_published"]) for a in audits) == [
        (11, 711, True), (14, 714, False),
    ]
    versions = "/api/thesis/DEMO/versions?page_size=1"
    assert client.get(versions).json()[0]["id"] == 714
    [pinned] = client.get(f"{versions}&published_version_id=711").json()
    assert (pinned["version"], pinned["id"], pinned["thesis_markdown"]) == (11, 711, "memo-711")
    # Same visible number on a second company and a second account must not match.
    for missing in (11, 714, 811, 911, 915, 123456):
        response = client.get(f"{versions}&published_version_id={missing}")
        assert (response.status_code, response.json()) == (200, [])
    assert client.get("/api/thesis/MISSING/versions?published_version_id=711").json() == []
    assert client.get("/api/thesis/MISSING/versions").status_code == 404
    db.info["tenant_id"] = 2
    assert client.get(f"{versions}&published_version_id=711").json() == []
    assert client.get(f"{versions}&published_version_id=911").json()[0]["id"] == 911
    assert client.get(f"{versions}&published_version_id=915").json() == []
    for invalid_tenant in (None, True, 0, "1"):
        db.info["tenant_id"] = invalid_tenant
        assert client.get(f"{versions}&published_version_id=711").json() == []


def test_latest_published_is_scoped_and_not_hidden_by_25_newer_drafts(history):
    client, db = history
    db.add_all([
        ThesisVersion(
            tenant_id=1, company_id=1, version=i, status="draft", thesis_markdown="draft", executive_summary="draft",
        )
        for i in range(20, 45)
    ])
    db.commit()
    db.info["tenant_id"] = 2
    db.add(ThesisVersion(
        tenant_id=2, company_id=1, version=50, status="published", thesis_markdown="other", executive_summary="other",
    ))
    db.commit()
    db.info["tenant_id"] = 1

    page_one = client.get("/api/thesis/DEMO/versions").json()
    assert len(page_one) == 25 and all(row["status"] == "draft" for row in page_one)
    url = "/api/thesis/DEMO/latest-published"
    response = client.get(url)
    assert response.status_code == 200
    result = response.json()
    assert (result["id"], result["version"], result["thesis_markdown"]) == (711, 11, "memo-711")
    db.get(ThesisVersion, 711).status = "superseded"
    db.commit()
    absent = client.get(url)
    assert (absent.status_code, absent.json()) == (200, None)
    db.info["tenant_id"] = None
    assert client.get(url).status_code == 403


def test_latest_published_still_withholds_a_nonpublishable_model(history):
    client, db = history
    model = db.query(FundamentalModelVersion).filter_by(company_id=1, tenant_id=1).one()
    model.publishable = False
    db.commit()
    response = client.get("/api/thesis/DEMO/latest-published")
    assert response.status_code == 200
    assert response.json()["margin_of_safety_status"] == "withheld"
    assert "memo-711" not in response.json()["thesis_markdown"]


def test_recheck_publication_and_model_even_after_audit_was_loaded(history):
    client, db = history
    url = "/api/thesis/DEMO/versions?published_version_id=711"
    assert client.get(url).json()[0]["id"] == 711
    archived = db.get(ThesisVersion, 711)
    for status in ("draft", "approved", "draft_failed_audit", "superseded", "stale", "expired"):
        archived.status = status
        db.commit()
        assert client.get(url).json() == []
        audits = client.get("/api/sources/audits?ticker=DEMO").json()
        assert not any(row["thesis_published"] for row in audits)
    archived.status = "published"
    model = db.query(FundamentalModelVersion).filter_by(company_id=1, tenant_id=1).one()
    model.publishable = False
    db.commit()
    assert client.get(url).json() == []
    assert archived.thesis_markdown == "memo-711"
    for invalid in ("0", "-1", "2147483648", "1.5"):
        assert client.get(f"/api/thesis/DEMO/versions?published_version_id={invalid}").status_code == 422


def test_audit_cannot_link_a_version_owned_by_another_tenant(history):
    client, db = history
    # Inconsistent legacy linkage: the audit belongs to 1, but the version belongs to 2.
    db.add(SourceAudit(tenant_id=1, thesis_version_id=911, passed=True))
    db.commit()
    scoped = client.get("/api/sources/audits?ticker=DEMO").json()
    assert {row["thesis_version_id"] for row in scoped} == {711, 714}
    unfiltered = client.get("/api/sources/audits").json()
    assert sorted(row["thesis_version_id"] for row in unfiltered if row["thesis_published"]) == [711, 811]
    [dangling] = [row for row in unfiltered if row["thesis_version_id"] is None]
    assert dangling["thesis_version"] is None
    assert {row["thesis_version_id"] for row in unfiltered} == {711, 714, 811, None}

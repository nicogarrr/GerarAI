"""Frescura de afirmaciones vivas sobre claims.last_reviewed_at."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Claim, Company, Tenant, ThesisVersion
from app.models.entities import Base
from app.services.claim_freshness_service import build_claim_freshness
from tests.auth_helpers import auth_settings, signed_request

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.fixture
def setup():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = "tenant-test"
        company = Company(
            ticker="TEST",
            name="Test",
            currency="USD",
            exchange="NASDAQ",
            company_type="operating",
            valuation_model="unassigned",
        )
        db.add(company)
        db.flush()
        yield db, company


def claim(setup, statement, reviewed_days=None, created_days=10, **kw):
    db, company = setup
    row = Claim(
        company_id=company.id,
        statement=statement,
        last_reviewed_at=NOW - timedelta(days=reviewed_days) if reviewed_days is not None else None,
        created_at=NOW - timedelta(days=created_days),
        **kw,
    )
    db.add(row)
    db.flush()
    return row


def test_states_counts_and_order(setup):
    db, company = setup
    fresh = claim(setup, "fresca", reviewed_days=5)
    old = claim(setup, "vieja", reviewed_days=400)
    never = claim(setup, "nunca", created_days=50)
    out = build_claim_freshness(db, company, now=NOW)
    assert [c["claim_id"] for c in out["claims"]] == [old.id, never.id, fresh.id]
    states = {c["claim_id"]: c["state"] for c in out["claims"]}
    assert states == {fresh.id: "al_dia", old.id: "caducada", never.id: "nunca_revisada"}
    assert out["counts"] == {"al_dia": 1, "caducada": 1, "nunca_revisada": 1}
    assert out["needs_review"] == 2 and out["threshold_months"] == 12
    never_row = next(c for c in out["claims"] if c["claim_id"] == never.id)
    assert never_row["age_basis"] == "created_at" and never_row["age_days"] == 50
    assert never_row["last_reviewed_at"] is None
    old_row = next(c for c in out["claims"] if c["claim_id"] == old.id)
    assert old_row["age_basis"] == "last_reviewed_at" and old_row["age_days"] == 400
    assert old_row["last_reviewed_at"] == (NOW - timedelta(days=400)).isoformat()
    fresh_row = next(c for c in out["claims"] if c["claim_id"] == fresh.id)
    assert fresh_row["last_reviewed_at"] == (NOW - timedelta(days=5)).isoformat()


def test_claim_status_is_exposed_as_stored(setup):
    db, company = setup
    a = claim(setup, "una", reviewed_days=1, status="contradicted")
    b = claim(setup, "otra", reviewed_days=2, status="verified")
    got = {c["claim_id"]: c["status"] for c in build_claim_freshness(db, company, now=NOW)["claims"]}
    assert got == {a.id: "contradicted", b.id: "verified"}


def test_threshold_boundary_is_inclusive(setup):
    db, company = setup
    on_limit = claim(setup, "limite", reviewed_days=360)
    just_under = claim(setup, "casi", reviewed_days=359)
    states = {c["claim_id"]: c["state"] for c in build_claim_freshness(db, company, now=NOW)["claims"]}
    assert states[on_limit.id] == "caducada" and states[just_under.id] == "al_dia"
    short = {
        c["claim_id"]: c["state"] for c in build_claim_freshness(db, company, months=1, now=NOW)["claims"]
    }
    assert short[just_under.id] == "caducada"


def test_naive_datetimes_and_default_now_and_long_statement(setup):
    db, company = setup
    row = claim(setup, "x" * 500, reviewed_days=1)
    row.last_reviewed_at = (NOW - timedelta(days=1)).replace(tzinfo=None)
    db.flush()
    out = build_claim_freshness(db, company, now=NOW.replace(tzinfo=None))
    assert out["claims"][0]["age_days"] == 1 and len(out["claims"][0]["statement"]) == 300
    assert build_claim_freshness(db, company)["as_of"]


def test_future_review_is_not_negative_age(setup):
    db, company = setup
    claim(setup, "futura", reviewed_days=-3)
    assert build_claim_freshness(db, company, now=NOW)["claims"][0]["age_days"] == 0


def test_no_claims_and_missing_created_at(setup):
    db, company = setup
    out = build_claim_freshness(db, company, now=NOW)
    assert out["claims"] == [] and out["needs_review"] == 0


def test_only_current_thesis_version_and_unattached_claims_are_live(setup):
    db, company = setup
    v1 = ThesisVersion(
        company_id=company.id, version=1, status="final", thesis_markdown="a", executive_summary="a"
    )
    v2 = ThesisVersion(
        company_id=company.id, version=2, status="final", thesis_markdown="b", executive_summary="b"
    )
    db.add_all([v1, v2])
    db.flush()
    old = claim(setup, "version vieja", reviewed_days=1, thesis_version_id=v1.id)
    cur = claim(setup, "version vigente", reviewed_days=1, thesis_version_id=v2.id)
    free = claim(setup, "sin version", reviewed_days=1)
    ids = {c["claim_id"] for c in build_claim_freshness(db, company, now=NOW)["claims"]}
    assert ids == {cur.id, free.id} and old.id not in ids


SECRET = "claim-freshness-route-test-secret-32-chars!"


def _company_row():
    db = SessionLocal()
    ticker = f"ZC{uuid4().hex[:5]}".upper()
    db.add(
        Company(
            ticker=ticker,
            name="C",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    db.close()
    return ticker


def _seed(ticker, tenant_ext, statement):
    db = SessionLocal()
    tenant = db.query(Tenant).filter_by(external_id=tenant_ext).one()
    company = db.query(Company).filter_by(ticker=ticker).one()
    db.add(
        Claim(
            company_id=company.id,
            tenant_id=tenant.id,
            statement=statement,
            last_reviewed_at=datetime.now(UTC) - timedelta(days=500),
        )
    )
    db.commit()
    db.close()


def test_route_validation_404_and_isolation(monkeypatch):
    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    init_db()
    ext_a, ext_b = f"cf-{uuid4().hex[:8]}", f"cf-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add_all([Tenant(external_id=ext_a, name="a"), Tenant(external_id=ext_b, name="b")])
    db.commit()
    db.close()
    t1, t2 = _company_row(), _company_row()
    _seed(t1, ext_a, "de t1")
    _seed(t2, ext_a, "de t2")
    client = TestClient(main.app)

    def get(ext, ticker, qs=None):
        return signed_request(
            client, SECRET, ext, "u", "GET", f"/api/companies/{ticker}/claim-freshness", params=qs
        )

    one = get(ext_a, t1).json()
    assert [c["statement"] for c in one["claims"]] == ["de t1"] and one["counts"]["caducada"] == 1
    assert [c["statement"] for c in get(ext_a, t2).json()["claims"]] == ["de t2"]
    assert get(ext_b, t1).json()["claims"] == []
    assert get(ext_a, t1, {"months": 0}).status_code == 422
    assert get(ext_a, t1, {"months": 61}).status_code == 422
    assert get(ext_a, t1, {"months": 24}).status_code == 200
    assert get(ext_a, "NOEXISTE9").status_code == 404

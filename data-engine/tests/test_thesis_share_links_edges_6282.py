"""Edge tests for #6282 (tests only): tenant state, thesis status, last_used interval,
two-tenant isolation/revocation and public route mounting."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.core.rate_limit import enforce_public_ip_rate_limit
from app.models import (
    Company,
    FundamentalModelVersion,
    Tenant,
    ThesisShareLink,
    ThesisVersion,
)
from app.models.entities import Base
from app.services import thesis_share_service as service


@pytest.fixture
def explicit_scope_only():
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


@pytest.fixture
def world(explicit_scope_only):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        t1, t2 = Tenant(external_id="t1", name="t1"), Tenant(external_id="t2", name="t2")
        setup.add_all([t1, t2])
        company = Company(
            ticker="EDG", name="Edge Co", exchange="NASDAQ", currency="USD", sector="Tech",
            industry="Software", company_type="stock", valuation_model="dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        setup.add(company)
        setup.commit()
        ids = (t1.id, t2.id, company.id)
    sessions = []

    def session_for(tenant_id: int) -> Session:
        s = Session(engine)
        s.info["tenant_id"] = tenant_id
        sessions.append(s)
        return s

    yield session_for, ids, engine
    for s in sessions:
        s.close()
    engine.dispose()


def _published(db: Session, tenant_id: int, company_id: int, *, version: int = 1) -> ThesisVersion:
    db.add(FundamentalModelVersion(
        tenant_id=tenant_id, company_id=company_id, version=version, engine_version="t",
        algorithm_version="t", framework_key="dcf", horizon_years=5, status="ready",
        publishable=True, input_fingerprint="a" * 64, forecast_fingerprint="b" * 64,
        market_snapshot_fingerprint="c" * 64, valuation_snapshot_fingerprint="d" * 64,
        scenario_probabilities={}, model_snapshot={},
    ))
    thesis = ThesisVersion(
        company_id=company_id, version=version, status="published",
        thesis_markdown="# Tesis", executive_summary="r", rating="buy", current_price=100,
        expected_value=150, margin_of_safety=0.3, hypothesis="h", catalysts=[],
        invalidation_criteria=[],
    )
    db.add(thesis)
    db.commit()
    db.refresh(thesis)
    return thesis


def _shared(world):
    session_for, (t1, _t2, company_id), engine = world
    db = session_for(t1)
    thesis = _published(db, t1, company_id)
    token, link = service.create_link(db, thesis)
    return db, thesis, token, link


# ---------------------------------------------------------------- tenant / status


def test_active_tenant_serves(world):
    db, _t, token, _l = _shared(world)
    assert service.public_payload(db, token) is not None


@pytest.mark.parametrize("status", ["suspended", "disabled", "deleted", ""])
def test_non_active_tenant_stops_serving(world, status):
    db, _t, token, _l = _shared(world)
    tenant = db.get(Tenant, db.info["tenant_id"])
    tenant.status = status
    db.commit()
    assert service.public_payload(db, token) is None


def test_link_pointing_to_a_missing_tenant_is_not_served(world):
    db, _t, token, link = _shared(world)
    db.execute(
        ThesisShareLink.__table__.update()
        .where(ThesisShareLink.id == link.id)
        .values(tenant_id=9999)
    )
    db.commit()
    assert service.public_payload(db, token) is None


@pytest.mark.parametrize("status", ["draft", "final", "archived", "superseded"])
def test_non_published_version_is_not_served(world, status):
    db, thesis, token, _l = _shared(world)
    thesis.status = status
    db.commit()
    assert service.public_payload(db, token) is None


def test_deleted_thesis_is_not_served(world):
    db, thesis, token, _l = _shared(world)
    db.delete(thesis)
    db.commit()
    assert service.public_payload(db, token) is None


def test_revoked_link_is_not_served_even_if_everything_else_is_fine(world):
    db, _t, token, link = _shared(world)
    link.revoked_at = datetime.now(UTC)
    db.commit()
    assert service.public_payload(db, token) is None


# ---------------------------------------------------------------- last_used interval


def _last_used(db: Session, link: ThesisShareLink):
    db.expire_all()
    value = db.get(ThesisShareLink, link.id).last_used_at
    return None if value is None else (value.replace(tzinfo=UTC) if value.tzinfo is None else value)


def test_first_use_writes_last_used(world):
    db, _t, token, link = _shared(world)
    before = datetime.now(UTC)
    assert service.public_payload(db, token) is not None
    stamped = _last_used(db, link)
    assert stamped is not None and stamped >= before - timedelta(seconds=1)


def test_last_used_is_not_rewritten_within_the_hour(world):
    db, _t, token, link = _shared(world)
    recent = datetime.now(UTC) - timedelta(minutes=59)
    link.last_used_at = recent
    db.commit()
    assert service.public_payload(db, token) is not None
    assert abs(_last_used(db, link) - recent) < timedelta(seconds=1)


def test_last_used_is_rewritten_after_the_hour(world):
    db, _t, token, link = _shared(world)
    old = datetime.now(UTC) - timedelta(minutes=61)
    link.last_used_at = old
    db.commit()
    assert service.public_payload(db, token) is not None
    stamped = _last_used(db, link)
    assert stamped - old > timedelta(minutes=60)
    assert datetime.now(UTC) - stamped < timedelta(minutes=1)


def test_last_used_interval_is_one_hour():
    assert timedelta(hours=1) == service.LAST_USED_WRITE_INTERVAL


# ---------------------------------------------------------------- two tenants


def test_new_link_of_one_tenant_does_not_revoke_the_other_tenants_link(world):
    session_for, (t1, t2, company_id), _engine = world
    db1, db2 = session_for(t1), session_for(t2)
    thesis1 = _published(db1, t1, company_id)
    thesis2 = _published(db2, t2, company_id, version=2)
    token1, _ = service.create_link(db1, thesis1)
    token2, _ = service.create_link(db2, thesis2)

    assert service.public_payload(db1, token1) is not None
    assert service.public_payload(db2, token2) is not None
    rows = db1.scalars(
        select(ThesisShareLink).execution_options(include_all_tenants=True)
    ).all()
    assert len(rows) == 2 and all(row.revoked_at is None for row in rows)


def test_revoke_for_company_only_revokes_own_tenant(world):
    session_for, (t1, t2, company_id), _engine = world
    db1, db2 = session_for(t1), session_for(t2)
    token1, _ = service.create_link(db1, _published(db1, t1, company_id))
    token2, _ = service.create_link(db2, _published(db2, t2, company_id, version=2))

    assert service.revoke_for_company(db2, company_id) == 1
    assert service.public_payload(db1, token1) is not None
    assert service.public_payload(db2, token2) is None
    assert service.revoke_for_company(db2, company_id) == 0


def test_active_for_company_and_link_state_are_scoped_to_the_tenant(world):
    session_for, (t1, t2, company_id), _engine = world
    db1, db2 = session_for(t1), session_for(t2)
    _token, link1 = service.create_link(db1, _published(db1, t1, company_id))

    assert [r.id for r in service.active_for_company(db1, company_id)] == [link1.id]
    assert service.active_for_company(db2, company_id) == []
    assert service.link_state(db2, company_id) == {
        "active": False, "created_at": None, "last_used_at": None,
    }
    state = service.link_state(db1, company_id)
    assert state["active"] is True and state["created_at"] is not None


def test_only_published_theses_can_be_shared(world):
    session_for, (t1, _t2, company_id), _engine = world
    db = session_for(t1)
    thesis = _published(db, t1, company_id)
    thesis.status = "final"
    db.commit()
    with pytest.raises(ValueError):
        service.create_link(db, thesis)
    assert db.scalars(select(ThesisShareLink)).all() == []


def test_links_are_scoped_to_their_company_inside_one_tenant(world):
    session_for, (t1, _t2, company_id), engine = world
    db = session_for(t1)
    with Session(engine) as setup:
        other = Company(
            ticker="OTH", name="Other Co", exchange="NASDAQ", currency="USD", sector="Tech",
            industry="Software", company_type="stock", valuation_model="dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        setup.add(other)
        setup.commit()
        other_id = other.id
    token_a, link_a = service.create_link(db, _published(db, t1, company_id))
    token_b, link_b = service.create_link(db, _published(db, t1, other_id, version=2))

    # Crear el enlace de B no revoca el de A, y ver/revocar B no toca A.
    assert service.public_payload(db, token_a) is not None
    assert [r.id for r in service.active_for_company(db, other_id)] == [link_b.id]
    assert service.revoke_for_company(db, other_id) == 1
    assert service.public_payload(db, token_a) is not None
    assert service.public_payload(db, token_b) is None


def test_public_payload_exposes_only_the_whitelisted_keys(world):
    db, _t, token, _l = _shared(world)
    payload = service.public_payload(db, token)
    assert set(payload) == {
        "company", "version", "published_at", "rating", "current_price", "bear_value",
        "base_value", "bull_value", "expected_value", "margin_of_safety", "executive_summary",
        "hypothesis", "catalysts", "invalidation_criteria", "thesis_markdown",
        "data_confidence_score", "source_coverage_score",
    }
    assert set(payload["company"]) == {"name", "ticker", "currency"}


# ---------------------------------------------------------------- route mounting


@pytest.fixture
def api(monkeypatch):
    from fastapi.testclient import TestClient

    import app.core.database as database
    from main import app

    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    monkeypatch.setattr(database, "SessionLocal", lambda: Session(engine))
    yield app, TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(enforce_public_ip_rate_limit, None)
    engine.dispose()


async def _tripped():
    raise HTTPException(status_code=429, detail="rate")


async def _allowed():
    return None


def test_public_share_route_needs_no_signature(api):
    app, client = api
    app.dependency_overrides[enforce_public_ip_rate_limit] = _allowed
    assert client.get("/api/thesis/share/gts_unknown").status_code != 401


def test_public_share_route_is_behind_the_ip_rate_limit(api):
    app, client = api
    app.dependency_overrides[enforce_public_ip_rate_limit] = _tripped
    assert client.get("/api/thesis/share/gts_unknown").status_code == 429


def test_private_thesis_routes_do_not_carry_the_public_limiter(api):
    app, client = api
    app.dependency_overrides[enforce_public_ip_rate_limit] = _tripped
    assert client.get("/api/thesis/EDG/pdf").status_code != 429

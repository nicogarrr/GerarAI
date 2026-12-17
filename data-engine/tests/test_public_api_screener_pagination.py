"""Saved screen matches remain reachable beyond page one."""
from contextlib import contextmanager
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core import rate_limit
from app.core.database import Base
from app.models.api_key import ApiKey
from app.models.entities import AuditLog, Company, SavedScreen, SavedScreenMatch, Tenant
from app.services import public_api as service


def test_saved_screen_matches_continue_without_changing_total_or_scope(monkeypatch):
    import main
    from app.api.routes import public_api as routes

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[m.__table__ for m in (Company, SavedScreen, SavedScreenMatch, Tenant, ApiKey, AuditLog)])
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id="owner", name="Owner"), Tenant(id=2, external_id="other", name="Other")])
        db.add_all([SavedScreen(id=1, tenant_id=1, name="My screen"), SavedScreen(id=2, tenant_id=2, name="Other")])
        stamp = datetime(2026, 1, 1, tzinfo=UTC)
        for i in reversed(range(105)):
            db.add(Company(id=i+1, ticker=f"COMP{i:03}", name=f"Company {i}", exchange="BME", currency="EUR",
                               company_type="operating", valuation_model="dcf"))
            db.add(SavedScreenMatch(tenant_id=1 if i != 104 else 2, saved_screen_id=1 if i != 104 else 2,
                                    company_id=i+1, active=i != 103, first_matched_at=stamp, last_matched_at=stamp))
        db.commit()
        _, key = service.create_key(db, tenant_id=1, user_id="owner", name="screen", scopes=["screener:read"])

    @contextmanager
    def session_local():
        with Session(engine) as session:
            yield session

    async def record(_bucket, **_kwargs):
        return 1, 10, False

    monkeypatch.setattr(routes, "SessionLocal", session_local)
    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    c = TestClient(main.app, headers={"X-API-Key": key})
    path = "/api/v1/screener/screens/1/matches"
    first = c.get(path).json()["data"]
    assert (first["total"], first["returned"]) == (103, 100)
    assert (first["has_more"], first["next_offset"]) == (True, 100)
    tail = c.get(path, params={"offset": first["next_offset"]}).json()["data"]
    assert (tail["total"], tail["returned"], tail["has_more"], tail["next_offset"]) == (103, 3, False, None)
    assert [x["ticker"] for p in (first, tail) for x in p["matches"]] == [f"COMP{i:03}" for i in range(103)]
    assert c.get(path, params={"offset": 102, "limit": 1}).json()["data"]["matches"][0]["ticker"] == "COMP102"
    empty = c.get(path, params={"offset": 103}).json()["data"]
    assert (empty["total"], empty["returned"], empty["next_offset"]) == (103, 0, None)
    assert c.get(path, params={"offset": -1}).status_code == 422
    assert c.get("/api/v1/screener/screens/2/matches").status_code == 404
    op = c.get("/api/v1/openapi.json?format=raw").json()["paths"]["/api/v1/screener/screens/{screen_id}/matches"]["get"]
    assert next(p for p in op["parameters"] if p["name"] == "offset")["schema"] == {
        "type": "integer", "minimum": 0, "default": 0,
    }
    engine.dispose()

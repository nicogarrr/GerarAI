"""The v1 watchlist never hides the existence of another page."""
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core import rate_limit
from app.core.database import Base
from app.models.api_key import ApiKey
from app.models.entities import AuditLog, Tenant, WatchItem
from app.services import public_api as service


@pytest.fixture
def watchlist_client(monkeypatch):
    import main
    from app.api.routes import public_api as routes

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[Tenant.__table__, ApiKey.__table__, AuditLog.__table__, WatchItem.__table__])
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id="fixture-1", name="First"),
                    Tenant(id=2, external_id="fixture-2", name="Second")])
        db.commit()
        _, key = service.create_key(db, tenant_id=1, user_id="fixture", name="fixture", scopes=["watchlist:read"])
        _, wrong_scope = service.create_key(db, tenant_id=1, user_id="fixture", name="fixture-2", scopes=["research:read"])
        db.add_all(WatchItem(tenant_id=1, symbol=f"SYM{i:03}") for i in reversed(range(502)))
        db.add(WatchItem(tenant_id=2, symbol="OTHER"))
        db.commit()

    @contextmanager
    def session_local():
        with Session(engine) as session:
            yield session

    async def record(_bucket, **_kwargs):
        return 1, 12, False

    watchlist_queries = []

    def observe(_conn, _cursor, statement, _params, _context, _many):
        if "FROM watch_items" in statement:
            watchlist_queries.append(statement)

    event.listen(engine, "before_cursor_execute", observe)
    monkeypatch.setattr(routes, "SessionLocal", session_local)
    monkeypatch.setattr(rate_limit, "record_public_api_hit", record)
    yield TestClient(main.app), key, wrong_scope, watchlist_queries
    engine.dispose()


def test_default_and_followup_expose_no_silent_truncation(watchlist_client):
    client, key, _, queries = watchlist_client
    headers = {"Authorization": f"Bearer {key}"}
    first = client.get("/api/v1/watchlist", headers=headers)
    assert first.status_code == 200
    assert first.json()["meta"]["request_id"] == first.headers["x-request-id"]
    data = first.json()["data"]
    assert [item["symbol"] for item in data["items"]] == [f"SYM{i:03}" for i in range(500)]
    assert data["total"] == 500  # Historical meaning: rows returned.
    assert (data["limit"], data["offset"], data["has_more"], data["next_offset"]) == (500, 0, True, 500)
    last = client.get(f"/api/v1/watchlist?offset={data['next_offset']}", headers=headers).json()["data"]
    assert [item["symbol"] for item in last["items"]] == ["SYM500", "SYM501"]
    assert (last["total"], last["has_more"], last["next_offset"]) == (2, False, None)
    symbols = [item["symbol"] for page in (data, last) for item in page["items"]]
    assert symbols == [f"SYM{i:03}" for i in range(502)]
    assert len(queries) == 2 and all("count(" not in query.lower() for query in queries)
    assert all("ORDER BY watch_items.symbol, watch_items.id" in query for query in queries)


def test_small_page_and_empty_offset_preserve_scope(watchlist_client):
    client, key, wrong_scope, queries = watchlist_client
    headers = {"X-API-Key": key}
    path = "/api/v1/watchlist?limit=1&offset=500"
    assert client.get(path).status_code == 401
    forbidden = client.get(path, headers={"X-API-Key": wrong_scope})
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden_scope"
    page = client.get(path, headers=headers).json()["data"]
    assert [item["symbol"] for item in page["items"]] == ["SYM500"]
    assert (page["total"], page["has_more"], page["next_offset"]) == (1, True, 501)
    empty = client.get("/api/v1/watchlist?offset=502", headers=headers).json()["data"]
    assert (empty["items"], empty["total"], empty["has_more"], empty["next_offset"]) == ([], 0, False, None)
    huge = client.get(f"/api/v1/watchlist?offset={2**63}", headers=headers).json()["data"]
    assert (huge["items"], huge["has_more"], huge["next_offset"]) == ([], False, None)
    assert len(queries) == 2  # One per reachable page, none for unauthorized or oversized offsets.
    assert client.get("/api/v1/watchlist?limit=501", headers=headers).status_code == 422
    assert client.get("/api/v1/watchlist?offset=-1", headers=headers).status_code == 422


def test_watchlist_openapi_advertises_bounds_without_changing_scope():
    operation = service.openapi_document()["paths"]["/api/v1/watchlist"]["get"]
    assert operation["x-required-scope"] == "watchlist:read"
    params = {parameter["name"]: parameter["schema"] for parameter in operation["parameters"]}
    assert params == {
        "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 500},
        "offset": {"type": "integer", "minimum": 0, "default": 0},
    }

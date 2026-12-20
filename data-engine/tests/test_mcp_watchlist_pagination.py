"""Pagination of the registered, account-scoped read-only watchlist tool."""
import pytest
from sqlalchemy import event

from app.models import WatchItem
from tests.test_mcp_readonly import TOKEN, _user_key, call, client
from tests.test_outbound_alerts import db  # noqa: F401


@pytest.fixture
def watchlist_rows(db):
    db.add_all(WatchItem(tenant_id=1, symbol=f"SYM{i:03}") for i in reversed(range(202)))
    db.commit()
    db.info.pop("tenant_id", None)
    db.add(WatchItem(tenant_id=99, symbol="OTHER"))
    db.commit()
    db.info["tenant_id"] = 1
    statements = []

    def observe(_conn, _cursor, statement, _params, _context, _many):
        if "FROM watch_items" in statement:
            statements.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", observe)
    yield statements
    event.remove(engine, "before_cursor_execute", observe)


def _watchlist(conn, token, arguments=None):
    return call(
        conn, "tools/call", {"name": "consultar_watchlist", "arguments": arguments or {}},
        token=token,
    ).json()


def test_watchlist_mcp_lists_full_stable_pages_without_an_extra_count(db, monkeypatch, watchlist_rows):
    conn = client(db, monkeypatch)
    token = _user_key(db, ["watchlist:read"])
    reg = next(t for t in call(conn, "tools/list", token=token).json()["result"]["tools"] if t["name"] == "consultar_watchlist")
    assert reg["inputSchema"]["properties"]["limit"]["maximum"] == 200
    assert reg["inputSchema"]["properties"]["offset"]["minimum"] == 0
    first = _watchlist(conn, token)["result"]["structuredContent"]
    assert (first["count"], first["has_more"], first["next_offset"]) == (200, True, 200)
    last = _watchlist(conn, token, {"offset": first["next_offset"]})["result"]["structuredContent"]
    assert (last["count"], last["has_more"], last["next_offset"]) == (2, False, None)
    symbols = [item["ticker"] for page in (first, last) for item in page["watchlist"]]
    assert symbols == [f"SYM{i:03}" for i in range(202)]
    assert len(watchlist_rows) == 2 and all("count(" not in query.lower() for query in watchlist_rows)
    assert all("ORDER BY watch_items.symbol, watch_items.id" in query for query in watchlist_rows)


def test_watchlist_mcp_pagination_keeps_account_gate_and_validation(db, monkeypatch, watchlist_rows):
    conn = client(db, monkeypatch)
    research_token = _user_key(db, ["research:read"])
    for restricted_token in (TOKEN, research_token):
        assert _watchlist(conn, restricted_token, {"offset": 200})["error"]["code"] == -32602
    token = _user_key(db, ["watchlist:read"])
    for args in ({"limit": 201}, {"limit": True}, {"limit": 0}, {"offset": -1}, {"offset": True}, {"tenant_id": 99}):
        assert _watchlist(conn, token, args)["error"]["code"] == -32602
    one = _watchlist(conn, token, {"limit": 1, "offset": 200})["result"]["structuredContent"]
    assert [r["ticker"] for r in one["watchlist"]] == ["SYM200"]
    assert (one["count"], one["has_more"], one["next_offset"]) == (1, True, 201)
    for offset in (202, 2**63):
        none = _watchlist(conn, token, {"offset": offset})["result"]["structuredContent"]
        assert (none["watchlist"], none["count"], none["has_more"], none["next_offset"]) == ([], 0, False, None)
    assert len(watchlist_rows) == 2

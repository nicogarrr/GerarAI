"""The public OpenAPI response type describes the actual HTTP JSON envelope."""
from tests.test_public_api_watchlist_pagination import watchlist_client  # noqa: F401


def test_watchlist_declares_an_importable_success_response(watchlist_client):
    client, key, _, _ = watchlist_client
    doc = client.get("/api/v1/openapi.json?format=raw").json()
    op = doc["paths"]["/api/v1/watchlist"]["get"]
    schema = op["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema == {"$ref": "#/components/schemas/PublicWatchlistResponse"}
    declared = doc["components"]["schemas"]
    assert op["x-required-scope"] == "watchlist:read"
    assert "Error" in declared
    data = declared["PublicWatchlistPage"]
    assert data["properties"]["items"]["items"]["$ref"] == "#/components/schemas/PublicWatchlistItem"
    assert data["properties"]["next_offset"]["anyOf"][-1] == {"type": "null"}
    assert {"items", "total", "offset", "has_more", "next_offset"} <= set(data["required"])

    from app.schemas.public_v1 import PublicWatchlistResponse

    headers = {"Authorization": f"Bearer {key}"}
    first = client.get("/api/v1/watchlist?limit=1", headers=headers)
    assert first.status_code == 200
    first_data = PublicWatchlistResponse.model_validate(first.json(), strict=True)
    assert first_data.data.next_offset == 1 and first_data.data.has_more
    assert first_data.data.items[0].company is None
    assert first_data.meta.request_id == first.headers["x-request-id"]
    empty = client.get("/api/v1/watchlist?offset=502", headers=headers)
    assert empty.status_code == 200
    empty_data = PublicWatchlistResponse.model_validate(empty.json(), strict=True)
    assert empty_data.data.items == [] and empty_data.data.next_offset is None

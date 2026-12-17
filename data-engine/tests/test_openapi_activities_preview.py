"""The portable import preview describes both existing request forms."""

import json
from pathlib import Path


SPEC_PATH = Path(__file__).resolve().parents[1] / "openapi.json"
PREVIEW = "/api/portfolio/activities/import/preview"


def test_import_preview_declares_optional_document_wrapper():
    paths = json.loads(SPEC_PATH.read_text(encoding="utf-8"))["paths"]
    assert set(paths[PREVIEW]) == {"post"}
    body = paths[PREVIEW]["post"]["requestBody"]
    assert body["required"] is True
    schema = body["content"]["application/json"]["schema"]
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is True
    assert "document" not in schema.get("required", [])
    document = schema["properties"]["document"]
    assert document["type"] == "object"
    assert document["additionalProperties"] is True
    assert "/api/settings/api-keys" not in paths
    assert "/api/settings/api-keys/{key_id}" not in paths

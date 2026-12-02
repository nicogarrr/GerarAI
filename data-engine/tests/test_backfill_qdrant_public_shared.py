"""scripts/backfill_qdrant_public_shared.py: main() cablea Qdrant con timeout=120."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import qdrant_client

from app.core.config import get_settings
from app.core.database import init_db

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backfill_qdrant_public_shared.py"


def test_main_crea_qdrant_client_con_timeout_120(monkeypatch, capsys):
    captured: dict = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(qdrant_client, "QdrantClient", FakeClient)
    init_db()
    spec = importlib.util.spec_from_file_location("backfill_qdrant_public_shared_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main([]) == 0
    assert captured["timeout"] == 120
    assert captured["url"] == get_settings().qdrant_url
    out = json.loads(capsys.readouterr().out)
    assert out["applied"] is False

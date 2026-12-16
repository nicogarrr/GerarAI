"""GET de disponibilidad con proveedores reales y lectura de cuota simulada."""

from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy.orm import Session

from app.api.routes import settings as routes
from app.core.config import Settings
from app.llm import base
from app.llm.free_only import free_only_tenant_scope
from app.services import llm_availability

PLATFORM = "test-platform-key"
OTHER = "test-independent-thesis-key"
RESET = "2999-12-20T10:00:00Z"
MODEL = "deepseek-v4.1-flash"
FREE = "deepseek-v4.1-flash-free"


def _probe(monkeypatch, feature, **overrides):
    cfg = Settings(
        **{
            "_env_file": None,
            "app_env": "test",
            "llm_provider": "opencode-go",
            "llm_enabled": True,
            "llm_free_only": False,
            "chat_go_subscription_enabled": True,
            "opencode_go_api_key": PLATFORM,
            "opencode_go_model": MODEL,
            "opencode_go_fallback_model": "",
            "opencode_free_chat_fallback_enabled": False,
            "gemini_chat_fallback_enabled": False,
            "thesis_go_model": MODEL,
            "thesis_go_enabled": False,
            **overrides,
        }
    )
    queries = []
    monkeypatch.setattr(routes, "get_settings", lambda: cfg)
    monkeypatch.setattr(llm_availability, "get_settings", lambda: cfg)
    monkeypatch.setattr(routes, "current_tenant_llm_config", lambda: None)
    monkeypatch.setattr(
        routes, "fetch_cached_go_weekly_resets_at", lambda url, key, **kwargs: queries.append(key) or RESET
    )
    with free_only_tenant_scope(8):
        result = routes.get_llm_availability(feature, cast(Session, SimpleNamespace(info={"tenant_id": 8})))
    assert PLATFORM not in str(result) and OTHER not in str(result)
    return result, queries


def test_independent_thesis_ignores_platform_exhaustion(monkeypatch):
    result, queries = _probe(monkeypatch, "thesis", thesis_go_enabled=True, thesis_go_api_key=OTHER)
    assert result["state"] == "unverified" and result["can_start"]
    assert result["resets_at"] is None and not queries


def test_shared_thesis_still_honors_the_same_exhausted_account(monkeypatch):
    result, queries = _probe(monkeypatch, "thesis", thesis_go_enabled=True, thesis_go_api_key=PLATFORM)
    assert result["state"] == "paused" and not result["can_start"]
    assert result["resets_at"] == RESET and queries == [PLATFORM]


@pytest.mark.parametrize("feature", ["chat", "analysis", "thesis", "debate"])
def test_free_only_does_not_inherit_the_subscription_reset(monkeypatch, feature):
    result, queries = _probe(monkeypatch, feature, llm_free_only=True)
    assert result["provider"] == "opencode-free" and result["can_start"]
    assert result["state"] == "unverified" and result["resets_at"] is None
    assert not queries


def test_go_adapter_fallback_is_paused_only_for_the_exhausted_key(monkeypatch):
    result, queries = _probe(monkeypatch, "chat", opencode_go_fallback_model=FREE)
    assert result["state"] == "paused" and queries == [PLATFORM]
    for provider in ("opencode-go", "opencode-go-subscription"):
        assert (provider, FREE, base.bearer_fingerprint(PLATFORM)) in base._free_quota_breaker
        assert (provider, FREE, base.bearer_fingerprint(OTHER)) not in base._free_quota_breaker
        assert (provider, FREE) not in base._interactive_quota_breaker
    assert ("opencode-free", FREE, base.bearer_fingerprint(PLATFORM)) not in base._free_quota_breaker


def test_local_thesis_hold_keeps_its_own_deadline(monkeypatch):
    import time

    key = base.credential_breaker_key("opencode-go", MODEL, base.bearer_fingerprint(OTHER))
    monkeypatch.setitem(base._payment_required_breaker, key, time.monotonic() + 300)
    result, queries = _probe(monkeypatch, "thesis", thesis_go_enabled=True, thesis_go_api_key=OTHER)
    assert result["state"] == "paused" and result["reason"] == "payment"
    assert 0 < result["retry_after_seconds"] <= 300
    assert result["resets_at"] is None and not queries


def test_free_only_exempt_account_still_observes_its_go_quota(monkeypatch):
    result, queries = _probe(monkeypatch, "analysis", llm_free_only=True, llm_free_only_exempt_tenant_ids="8")
    assert result["state"] == "paused" and not result["can_start"]
    assert result["resets_at"] == RESET and queries == [PLATFORM]

"""A24 datos: declaracion de ambito de cartera tras flag apagado."""

from types import SimpleNamespace

import app.services.portfolio_scope as scope_mod


def _settings(enabled):
    return SimpleNamespace(portfolio_scope_declaration_enabled=enabled)


def test_scope_none_when_flag_off(monkeypatch):
    monkeypatch.setattr(
        "app.core.config.get_settings", lambda: _settings(False)
    )
    assert scope_mod.scope_declaration(positions="all_tenant", cash="account_included") is None


def test_scope_declares_producer_scope_when_flag_on(monkeypatch):
    monkeypatch.setattr(
        "app.core.config.get_settings", lambda: _settings(True)
    )
    declared = scope_mod.scope_declaration(
        positions="default_portfolio", cash="excluded", portfolio_id=7
    )
    assert declared == {
        "positions": "default_portfolio",
        "cash": "excluded",
        "portfolio_id": 7,
        "canonical_scope_decided": False,
    }

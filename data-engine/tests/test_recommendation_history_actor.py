"""Actor diario de validación histórica de recomendaciones (P0).

Mismo contrato que refresh_thesis_track_record: éxito cierra sesión y
devuelve actor/tenant_id, fallo del servicio hace rollback con payload
estructurado, fallo de sesión no revienta crudo y la coalescencia
(claim denegado) skippea sin trabajar.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import app.services.recommendation_history_service as history_service
from app.workers import dramatiq_app as worker
from app.workers import recommendation_history_actors as actors


@pytest.fixture()
def env(monkeypatch):
    e = SimpleNamespace(db=MagicMock(), handled=[], session_error=None)

    def session(tenant, user):
        if e.session_error:
            raise e.session_error
        return e.db

    def handle(actor, exc, **ctx):
        e.handled.append((actor, exc, ctx))
        return {"status": "error", "actor": actor, "error": {"type": type(exc).__name__}}

    monkeypatch.setattr(worker, "_redis_client", lambda: None)
    monkeypatch.setattr(actors, "_session", session)
    monkeypatch.setattr(actors, "_handle_actor_error", handle)
    return e


def test_actor_ok_cierra_sesion_y_devuelve_actor(env, monkeypatch):
    calls = []
    monkeypatch.setattr(
        history_service, "refresh_recommendation_history",
        lambda db: calls.append(db) or {"status": "ok"},
    )
    out = actors.refresh_recommendation_history.fn(tenant_id=7, user_id="u")
    assert out == {
        "status": "ok",
        "actor": "refresh_recommendation_history",
        "tenant_id": 7,
    }
    assert calls == [env.db]
    env.db.close.assert_called_once_with()


def test_actor_error_hace_rollback_y_handle_estructurado(env, monkeypatch):
    boom = RuntimeError("foto rota")

    def fail(db):
        raise boom

    monkeypatch.setattr(history_service, "refresh_recommendation_history", fail)
    out = actors.refresh_recommendation_history.fn(tenant_id=7, user_id="u")
    assert out["status"] == "error"
    assert env.handled[0][0] == "refresh_recommendation_history"
    assert env.handled[0][1] is boom
    env.db.rollback.assert_called_once_with()
    env.db.close.assert_called_once_with()


def test_actor_error_de_sesion_no_revienta_crudo(env, monkeypatch):
    env.session_error = ValueError("tenant inactivo")
    called = []
    monkeypatch.setattr(
        history_service, "refresh_recommendation_history",
        lambda db: called.append(db),
    )
    out = actors.refresh_recommendation_history.fn(tenant_id=7, user_id="u")
    assert out["status"] == "error"
    assert isinstance(env.handled[0][1], ValueError)
    assert called == []


def test_actor_coalesce_skippea_sin_trabajar(env, monkeypatch):
    class _DenyClaim:
        def delete(self, *a):
            pass

        def set(self, *a, **kw):
            return None

    monkeypatch.setattr(worker, "_redis_client", lambda: _DenyClaim())
    called = []
    monkeypatch.setattr(
        history_service, "refresh_recommendation_history",
        lambda db: called.append(db),
    )
    out = actors.refresh_recommendation_history.fn(tenant_id=7, user_id="u")
    assert out == {
        "status": "skipped",
        "actor": "refresh_recommendation_history",
        "reason": "fresh_or_running",
        "window_seconds": 20 * 3600,
    }
    assert called == []


def test_actor_registro_y_coalescencia_declarados():
    actor = actors.refresh_recommendation_history
    assert actor.actor_name == "refresh_recommendation_history"
    assert actor.options["max_retries"] == 1
    policy = worker._COALESCE_POLICIES["refresh_recommendation_history"]
    assert policy["window"] == 20 * 3600
    assert policy["key_parts"] == ("tenant_id",)

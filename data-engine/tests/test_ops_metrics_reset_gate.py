"""Global operations must fail closed before touching shared state."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.routes import cache, db_metrics


@pytest.mark.parametrize('allowed', [False, True])
def test_reset_stats_is_gated_before_mutation(monkeypatch, allowed):
    monkeypatch.setattr(cache, 'get_settings', lambda: SimpleNamespace(cache_global_invalidation_allowed=allowed))
    reset = Mock()
    monkeypatch.setattr(cache, 'reset_cache_stats', reset)
    if allowed:
        assert cache.reset_stats()['status'] == 'ok'
        reset.assert_called_once_with()
    else:
        with pytest.raises(HTTPException) as exc:
            cache.reset_stats()
        assert exc.value.status_code == 404
        reset.assert_not_called()


@pytest.mark.parametrize('allowed', [False, True])
def test_db_metrics_is_gated_before_collecting(monkeypatch, allowed):
    settings = SimpleNamespace(cache_global_invalidation_allowed=allowed, global_alert_owner_user_id='owner')
    monkeypatch.setattr(db_metrics, 'get_settings', lambda: settings)
    lookup = Mock(return_value=7)
    monkeypatch.setattr(db_metrics, 'owner_tenant_id', lookup)
    collect = AsyncMock(return_value={'metrics': 'ok'})
    monkeypatch.setattr(db_metrics, '_collect_metrics', collect)
    session = Session(info={'tenant_id': 7, 'user_id': 'owner'})
    monkeypatch.setattr(session, 'get_bind', lambda: None)
    if allowed:
        assert asyncio.run(db_metrics.db_metrics(session)) == {'metrics': 'ok'}
        lookup.assert_called_once()
        assert lookup.call_args.args[0] is not session
        assert lookup.call_args.args[1] is settings
        collect.assert_awaited_once_with(session)
    else:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(db_metrics.db_metrics(session))
        assert exc.value.status_code == 404
        lookup.assert_not_called()
        collect.assert_not_called()

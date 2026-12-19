"""Cold requests must not wait on background completion, even offline."""
from types import SimpleNamespace
from unittest.mock import Mock

from app.api.routes import screeners


def test_cold_offline_never_waits_for_background_result(monkeypatch):
    future = Mock()
    future.done.return_value = False
    def reject_wait(*args, **kwargs):
        raise AssertionError('request waited on background work')
    future.result.side_effect = reject_wait
    monkeypatch.setattr(screeners, 'get_settings', lambda: SimpleNamespace(
        finnhub_api_key='', screener_quote_vendor='offline', is_production=False))
    monkeypatch.setattr(screeners, '_schedule_real_refresh', lambda *a, **kw: future)
    monkeypatch.setattr(screeners, '_real_response_cache', {})
    monkeypatch.setattr(screeners, '_real_items_cache', {})
    result = screeners.real_time_screener(db=SimpleNamespace(info={'tenant_id': 987}))
    assert result['screener'] == [] and result['refreshing'] is True
    future.result.assert_not_called()


def test_cold_reread_does_not_adopt_another_vendors_bucket(monkeypatch):
    future = Mock()
    future.done.return_value = False
    monkeypatch.setattr(screeners, 'get_settings', lambda: SimpleNamespace(
        finnhub_api_key='configured', screener_quote_vendor='finnhub', is_production=False))
    monkeypatch.setattr(screeners, '_schedule_real_refresh', lambda *a, **kw: future)
    monkeypatch.setattr(screeners, '_real_response_cache', {})
    monkeypatch.setattr(screeners, '_real_items_cache', {987: {
        'items': [{'symbol': 'ASTS', 'price': 50, 'marketCap': 1000}],
        'vendor': 'yahoo', 'at_wall': 100.0,
    }})
    result = screeners.real_time_screener(db=SimpleNamespace(info={'tenant_id': 987}))
    assert result['screener'] == []
    assert result['refreshing'] is True
    future.result.assert_not_called()


def _quote():
    return {'price': 100.0, 'change': 1.0, 'changePercent': 1.0,
            'volume': 10.0, 'prevClose': 99.0, 'asOf': 1_700_000_000}


def _wire_refetch(monkeypatch, canonical_caps):
    events = []
    monkeypatch.setattr(screeners, 'get_settings', lambda: SimpleNamespace(
        finnhub_api_key='configured', screener_quote_vendor='finnhub',
        is_production=False))
    monkeypatch.setattr(screeners, '_load_universe_from_db', lambda: {})
    monkeypatch.setattr(screeners, '_load_screener_ratios', lambda **kw: {})
    monkeypatch.setattr(screeners, '_load_canonical_caps', lambda **kw: canonical_caps)
    monkeypatch.setattr(screeners, '_real_profile_cache', {})
    monkeypatch.setattr(screeners, '_safe_fetch_quote',
                        lambda client, symbol, vendor: _quote())

    def fetch_profile(client, symbol, vendor):
        events.append(('profile', symbol))
        return {'name': symbol, 'currency': 'USD', 'marketCap': 5e11,
                'sector': None, 'exchange': 'US'}

    monkeypatch.setattr(screeners, '_safe_fetch_profile', fetch_profile)
    return events


def _caps(symbols):
    return {s: {'value': 1e12, 'source': 'test', 'as_of': '2026-12-18',
                'currency': 'USD'} for s in symbols}


def test_refetch_profiles_only_without_canonical_cap_and_publishes_prices_first(monkeypatch):
    symbols = [s for s, _, _ in screeners._REAL_UNIVERSE]
    missing_cap = symbols[-1]
    events = _wire_refetch(monkeypatch, _caps(symbols[:-1]))
    published = []

    def publish(items):
        events.append(('publish', len(items)))
        published.append(items)

    items = screeners._refetch_real_items(vendor='finnhub', publish=publish)
    # Un solo perfil de red (el símbolo sin cap canónica), no 35.
    assert [e for e in events if e[0] == 'profile'] == [('profile', missing_cap)]
    # Los precios se publican antes de pedir ese perfil.
    assert events[0] == ('publish', len(symbols))
    early = {item['symbol']: item for item in published[0]}
    assert early[missing_cap]['marketCap'] is None
    assert early[symbols[0]]['marketCap'] == 1e12
    final = {item['symbol']: item for item in items}
    assert final[missing_cap]['marketCap'] == 5e11
    assert final[missing_cap]['marketCapSource'] == 'Finnhub (perfil)'


def test_refetch_no_profile_calls_when_canonical_caps_complete(monkeypatch):
    symbols = [s for s, _, _ in screeners._REAL_UNIVERSE]
    events = _wire_refetch(monkeypatch, _caps(symbols))
    published = []
    items = screeners._refetch_real_items(vendor='finnhub', publish=published.append)
    assert events == []
    assert published == []
    assert len(items) == len(symbols)
    assert all(item['marketCap'] == 1e12 for item in items)

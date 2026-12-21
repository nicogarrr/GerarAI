"""Synthetic statement -> reimport -> Portfolio, History, Plan and returns.

Run from data-engine: pytest -q tests/test_investor_flow_ibkr.py
"""
from __future__ import annotations

import socket
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.api.routes import portfolio as portfolio_routes
from app.core import auth, cache
from app.core.database import SessionLocal, init_db
from app.models import PortfolioDailySnapshot, Tenant, Transaction
from app.services import ibkr_import_service, investment_plan_service
from app.services.portfolio_fx_service import PortfolioFXService
from tests.auth_helpers import auth_settings, signed_request

FIXTURES = Path(__file__).parent / 'fixtures' / 'investor_flow'
D0, D1 = date(2026, 12, 17), date(2026, 12, 18)
ACCOUNT = 'U0000001'
TEST_AUTH = 'investor-flow-local-test-only-0001'


@pytest.fixture
def lab(monkeypatch, request):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return D1

    def offline(*_args, **_kwargs):
        pytest.fail('Synthetic investor flow must not open sockets')

    monkeypatch.setattr(socket.socket, 'connect', offline)
    monkeypatch.setattr(socket.socket, 'connect_ex', offline)
    monkeypatch.setattr(cache, '_redis_client', lambda: None)
    monkeypatch.setattr(auth, 'get_settings', lambda: auth_settings(strict=True, secret=TEST_AUTH))
    monkeypatch.setattr(ibkr_import_service, 'date', FrozenDate)
    monkeypatch.setattr(portfolio_routes, 'local_today', lambda: D1)
    monkeypatch.setattr(investment_plan_service, 'local_today', lambda: D1)
    monkeypatch.setattr('app.services.company_enrichment_service.CompanyEnrichmentService.enrich', lambda *_: False)
    monkeypatch.setattr('app.services.market_close_sync.enqueue_price_backfills', lambda *_, **__: 0)
    monkeypatch.setattr('app.services.dca_on_add.enqueue_dca_on_add', lambda *_, **__: 0)
    init_db()
    identity = f'investor-flow-{request.node.originalname}-{request.param}'
    with SessionLocal() as db:
        tenant = Tenant(external_id=identity, name='Synthetic investor flow')
        db.add(tenant)
        db.flush()
        tenant_id = tenant.id
        db.info['tenant_id'] = tenant_id
        if request.param != 'missing-fx':
            fx = PortfolioFXService()
            dates = (D0, D1) if request.param == 'usable-fx' else (D0 - timedelta(days=40),)
            for day in dates:
                fx.upsert_rate(db, base_currency='EUR', quote_currency='USD', rate=Decimal('0.80'),
                               rate_date=day, source='synthetic-investor-flow')
        db.commit()
    monkeypatch.setattr(portfolio_routes, 'get_settings', lambda: SimpleNamespace(
        ibkr_flex_tenant_id=tenant_id, ibkr_flex_account_id=ACCOUNT,
    ))
    with TestClient(main.app) as client:
        def api(method, path, json=None):
            res = signed_request(client, TEST_AUTH, identity, 'synthetic-investor', method, path, json_body=json)
            assert res.status_code < 300, (path, res.status_code, res.text)
            return res.json()

        yield api, tenant_id, request.param


def _import(api, day):
    path = FIXTURES / f'ibkr-{day:%Y%m%d}.xml'
    result = api('POST', '/api/portfolio/import/ibkr/xml', {'xml': path.read_text()})
    assert result['status'] == 'imported'
    assert result['row_errors'] == []
    return result


@pytest.mark.parametrize('lab', ['usable-fx', 'missing-fx', 'stale-fx'], indirect=True)
def test_investor_flow(lab):
    api, tenant_id, fx_case = lab
    has_fx = fx_case == 'usable-fx'
    api('PUT', '/api/plan', {'monthly_contribution': 250, 'start_date': D0.isoformat()})
    for day in (D0, D1):
        first = _import(api, day)
        again = _import(api, day)
        assert (first['trades_imported'], first['cash_transactions_imported']) == (2 if day == D0 else 0, 2)
        assert (again['trades_imported'], again['cash_transactions_imported']) == (0, 0)
        assert first['portfolio_snapshot_id'] == again['portfolio_snapshot_id']
        cut = api('GET', '/api/portfolio/summary')
        expected_nav = {D0: 3958.2, D1: 4123.2} if has_fx else {D0: 2999, D1: 3124}
        assert cut['total_value'] == pytest.approx(expected_nav[day])
        assert cut['data_as_of'] == cut['cash_as_of'] == day.isoformat()
    positions = {row['ticker']: row for row in api('GET', '/api/portfolio/positions')['items']}
    assert set(positions) == {'TSTUS', 'TSTEU'}
    assert {row['quantity'] for row in positions.values()} == {50}
    assert {row['cost_reconciliation']['status'] for row in positions.values()} == {'ok'}
    assert positions['TSTUS']['market_value_native'] == 550
    assert positions['TSTUS']['market_value_base'] == (440 if has_fx else None)
    assert positions['TSTUS']['cost_basis_native'] == 501
    assert positions['TSTEU']['market_value_base'] == 1050
    assert positions['TSTEU']['cost_basis_native'] == 1001
    # Los XML omiten fifoPnlUnrealized. No equivale a una ganancia cero.
    assert positions['TSTUS']['unrealized_pnl_native'] == 49
    assert positions['TSTEU']['unrealized_pnl_native'] == 49
    assert positions['TSTEU']['pnl_price_effect_base'] == 49
    assert positions['TSTEU']['pnl_fx_effect_base'] == 0
    assert positions['TSTUS']['pnl_price_effect_base'] is None
    assert positions['TSTUS']['pnl_fx_effect_base'] is None
    cash = api('GET', '/api/portfolio/cash')
    assert {row['currency']: row['balance'] for row in cash} == {'EUR': 2074, 'USD': 699}
    history = api('GET', '/api/portfolio/history')
    assert history['total'] == len(history['items']) == 6
    assert {
        (row['kind'], row['symbol'], row['date'], row['currency'], row['amount'], row['fees'], row['fx_rate'])
        for row in history['items']
    } == {
        ('buy', 'TSTUS', str(D0), 'USD', -501, 1, 0.8 if has_fx else None),
        ('buy', 'TSTEU', str(D0), 'EUR', -1001, 1, 1),
        ('contribution', None, str(D0), 'EUR', 3000, 0, 1),
        ('contribution', None, str(D0), 'USD', 1200, 0, 0.8 if has_fx else None),
        ('contribution', None, str(D1), 'EUR', 100, 0, 1),
        ('withdrawal', None, str(D1), 'EUR', -25, 0, 1),
    }
    summary = api('GET', '/api/portfolio/summary')
    drift = api('GET', '/api/plan/drift')
    plan = api('GET', '/api/plan')
    perf = api('GET', '/api/portfolio/tearsheet')['performance']
    assert summary['base_currency'] == drift['base_currency'] == plan['base_currency'] == 'EUR'
    assert drift['portfolio_value_base'] == summary['total_value']
    assert drift['cash_base'] == summary['cash_assets_base']
    if has_fx:
        assert summary['status'] == drift['status'] == 'ok'
        assert any(alert['ticker'] == 'TSTEU' for alert in summary['alerts'])
        assert summary['cash_assets_base'] == pytest.approx(2633.2)
        assert summary['equity_value'] == pytest.approx(1490)
        assert {(r['scope'], r['currency'], r['rate'], r['as_of']) for r in summary['fx_rates']} == {
            ('cash', 'USD', .8, str(D1)), ('positions', 'USD', .8, str(D1)),
        }
        assert plan['contributions_complete'] is True
        assert plan['actual_contributions_base'] == 4035
        assert drift['current_weights']['ticker:TSTUS'] == pytest.approx(10.67)
        move = summary['daily_change']
        assert move['amount_base'] == pytest.approx(90)
        assert move['net_external_flow_base'] == perf['net_external_flow_base'] == 75
        assert move['coverage_status'] == 'complete'
        assert move['daily_return'] == pytest.approx(90 / 3958.2)
        assert perf['twrr_cumulative'] == pytest.approx(90 / 3958.2)
        assert perf['twrr_annualized'] is None and perf['mwrr_xirr'] is None
    else:
        assert summary['status'] == drift['status'] == 'incomplete_fx'
        assert all(alert['ticker'] is None for alert in summary['alerts'])
        for response in (summary, drift):
            assert {(x['kind'], x['quote_currency']) for x in response['missing_fx']} == {('cash', 'USD'), ('position', 'USD')}
        assert summary['provenance']['coverage'] == 'partial'
        assert summary['daily_change'] is None
        assert drift['suggestions_blocked'] and not drift['suggestions']
        assert plan['actual_contributions_base'] is None
        assert plan['actual_contributions_converted_base'] == 3075
        assert plan['on_track'] is None
        assert perf['reason'] == 'posiciones_sin_valorar'
        assert perf['twrr_cumulative'] is None and perf['mwrr_xirr'] is None
    with SessionLocal() as db:
        db.info['tenant_id'] = tenant_id
        trades = db.scalars(select(Transaction)).all()
        assert {row.external_id for row in trades} == {'BUY-TSTUS', 'BUY-TSTEU', 'FUND-EUR', 'FUND-USD', 'ADD-EUR', 'OUT-EUR'}
        assert len(trades) == 6
        snapshots = db.scalars(select(PortfolioDailySnapshot).order_by(PortfolioDailySnapshot.snapshot_date)).all()
        assert [row.snapshot_date for row in snapshots] == [D0, D1]
        assert snapshots[-1].total_value_base == Decimal(str(summary['total_value']))


@pytest.mark.parametrize('lab', ['usable-fx'], indirect=True)
def test_corrected_rate_does_not_make_plan_report_complete(lab):
    api, tenant_id, _ = lab
    api('PUT', '/api/plan', {'monthly_contribution': 250, 'start_date': D0.isoformat(),
                            'target_allocations': [{'kind': 'ticker', 'label': 'TSTUS', 'target_pct': 50}]})
    _import(api, D0)
    _import(api, D1)
    # Same rate upsert as the ECB historical connector, without reimport.
    with SessionLocal() as db:
        db.info['tenant_id'] = tenant_id
        PortfolioFXService().upsert_rate(db, base_currency='EUR', quote_currency='USD',
                                        rate=Decimal('.50'), rate_date=D1, source='synthetic-correction')
        db.commit()
    summary = api('GET', '/api/portfolio/summary')
    drift = api('GET', '/api/plan/drift')
    assert summary['status'] == 'incomplete_fx'
    assert drift['status'] == 'incomplete_fx' and drift['suggestions_blocked']
    assert drift['missing_fx'] == summary['missing_fx'] == [{
        'kind': 'position_fx_stale', 'ticker': 'TSTUS', 'quote_currency': 'USD',
        'base_currency': 'EUR', 'as_of': D1.isoformat(),
    }]
    assert drift['portfolio_value_base'] == summary['total_value'] == pytest.approx(3913.50)
    assert not drift['suggestions'] and not drift['underweight_gaps']
    assert drift['current_weights_gross'] == {} and drift['gross_exposure_base'] is None
    # Reading does not rewrite any historic valuation. Reimport reconciles it explicitly.
    with SessionLocal() as db:
        db.info['tenant_id'] = tenant_id
        before = db.scalar(select(PortfolioDailySnapshot.total_value_base).where(PortfolioDailySnapshot.snapshot_date == D1))
        assert before == Decimal('4123.20')
    again = _import(api, D1)
    assert (again['trades_imported'], again['cash_transactions_imported']) == (0, 0)
    summary = api('GET', '/api/portfolio/summary')
    drift = api('GET', '/api/plan/drift')
    assert drift['status'] == summary['status'] == 'ok'
    assert drift['portfolio_value_base'] == summary['total_value'] == pytest.approx(3748.50)
    assert drift['suggestions'] and not drift['suggestions_blocked']

from datetime import UTC, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Tenant, WorkflowRun
from app.services import tracked_analysis as tracked
from app.services.thesis_job_service import WORKFLOW_NAME


def test_daily_dedupe_and_quota_tenant_scope_and_batched_status(monkeypatch):
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id='t1'), Tenant(id=2, external_id='t2')])
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        calls = []
        def enqueue(db, ticker, **kwargs):
            calls.append((ticker, kwargs))
            db.add(WorkflowRun(tenant_id=db.info['tenant_id'], workflow_name=WORKFLOW_NAME, status='succeeded', input_payload={'ticker':ticker, 'tracked':True}, result_payload={'status':'insufficient_data'}, finished_at=datetime.now(UTC)))
            db.commit()
        monkeypatch.setattr(tracked, 'enqueue_generation', enqueue)
        monkeypatch.setattr(tracked, 'DAILY_LIMIT', 2)
        tracked.enqueue_tracked_analysis(db, 'AAPL')
        tracked.enqueue_tracked_analysis(db, 'AAPL')
        tracked.enqueue_tracked_analysis(db, 'MSFT')
        tracked.enqueue_tracked_analysis(db, 'NVDA')
        assert len(calls) == 2
        assert calls[0][1]['tracked'] is True
        assert calls[0][1]['request_id'].startswith('tracked:')
        states = tracked.tracked_statuses(db, ['AAPL','MSFT'])
        assert states['AAPL']['thesis_status'] == 'insufficient_data'
        assert states['MSFT']['as_of']
        db.info.update(tenant_id=2, user_id='u2')
        assert tracked.tracked_statuses(db, ['AAPL']) == {}
        tracked.enqueue_tracked_analysis(db, 'NVDA')
        assert len(calls) == 3
        db.info.clear()
        tracked.enqueue_tracked_analysis(db, 'UNKNOWN')
        assert len(calls) == 3
        assert len(db.scalars(select(WorkflowRun)).all()) == 3
    engine.dispose()


def _company(db, ticker):
    from app.models import Company

    c = Company(ticker=ticker, name=f"{ticker} Inc", exchange="NASDAQ", currency="USD", sector="S",
                industry="I", company_type="c", valuation_model="unassigned",
                special_sources=[], special_risks=[], factor_tags=[])
    db.add(c)
    db.commit()
    return c


def _thesis(db, company, status, days_ago):
    from datetime import timedelta

    from app.models import ThesisVersion

    db.add(ThesisVersion(tenant_id=db.info["tenant_id"], company_id=company.id, version=1, status=status,
                         thesis_markdown="x", executive_summary="x",
                         created_at=datetime.now(UTC) - timedelta(days=days_ago)))
    db.commit()


def test_backfill_watchlist_encola_lo_que_falta_por_tenant(monkeypatch):
    """Owner 3-nov-2026: toda la watchlist con tesis en segundo plano, para cada usuario."""
    from app.models import WatchItem

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id='t1'), Tenant(id=2, external_id='t2')])
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        calls = []

        def enqueue(db, ticker, **kwargs):
            calls.append((db.info['tenant_id'], ticker))
            db.add(WorkflowRun(tenant_id=db.info['tenant_id'], workflow_name=WORKFLOW_NAME, status='queued',
                               input_payload={'ticker': ticker, 'tracked': True}))
            db.commit()

        monkeypatch.setattr(tracked, 'enqueue_generation', enqueue)
        final, old_insuff, new_insuff = _company(db, 'AAPL'), _company(db, 'AENA'), _company(db, 'EBRO')
        _company(db, 'ABCL')
        _thesis(db, final, 'final', 1)
        _thesis(db, old_insuff, 'insufficient_data', 5)
        _thesis(db, new_insuff, 'insufficient_data', 1)
        for symbol in ('AAPL', 'AENA', 'EBRO', 'ABCL'):
            db.add(WatchItem(tenant_id=1, symbol=symbol))
        db.commit()
        db.info.update(tenant_id=2, user_id='u2')
        db.add(WatchItem(tenant_id=2, symbol='MSFT'))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')

        out = tracked.backfill_watchlist_theses(db)
        assert sorted(out['enqueued']) == ['ABCL', 'AENA']
        assert out['skipped'] == {'AAPL': 'tesis_final', 'EBRO': 'insuficiente_reciente'}
        assert calls == [(1, 'AENA'), (1, 'ABCL')]
        # segunda pasada el mismo dia: nada nuevo (ya hay corrida activa)
        again = tracked.backfill_watchlist_theses(db)
        assert again['enqueued'] == [] and again['skipped']['ABCL'] == 'en_curso'
        # el otro usuario tiene su propia pasada
        db.info.update(tenant_id=2, user_id='u2')
        other = tracked.backfill_watchlist_theses(db)
        assert other['enqueued'] == ['MSFT'] and calls[-1] == (2, 'MSFT')
    engine.dispose()


def test_paused_symbol_blocks_direct_and_backfill_enqueue_for_only_its_tenant(monkeypatch):
    from app.models import WatchItem

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id='paused1'), Tenant(id=2, external_id='paused2')])
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        db.add(WatchItem(tenant_id=1, symbol='GFL', company='GFL', auto_analysis_enabled=False))
        db.commit()
        calls = []
        monkeypatch.setattr(tracked, 'enqueue_generation', lambda db, ticker, **kwargs: calls.append(ticker))
        tracked.enqueue_tracked_analysis(db, 'GFL')
        assert calls == []
        result = tracked.backfill_watchlist_theses(db)
        assert result['skipped']['GFL'] == 'analisis_pausado'
        assert calls == []
        db.info.update(tenant_id=2, user_id='u2')
        tracked.enqueue_tracked_analysis(db, 'GFL')
        assert calls == ['GFL']
    engine.dispose()


def test_missing_inputs_batched_constant_queries_and_tenant_isolation():
    from sqlalchemy import event

    from app.models import FundamentalModelVersion

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id='batch1'), Tenant(id=2, external_id='batch2')])
        db.commit()
        db.info['tenant_id'] = 1
        tickers = [f'BATCH{i}' for i in range(12)]
        for i, ticker in enumerate(tickers):
            company = _company(db, ticker)
            db.add(WorkflowRun(tenant_id=1, workflow_name=WORKFLOW_NAME, status='succeeded',
                input_payload={'ticker': ticker}, result_payload={'status': 'insufficient_data'}))
            if i == 11:  # Known company without model retains None, not [].
                continue
            for tenant, version, inputs in ((1, 1, ['old']), (1, 2, ['wacc', 'revenue']),
                                             (2, 99, ['private-other-tenant'])):
                db.flush()
                db.info['tenant_id'] = tenant
                db.add(FundamentalModelVersion(tenant_id=tenant, company_id=company.id,
                    version=version, engine_version='fixture', algorithm_version='fixture',
                    framework_key='dcf', horizon_years=5, status='insufficient_data',
                    publishable=False, input_fingerprint=f'i-{version}', forecast_fingerprint='f',
                    market_snapshot_fingerprint='m', valuation_snapshot_fingerprint='v',
                    model_snapshot={'missing_inputs': inputs, 'valuation': {
                        'excluded_inputs': [{'metric': 'revenue', 'reason': 'present_not_usable'}]}}))
                db.flush()
                db.info['tenant_id'] = 1
        db.commit()
        queries = []
        def record(conn, cursor, sql, params, context, many):
            queries.append(sql)
        event.listen(engine, 'before_cursor_execute', record)
        for wanted in (tickers[:1], tickers):
            queries.clear()
            states = tracked.tracked_statuses(db, wanted)
            assert len(queries) == 3  # workflows, companies, latest models
            assert sum('fundamental_model_versions' in q for q in queries) == 1
            assert states[tickers[0]]['missing_inputs'] == ['wacc']
        assert states[tickers[-1]]['missing_inputs'] is None
        db.info['tenant_id'] = 2
        assert tracked.tracked_statuses(db, tickers) == {}
    engine.dispose()


def test_backfill_empty_unauthenticated_limit_and_deduplicated(monkeypatch):
    from app.models import WatchItem

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        assert tracked.backfill_watchlist_theses(db)['reason'] == 'sin tenant'
        assert tracked.tracked_statuses(db, ['ANY']) == {}
        db.add(Tenant(id=1, external_id='empty'))
        db.commit()
        db.info['tenant_id'] = 1
        assert tracked.backfill_watchlist_theses(db)['enqueued'] == []
        db.add(WatchItem(tenant_id=1, symbol='ANY'))
        db.commit()
        assert tracked.backfill_watchlist_theses(db, limit=0)['skipped'] == {'ANY': 'tope_diario'}
        monkeypatch.setattr(tracked, 'enqueue_tracked_analysis', lambda *a: None)
        assert tracked.backfill_watchlist_theses(db)['skipped'] == {'ANY': 'deduplicado'}
    engine.dispose()


def _watch(db, symbol, tenant=1, created=None, paused=False):
    from app.models import WatchItem

    item = WatchItem(tenant_id=tenant, symbol=symbol, auto_analysis_enabled=not paused)
    if created is not None:
        item.created_at = created
    db.add(item)
    db.commit()


def test_onboarding_priority_bypasses_daily_cap_for_first_followed(monkeypatch):
    """Los primeros simbolos seguidos no esperan al cupo diario (1-dic-2026)."""
    from datetime import timedelta

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id='t1'))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        calls = []

        def enqueue(db, ticker, **kwargs):
            calls.append(ticker)
            db.add(WorkflowRun(tenant_id=1, workflow_name=WORKFLOW_NAME, status='succeeded',
                               input_payload={'ticker': ticker, 'tracked': True}))
            db.commit()

        monkeypatch.setattr(tracked, 'enqueue_generation', enqueue)
        monkeypatch.setattr(tracked, 'DAILY_LIMIT', 1)
        monkeypatch.setattr(tracked, 'ONBOARDING_PRIORITY_LIMIT', 2)
        now = datetime.now(UTC)
        _watch(db, 'AAA', created=now - timedelta(days=2))
        _watch(db, 'BBB', created=now - timedelta(days=1))
        _watch(db, 'CCC', created=now)
        tracked.enqueue_tracked_analysis(db, 'AAA')   # llena el cupo (1/1)
        tracked.enqueue_tracked_analysis(db, 'BBB')   # onboarding n.2: pasa aunque el cupo este lleno
        tracked.enqueue_tracked_analysis(db, 'CCC')   # tercera seguida: ya no es prioritaria
        tracked.enqueue_tracked_analysis(db, 'ZZZ')   # no seguida: cupo normal
        assert calls == ['AAA', 'BBB']
    engine.dispose()


def test_onboarding_priority_includes_portfolio_only_symbols(monkeypatch):
    """Un valor solo en cartera (sin watchlist) tambien entra en la prioridad."""
    from datetime import timedelta

    from app.models import Position

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id='t1'))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        calls = []
        monkeypatch.setattr(tracked, 'enqueue_generation', lambda db, ticker, **kw: calls.append(ticker))
        monkeypatch.setattr(tracked, 'DAILY_LIMIT', 0)
        monkeypatch.setattr(tracked, 'ONBOARDING_PRIORITY_LIMIT', 1)
        now = datetime.now(UTC)
        zz = _company(db, 'ZZ')
        db.add(Position(tenant_id=1, company_id=zz.id, quantity=0,
                        created_at=now - timedelta(days=3)))  # sin posicion: no cuenta
        pp = _company(db, 'PP')
        db.add(Position(tenant_id=1, company_id=pp.id, quantity=5,
                        created_at=now - timedelta(days=2)))
        _watch(db, 'AAA', created=now - timedelta(days=1))
        _watch(db, 'PP', created=now)  # duplicado watchlist+cartera: cuenta una vez
        db.commit()
        tracked.enqueue_tracked_analysis(db, 'AAA')   # watchlist pero segunda en antiguedad
        tracked.enqueue_tracked_analysis(db, 'PP')    # cartera: la mas antigua con posicion
        tracked.enqueue_tracked_analysis(db, 'ZZ')    # cantidad cero: no es prioritaria
        assert calls == ['PP']
    engine.dispose()


def test_thesis_coverage_agrega_estados_visibles():
    """La metrica distingue cubierta / generando / insuficiente / pendiente y excluye pausadas."""
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id='t1'), Tenant(id=2, external_id='t2')])
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        cov, gen, ins = _company(db, 'COV'), _company(db, 'GEN'), _company(db, 'INS')
        _thesis(db, cov, 'final', 1)
        _thesis(db, ins, 'insufficient_data', 1)
        _thesis(db, gen, 'insufficient_data', 1)  # tesis vieja, pero hay corrida activa: generando
        db.add(WorkflowRun(tenant_id=1, workflow_name=WORKFLOW_NAME, status='queued',
                           input_payload={'ticker': 'GEN', 'tracked': True}))
        db.add(WorkflowRun(tenant_id=1, workflow_name=WORKFLOW_NAME, status='succeeded',
                           input_payload={'ticker': 'PEN', 'tracked': True}))
        db.commit()
        for symbol in ('COV', 'GEN', 'INS', 'PEN'):
            _watch(db, symbol)
        _watch(db, 'PAU', paused=True)  # pausada: fuera del denominador
        # otro usuario con su propia cobertura: no contamina
        other = _company(db, 'OTH')
        db.info.update(tenant_id=2, user_id='u2')
        _thesis(db, other, 'final', 1)
        _watch(db, 'OTH', tenant=2)
        db.info.update(tenant_id=1, user_id='u1')

        out = tracked.thesis_coverage(db)
        assert out == {'followed': 5, 'paused': 1, 'evaluated': 4, 'covered': 1,
                       'generating': 1, 'insufficient_data': 1, 'pending': 1,
                       'coverage_pct': 25.0}
        db.info.update(tenant_id=2, user_id='u2')
        assert tracked.thesis_coverage(db)['coverage_pct'] == 100.0
        db.add(Tenant(id=3, external_id='t3'))
        db.commit()
        db.info.update(tenant_id=3, user_id='u3')
        assert tracked.thesis_coverage(db)['followed'] == 0  # sin seguidos: todo a cero
        db.info.clear()
        assert tracked.thesis_coverage(db)['evaluated'] == 0
    engine.dispose()


def test_thesis_coverage_route_devuelve_el_agregado():
    from app.api.routes.watchlist import watchlist_thesis_coverage

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id='t1'))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        _watch(db, 'AAA')
        out = watchlist_thesis_coverage(db)
        assert out['followed'] == 1 and out['pending'] == 1 and out['coverage_pct'] == 0.0
    engine.dispose()


def test_sweep_universe_encola_solo_sin_version_con_tope_y_exclusiones(monkeypatch):
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', 'all')
    from datetime import timedelta

    from app.models import WatchItem

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id='t1'), Tenant(id=2, external_id='t2')])
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        calls = []

        def enqueue(db, ticker, **kwargs):
            calls.append((ticker, kwargs))
            return object(), True

        monkeypatch.setattr(tracked, 'enqueue_generation', enqueue)
        done, fresh, recent, paused, delisted, a, b = (_company(db, t) for t in
                                                       ('DONE', 'FRESH', 'RECENT', 'PAUSED', 'GONE', 'AAA', 'BBB'))
        delisted.delisted_at = datetime.now(UTC)
        _thesis(db, done, 'insufficient_data', 1)
        db.add(WatchItem(tenant_id=1, symbol='PAUSED', auto_analysis_enabled=False))
        db.add(WorkflowRun(tenant_id=1, workflow_name=WORKFLOW_NAME, status='succeeded',
                           input_payload={'ticker': 'RECENT'}, created_at=datetime.now(UTC) - timedelta(days=1)))
        db.add(WorkflowRun(tenant_id=1, workflow_name=WORKFLOW_NAME, status='failed',
                           input_payload={'ticker': 'FRESH'}, created_at=datetime.now(UTC) - timedelta(days=5)))
        db.commit()
        db.info.update(tenant_id=2, user_id='u2')
        db.add(WorkflowRun(tenant_id=2, workflow_name=WORKFLOW_NAME, status='succeeded',
                           input_payload={'ticker': 'AAA'}, created_at=datetime.now(UTC)))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        out = tracked.sweep_universe_theses(db, limit=3)
        assert out['enqueued'] == ['FRESH', 'AAA', 'BBB']
        assert all(k['request_id'].startswith('universe:') and not k.get('tracked') and k.get('universe_sweep') is True
                   for _t, k in calls)
        calls.clear()
        assert tracked.sweep_universe_theses(db, limit=1)['enqueued'] == ['FRESH']
        assert tracked.sweep_universe_theses(db, limit=0) == {'status': 'skipped', 'reason': 'desactivado'}
        # otro tenant sin seguimiento: nada
        db.info.update(tenant_id=2, user_id='u2')
        assert tracked.sweep_universe_theses(db, limit=5) == {'status': 'skipped', 'reason': 'sin seguimiento'}
        db.info.clear()
        assert tracked.sweep_universe_theses(db, limit=5) == {'status': 'skipped', 'reason': 'sin tenant'}
    engine.dispose()


def test_sweep_limit_env(monkeypatch):
    monkeypatch.delenv('THESIS_UNIVERSE_SWEEP_LIMIT', raising=False)
    assert tracked._sweep_limit() == 200
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_LIMIT', '50')
    assert tracked._sweep_limit() == 50
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_LIMIT', '0')
    assert tracked._sweep_limit() == 0
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_LIMIT', '-4')
    assert tracked._sweep_limit() == 0
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_LIMIT', 'abc')
    assert tracked._sweep_limit() == 200
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_LIMIT', '  ')
    assert tracked._sweep_limit() == 200


def test_sweep_tenants_env_y_filtro(monkeypatch):
    monkeypatch.delenv('THESIS_UNIVERSE_SWEEP_TENANTS', raising=False)
    assert tracked._sweep_tenants() == frozenset({2})
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', ' ')
    assert tracked._sweep_tenants() == frozenset({2})
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', 'all')
    assert tracked._sweep_tenants() is None
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', ' ALL ')
    assert tracked._sweep_tenants() is None
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', '2, 5,')
    assert tracked._sweep_tenants() == frozenset({2, 5})
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', '2, ,5')
    assert tracked._sweep_tenants() == frozenset({2, 5})
    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', 'x')
    assert tracked._sweep_tenants() == frozenset({2})

    from app.models import WatchItem

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id='t1'), Tenant(id=2, external_id='t2')])
        db.commit()
        calls = []
        monkeypatch.setattr(tracked, 'enqueue_generation', lambda db, t, **k: (calls.append(t), (object(), True))[1])
        _company(db, 'AAA')
        for tid in (1, 2):
            db.info.update(tenant_id=tid, user_id=f'u{tid}')
            db.add(WatchItem(tenant_id=tid, symbol='ZZZ'))
            db.commit()
        monkeypatch.delenv('THESIS_UNIVERSE_SWEEP_TENANTS')
        db.info.update(tenant_id=1, user_id='u1')
        assert tracked.sweep_universe_theses(db, limit=5) == {'status': 'skipped', 'reason': 'tenant fuera del barrido'}
        assert calls == []
        db.info.update(tenant_id=2, user_id='u2')
        assert tracked.sweep_universe_theses(db, limit=5)['enqueued'] == ['AAA']
    engine.dispose()


def test_sweep_prioriza_insuficientes_con_datos_nuevos(monkeypatch):
    from datetime import timedelta

    from app.models import FinancialFact, WatchItem
    from app.models import ThesisVersion as ThesisVersionModel

    monkeypatch.setenv('THESIS_UNIVERSE_SWEEP_TENANTS', 'all')
    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id='t1'))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        calls = []
        monkeypatch.setattr(tracked, 'enqueue_generation', lambda db, t, **k: (calls.append(t), (object(), True))[1])
        new_ = _company(db, 'NEWDATA')       # insuficiente + hecho posterior -> reintento
        old_ = _company(db, 'OLDDATA')       # insuficiente, hecho anterior -> no
        nofact = _company(db, 'NOFACT')      # insuficiente sin hechos -> no
        sup = _company(db, 'SUPERSEDED')     # insuficiente vieja, ultima version final -> no
        gone = _company(db, 'GONE')          # insuficiente con dato nuevo pero de baja -> no
        _company(db, 'NEVER')                # sin version -> barrido normal, despues
        tie = _company(db, 'TIE')            # hecho con la misma marca de tiempo -> no
        second = _company(db, 'SECOND')      # segundo reintento: orden por id
        gone.delisted_at = datetime.now(UTC)
        for c in (new_, old_, nofact, gone, second):
            _thesis(db, c, 'insufficient_data', 5)
        _thesis(db, tie, 'insufficient_data', 5)
        tie_created = db.scalars(select(ThesisVersionModel.created_at).where(ThesisVersionModel.company_id == tie.id)).one()
        _thesis(db, sup, 'insufficient_data', 9)
        db.add(ThesisVersionFinal := __import__('app.models', fromlist=['ThesisVersion']).ThesisVersion(
            tenant_id=1, company_id=sup.id, version=2, status='final', thesis_markdown='x', executive_summary='x'))
        db.add(WatchItem(tenant_id=1, symbol='NEVER'))
        now = datetime.now(UTC)
        db.add(FinancialFact(tenant_id=1, company_id=tie.id, metric='m', value=1, unit='USD', period='FY',
                             updated_at=tie_created))
        for c, delta in ((second, 2), (new_, 1), (old_, 8), (sup, 1), (gone, 1)):
            db.add(FinancialFact(tenant_id=1, company_id=c.id, metric='m', value=1, unit='USD', period='FY',
                                 updated_at=now - timedelta(days=delta)))
        db.commit()
        out = tracked.sweep_universe_theses(db, limit=10)
        assert out['enqueued'] == ['NEWDATA', 'SECOND', 'NEVER']
        calls.clear()
        # el tope cuenta tambien los reintentos y estos van primero
        assert tracked.sweep_universe_theses(db, limit=1)['enqueued'] == ['NEWDATA']
    engine.dispose()


def test_insuficiente_con_dos_hechos_cuenta_el_mas_reciente(monkeypatch):
    """Un hecho anterior y otro posterior a la version insuficiente: gana el mas
    reciente (max). Con min el reintento se perderia."""
    from datetime import timedelta

    from app.models import FinancialFact

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id='t1'))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        both = _company(db, 'BOTH')
        only_old = _company(db, 'ONLYOLD')
        for c in (both, only_old):
            _thesis(db, c, 'insufficient_data', 5)
        now = datetime.now(UTC)
        for c, delta in ((both, 9), (both, 1), (only_old, 9), (only_old, 8)):
            db.add(FinancialFact(tenant_id=1, company_id=c.id, metric=f'm{delta}', value=1, unit='USD',
                                 period='FY', updated_at=now - timedelta(days=delta)))
        db.commit()
        assert tracked._insufficient_with_new_data(db, 1) == ['BOTH']
    engine.dispose()


def test_quema_de_caja_con_facts_nuevos_se_recalcula():
    """Un veredicto quema_de_caja se reintenta cuando llegan facts nuevos:
    la empresa puede haber dejado de quemar caja."""
    from datetime import timedelta

    from app.models import FinancialFact

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id='t1'))
        db.commit()
        db.info.update(tenant_id=1, user_id='u1')
        quema = _company(db, 'QUMA')
        final = _company(db, 'FINL')
        _thesis(db, quema, 'quema_de_caja', 5)
        _thesis(db, final, 'final', 5)
        now = datetime.now(UTC)
        for c in (quema, final):
            db.add(FinancialFact(tenant_id=1, company_id=c.id, metric='m', value=1, unit='USD',
                                 period='FY', updated_at=now - timedelta(days=1)))
        db.commit()
        assert tracked._insufficient_with_new_data(db, 1) == ['QUMA']
    engine.dispose()

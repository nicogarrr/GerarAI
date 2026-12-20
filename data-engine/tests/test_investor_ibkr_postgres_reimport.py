"""Concurrent Flex uploads on a disposable PostgreSQL cluster, no TCP/provider.

Set CAVAAI_IBKR_PG_BIN to a local PostgreSQL bin directory to run.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from os import getenv
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep

import pytest
from sqlalchemy import URL, create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

from app.models import Company, Portfolio, PortfolioDailySnapshot, Tenant, Transaction
from app.models.entities import Base, IbkrRawRow
from app.services import ibkr_import_service
from app.services.portfolio_fx_service import PortfolioFXService


@pytest.fixture
def import_postgres():
    bin_dir = getenv('CAVAAI_IBKR_PG_BIN')
    if not bin_dir:
        pytest.skip('Set CAVAAI_IBKR_PG_BIN to a local PostgreSQL bin directory')
    pg = Path(bin_dir)
    with TemporaryDirectory(prefix='ga-ibkr-') as root:
        cluster = Path(root) / 'cluster'
        share_dir = getenv('CAVAAI_IBKR_PG_SHARE')
        initdb = [pg / 'initdb', '-A', 'trust', '-U', 'postgres', '-D', cluster]
        if share_dir:
            initdb += ['-L', share_dir]
        run(initdb, check=True, capture_output=True)
        pg_ctl = [pg / 'pg_ctl', '-D', cluster, '-w']
        run([*pg_ctl, '-o', f"-c listen_addresses='' -c jit=off -k {root}", '-l', Path(root) / 'postgres.log', 'start'],
            check=True, capture_output=True)
        engine = create_engine(URL.create('postgresql+psycopg', username='postgres', database='postgres', query={'host': root}))
        try:
            with engine.begin() as connection:
                connection.execute(text('CREATE EXTENSION pg_trgm'))
            Base.metadata.create_all(engine)
            yield engine
        finally:
            engine.dispose()
            run([*pg_ctl, '-m', 'immediate', 'stop'], check=True, capture_output=True)


class FrozenDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 18)


def test_parallel_flex_uploads_serialize_before_reading_import_state(import_postgres, monkeypatch):
    monkeypatch.setattr(ibkr_import_service, 'date', FrozenDate)
    monkeypatch.setattr('app.services.company_enrichment_service.CompanyEnrichmentService.enrich', lambda *_: False)
    monkeypatch.setattr('app.services.market_close_sync.enqueue_price_backfills', lambda *_, **__: 0)
    monkeypatch.setattr('app.services.dca_on_add.enqueue_dca_on_add', lambda *_, **__: 0)
    engine = import_postgres
    sessions = sessionmaker(engine, autoflush=False)
    with sessions.begin() as db:
        tenant = Tenant(external_id='investor-flow-concurrent', name='Synthetic investor flow')
        other_tenant = Tenant(external_id='investor-flow-independent', name='Independent synthetic investor')
        db.add_all([tenant, other_tenant])
        db.flush()
        tenant_id, other_tenant_id = tenant.id, other_tenant.id
        for ticker, currency in [('TSTUS', 'USD'), ('TSTEU', 'EUR')]:
            db.add(Company(ticker=ticker, name=ticker, exchange='LAB', currency=currency,
                           sector='Synthetic', industry='Synthetic', company_type='imported_holding',
                           valuation_model='unassigned'))
        for active_tenant in (tenant_id, other_tenant_id):
            db.info['tenant_id'] = active_tenant
            PortfolioFXService().upsert_rate(
                db, base_currency='EUR', quote_currency='USD', rate=Decimal('.8'),
                rate_date=date(2026, 12, 17), source='synthetic',
            )

    first_at_flush, release_first, second_at_import = Event(), Event(), Event()
    pids = {}

    @event.listens_for(sessions, 'before_flush')
    def pause_before_first_insert(db, *_):
        if db.info.get('first') and not first_at_flush.is_set() and any(isinstance(row, IbkrRawRow) for row in db.new):
            first_at_flush.set()
            assert release_first.wait(15), 'Control did not release the first import'

    xml = (Path(__file__).parent / 'fixtures' / 'investor_flow' / 'ibkr-20261217.xml').read_text()

    def upload(first, active_tenant):
        with sessions() as db:
            db.info.update(tenant_id=active_tenant, first=first)
            if active_tenant == tenant_id:
                pids[first] = db.scalar(text('SELECT pg_backend_pid()'))
                if not first:
                    second_at_import.set()
            return ibkr_import_service.IBKRImportService().import_flex_xml(db, xml, expected_account_id='U0000001')

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(upload, True, tenant_id)
        blocked = False
        try:
            assert first_at_flush.wait(10)
            # Same raw rows in another tenant do not have to wait.
            other = workers.submit(upload, False, other_tenant_id).result(timeout=8)
            assert other['trades_imported'] == 2
            second = workers.submit(upload, False, tenant_id)
            assert second_at_import.wait(10)
            deadline = monotonic() + 5
            with engine.connect() as observer:
                while not second.done() and monotonic() < deadline:
                    if observer.scalar(text('SELECT :first = ANY(pg_blocking_pids(:second))'),
                                       {'first': pids[True], 'second': pids[False]}):
                        blocked = True
                        break
                    sleep(.02)
        finally:
            release_first.set()
        uploads = [first.result(timeout=15), second.result(timeout=15)]

    assert blocked, 'The second PostgreSQL transaction did not wait for the first import'
    assert [(x['trades_imported'], x['cash_transactions_imported']) for x in uploads] == [(2, 2), (0, 0)]
    assert uploads[0]['portfolio_snapshot_id'] == uploads[1]['portfolio_snapshot_id']
    with sessions() as db:
        db.info['tenant_id'] = tenant_id
        assert len(db.scalars(select(Portfolio)).all()) == 1
        assert len(db.scalars(select(Transaction)).all()) == 4
        snapshots = db.scalars(select(PortfolioDailySnapshot)).all()
        assert len(snapshots) == 1 and snapshots[0].total_value_base == Decimal('3958.20')

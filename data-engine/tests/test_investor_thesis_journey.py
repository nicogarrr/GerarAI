"""Offline TSTUS journey. The route harness uses an isolated tenant, not real auth."""
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.routes import alerts, companies
from app.core.database import get_db
from app.models.entities import (
    AlertDelivery,
    Base,
    Company,
    Document,
    FinancialFact,
    Position,
    ResearchAlert,
    Tenant,
    ThesisVersion,
)
from app.services.document_ingestion_service import DocumentIngestionService
from app.services.filing_intelligence import analyze_document

SCENARIO_ID = 'investor-journey-tstus-v1'
TICKER = 'TSTUS'
SOURCE = 'https://www.sec.gov/Archives/edgar/data/9999999999/00099999999926000001/results.htm'
PUBLISHED = datetime(2026, 11, 3, 18, tzinfo=UTC)
RELEASE = b'The issuer reports financial results. Operating income was 6 million and company ROIC was 6%.'
RULE = {'metric': 'metrica:roic', 'operator': '<', 'threshold': 0.08}


def seed_thesis(db: Session, company: Company) -> ThesisVersion:
    """After QA imports a positive TSTUS position into this same tenant."""
    assert db.scalar(select(Position.id).where(Position.company_id == company.id, Position.quantity > 0))
    thesis = ThesisVersion(
        company_id=company.id, version=1, status='published',
        thesis_markdown='## TSTUS prueba\nRevisar si el ROIC cae por debajo del 8 %.',
        executive_summary='Tesis de prueba', invalidation_rules=[RULE],
    )
    db.add_all([thesis, FinancialFact(
        company_id=company.id, metric='roic', value=Decimal('0.10'), unit='ratio',
        period='2025 Q3', fiscal_year=2025, fiscal_quarter=3, source_type='sec',
        filed=date(2025, 11, 3),
    )])
    db.commit()
    return thesis


def ingest_release(db: Session, content: bytes) -> dict:
    return DocumentIngestionService().ingest_bytes(
        db, ticker=TICKER, title='TSTUS synthetic results', content=content,
        filename='results.txt', source_type='SEC', source_url=SOURCE,
        content_type='text/plain', published_at=PUBLISHED,
        filing_metadata={'form': '8-K', 'report_date': '2026-09-30'},
    )


def attach_fixture_fact(db: Session, company: Company, document: Document) -> FinancialFact:
    """Inject the structured fact as a fixture; no claim about real provider extraction."""
    fact = FinancialFact(
        company_id=company.id, metric='roic', value=Decimal('0.06'), unit='ratio',
        period='2026 Q3', fiscal_year=2026, fiscal_quarter=3, source_id=document.id,
        source_type='sec', filed=PUBLISHED.date(),
    )
    db.add(fact)
    db.commit()
    return fact


@pytest.fixture
def journey(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # actual document store is local, under this disposable root
    monkeypatch.setenv('CAVAAI_ENABLE_AUTO_KPI_EXTRACTION', '0')
    monkeypatch.setattr(DocumentIngestionService, '_jev_doc_type_meta', staticmethod(lambda _text: {}))
    engine = create_engine(f'sqlite:///{tmp_path / "journey.sqlite"}')
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        tenant = Tenant(external_id=SCENARIO_ID, name='Synthetic investor')
        company = Company(
            ticker=TICKER, name='Synthetic USD Issuer', exchange='NASDAQ', currency='USD',
            company_type='holding', valuation_model='unassigned',
        )
        db.add_all([tenant, company])
        db.flush()
        tenant_id = tenant.id
        db.info['tenant_id'] = tenant_id
        db.add(Position(company_id=company.id, quantity=Decimal('50'), average_cost=Decimal('10.02')))
        db.commit()

        def isolated_db():
            with Session(engine) as request_db:
                request_db.info['tenant_id'] = tenant_id
                yield request_db

        app = FastAPI()
        app.include_router(alerts.router, prefix='/api/alerts')
        app.include_router(companies.router, prefix='/api/companies')
        app.dependency_overrides[get_db] = isolated_db
        with TestClient(app) as client:
            yield db, company, client
    engine.dispose()


def test_position_results_alert_and_journal(journey):
    db, company, client = journey
    thesis = seed_thesis(db, company)
    first = ingest_release(db, RELEASE)
    copy = ingest_release(db, RELEASE + b'\n')  # small byte drift, same archived document
    assert copy['status'] == 'duplicate' and copy['document_id'] == first['document_id']
    document = db.get(Document, first['document_id'])
    original, = db.scalars(select(ResearchAlert)).all()
    original_id = original.id
    assert original.alert_type == 'earnings_release'
    original_triggered = original.last_triggered_at
    inbox_query = {'priority_only': False, 'q': TICKER}
    before = client.get('/api/alerts/inbox', params=inbox_query)
    assert [item['alert_type'] for item in before.json()['items']] == ['earnings_release']
    fact = attach_fixture_fact(db, company, document)
    outcome = analyze_document(db, document)
    assert outcome['earnings']['status'] == 'ready'
    assert outcome['source']['url'] == SOURCE
    assert outcome['thesis_version_id'] == thesis.id
    check, = outcome['thesis_check']
    assert check['status'] == 'crossed'
    assert check['fact_id'] == fact.id
    assert check['observed'] == 0.06 and check['threshold'] == 0.08
    assert analyze_document(db, document) == outcome
    db.commit()

    response = client.get('/api/alerts/inbox', params=inbox_query)
    assert response.status_code == 200
    item, = response.json()['items']
    assert item['alert_type'] == 'thesis_invalidation_filing'
    assert item['id'] == original_id
    assert item['source_url'] == SOURCE
    assert item['metadata']['matching'] == ['cartera']
    assert item['metadata']['thesis_rule'] == check
    alert, = db.scalars(select(ResearchAlert)).all()
    assert alert.last_triggered_at > original_triggered
    delivery, = db.scalars(select(AlertDelivery)).all()
    assert (alert.id, 'in_app', 'delivered', 1) == (delivery.alert_id, delivery.channel, delivery.status, delivery.attempts)

    response = client.post(f'/api/companies/{TICKER}/decision-journal', json={
        'decision': 'watch', 'rationale': 'ROIC observada del 6 %; revisar antes de aumentar.',
        'invalidation_conditions': ['ROIC por debajo del 8 %'],
    })
    assert response.status_code == 201, response.text
    stored, = client.get(f'/api/companies/{TICKER}/decision-journal').json()
    assert stored['id'] == response.json()['id']
    assert stored['thesis_version_id'] == thesis.id
    assert stored['decision'] == 'watch'


def test_promotion_preserves_user_state_and_distinct_rule_deliveries(journey):
    db, company, _ = journey
    thesis = seed_thesis(db, company)
    thesis.invalidation_rules = [RULE, {**RULE, 'threshold': 0.09}]
    db.commit()
    document = db.get(Document, ingest_release(db, RELEASE)['document_id'])
    original = db.scalar(select(ResearchAlert))
    original.status = 'acknowledged'
    db.commit()
    attach_fixture_fact(db, company, document)
    analyze_document(db, document)
    analyze_document(db, document)
    db.commit()
    persisted = db.scalars(select(ResearchAlert).order_by(ResearchAlert.id)).all()
    assert len(persisted) == 2
    assert [row.alert_type for row in persisted] == ['thesis_invalidation_filing'] * 2
    assert {row.metadata_['thesis_rule']['threshold'] for row in persisted} == {0.08, 0.09}
    assert persisted[0].id == original.id and persisted[0].status == 'acknowledged'
    assert len(db.scalars(select(AlertDelivery)).all()) == 2


@pytest.mark.parametrize('legacy', [False, True])
def test_initial_crossing_never_creates_an_informational_replay(journey, legacy):
    from hashlib import sha256

    from app.services.filing_intelligence import VERSION

    db, company, _ = journey
    seed_thesis(db, company)
    document = Document(
        company_id=company.id, source_type='SEC', source_url=SOURCE,
        published_at=PUBLISHED, title='Synthetic release', checksum='test-high-first',
        metadata_={'form': '8-K', 'report_date': '2026-09-30'},
    )
    db.add(document)
    db.commit()
    fact = attach_fixture_fact(db, company, document)
    first, = analyze_document(db, document)['thesis_check']
    assert first['status'] == 'crossed'
    alert = db.scalar(select(ResearchAlert))
    if legacy:
        identity = f"{VERSION}|{document.tenant_id}|{company.id}|{SOURCE}|{document.checksum}"
        alert.fingerprint = sha256(f"{identity}|{first['rule_name']}|{first['fact_id']}".encode()).hexdigest()
    alert_id = alert.id
    db.commit()

    db.delete(fact)  # replay while the structured fact is unavailable
    db.commit()
    replay, = analyze_document(db, document)['thesis_check']
    assert replay['status'] == 'missing'
    db.commit()
    persisted, = db.scalars(select(ResearchAlert)).all()
    assert persisted.id == alert_id and persisted.alert_type == 'thesis_invalidation_filing'
    delivery, = db.scalars(select(AlertDelivery)).all()
    assert delivery.alert_id == alert_id and delivery.attempts == 1


@pytest.fixture
def filing_postgres():
    """Optional integration fixture: a disposable cluster with no TCP listener."""
    import os
    from pathlib import Path
    from subprocess import run
    from tempfile import TemporaryDirectory

    from sqlalchemy import URL
    from sqlalchemy.schema import CreateTable, sort_tables

    from app.models.entities import DocumentChunk, WatchItem

    bin_dir = os.getenv('CAVAAI_FILING_PG_BIN')
    if not bin_dir:
        pytest.skip('Set CAVAAI_FILING_PG_BIN to a local PostgreSQL bin directory')
    pg = Path(bin_dir)
    with TemporaryDirectory(prefix='ga-filing-') as root:
        cluster = Path(root) / 'cluster'
        run([pg / 'initdb', '-A', 'trust', '-U', 'postgres', '-D', cluster], check=True, capture_output=True)
        pg_ctl = [pg / 'pg_ctl', '-D', cluster, '-w']
        run([*pg_ctl, '-o', f"-c listen_addresses='' -k {root}", '-l', Path(root) / 'postgres.log', 'start'],
            check=True, capture_output=True)
        engine = create_engine(URL.create('postgresql+psycopg', username='postgres', database='postgres', query={'host': root}))
        try:
            # Actual table DDL, including FK and UNIQUE constraints. Omit
            # secondary indexes so unrelated extensions like pg_trgm aren't needed.
            tables = {model.__table__ for model in (
                Tenant, Company, Position, Document, DocumentChunk, FinancialFact,
                ThesisVersion, WatchItem, ResearchAlert, AlertDelivery,
            )}
            while True:
                missing = {fk.column.table for table in tables for fk in table.foreign_keys} - tables
                if not missing:
                    break
                tables.update(missing)
            with engine.begin() as connection:
                for table in sort_tables(tables):
                    connection.execute(CreateTable(table))
            yield engine
        finally:
            engine.dispose()
            run([*pg_ctl, '-m', 'immediate', 'stop'], check=True, capture_output=True)


@pytest.mark.parametrize('high_first', [False, True])
def test_competing_document_analyses_keep_one_delivery(filing_postgres, monkeypatch, high_first):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from time import monotonic, sleep

    from sqlalchemy import text

    from app.services import filing_intelligence

    engine = filing_postgres
    with Session(engine, expire_on_commit=False) as setup:
        tenant = Tenant(external_id=SCENARIO_ID, name='Synthetic investor')
        company = Company(ticker=TICKER, name='Synthetic USD Issuer', exchange='NASDAQ', currency='USD',
                          company_type='holding', valuation_model='unassigned')
        setup.add_all([tenant, company])
        setup.flush()
        tenant_id = tenant.id
        setup.info['tenant_id'] = tenant_id
        setup.add(Position(company_id=company.id, quantity=Decimal('50')))
        setup.flush()
        seed_thesis(setup, company)
        document = Document(company_id=company.id, source_type='SEC', source_url=SOURCE,
                            published_at=PUBLISHED, title='Synthetic release', checksum='race-results',
                            metadata_={'form': '8-K', 'report_date': '2026-09-30'})
        setup.add(document)
        setup.flush()
        document_id = document.id
        attach_fixture_fact(setup, company, document)

    check = filing_intelligence._thesis_check

    def staged_visibility(db, *args):
        return [{**row, 'observed': None, 'status': 'missing'} for row in check(db, *args)] if db.info.get('fact_missing') else check(db, *args)

    monkeypatch.setattr(filing_intelligence, '_thesis_check', staged_visibility)
    next_pid = Queue()

    def second_pass():
        with Session(engine) as second:
            second.info.update(tenant_id=tenant_id, fact_missing=high_first)
            second.execute(text("SET LOCAL lock_timeout = '10s'"))
            document = second.get(Document, document_id)
            next_pid.put(second.scalar(text('SELECT pg_backend_pid()')))
            result = analyze_document(second, document)
            second.commit()
            return result['thesis_check'][0]['status']

    with ThreadPoolExecutor(max_workers=1) as pool, Session(engine) as first:
        first.info.update(tenant_id=tenant_id, fact_missing=not high_first)
        first_pid = first.scalar(text('SELECT pg_backend_pid()'))
        original = analyze_document(first, first.get(Document, document_id))
        assert original['thesis_check'][0]['status'] == ('crossed' if high_first else 'missing')
        worker = pool.submit(second_pass)
        blocked_pid = next_pid.get(timeout=5)
        try:
            deadline = monotonic() + 5
            while monotonic() < deadline:
                if first_pid in first.scalar(text('SELECT pg_blocking_pids(:pid)'), {'pid': blocked_pid}):
                    break
                sleep(0.02)
            else:
                pytest.fail('the second analysis was never blocked by the first transaction')
        finally:
            first.commit()
        assert worker.result(timeout=10) == ('missing' if high_first else 'crossed')

    with Session(engine) as verify:
        verify.info['tenant_id'] = tenant_id
        alert, = verify.scalars(select(ResearchAlert)).all()
        delivery, = verify.scalars(select(AlertDelivery)).all()
        assert alert.alert_type == 'thesis_invalidation_filing'
        assert delivery.alert_id == alert.id and delivery.attempts == 1

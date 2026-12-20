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
    AlertDelivery, Base, Company, Document, FinancialFact, Position,
    ResearchAlert, Tenant, ThesisVersion,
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

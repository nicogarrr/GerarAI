"""Offline TSTUS journey. The route harness uses an isolated tenant, not real auth."""
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.routes import companies
from app.core.database import get_db
from app.models.entities import (
    Base, Company, Document, FinancialFact, Position,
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
        app.include_router(companies.router, prefix='/api/companies')
        app.dependency_overrides[get_db] = isolated_db
        with TestClient(app) as client:
            yield db, company, client
    engine.dispose()


def test_decision_can_explicitly_keep_filing_evidence(journey):
    db, company, client = journey
    thesis = seed_thesis(db, company)
    document = db.get(Document, ingest_release(db, RELEASE)['document_id'])
    attach_fixture_fact(db, company, document)
    analyze_document(db, document)
    db.commit()
    alert = db.scalar(select(ResearchAlert).where(ResearchAlert.alert_type == 'thesis_invalidation_filing'))
    newer = ThesisVersion(company_id=company.id, version=2, status='published', thesis_markdown='t2', executive_summary='t2')
    db.add(newer)
    db.commit()

    endpoint = f'/api/companies/{TICKER}/decision-journal'
    decision = {'decision': 'watch', 'rationale': 'Revisar el informe y mantener la posición.'}
    other = Company(ticker='TSTEU', name='Synthetic EUR Issuer', exchange='EURONEXT', currency='EUR', company_type='holding', valuation_model='unassigned')
    db.add(other)
    db.commit()
    rejected = client.post('/api/companies/TSTEU/decision-journal', json={**decision, 'filing_alert_id': alert.id})
    assert rejected.status_code == 422 and client.get('/api/companies/TSTEU/decision-journal').json() == []
    response = client.post(endpoint, json={**decision, 'filing_alert_id': alert.id})
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved['thesis_version_id'] == newer.id
    context = saved['metadata']['filing_evidence']
    assert context['alert_id'] == alert.id
    assert context['document_id'] == document.id and context['source_url'] == SOURCE
    assert context['checksum'] == document.checksum
    assert context['thesis_version_id'] == thesis.id and context['thesis_version'] == 1
    assert context['criterion'] == {'metric': 'roic', 'operator': '<', 'threshold': 0.08, 'observed': 0.06}
    # Editing or losing alert metadata later must not alter the historical snapshot.
    alert.metadata_ = {}
    db.commit()
    assert client.get(endpoint).json()[0]['metadata']['filing_evidence'] == context
    response = client.post(endpoint, json=decision)
    assert response.status_code == 201 and 'filing_evidence' not in response.json()['metadata']


def test_not_a_selectable_crossed_filing_is_rejected_without_saving(journey):
    db, company, client = journey
    seed_thesis(db, company)
    ingest_release(db, RELEASE)
    informational = db.scalar(select(ResearchAlert))
    endpoint = f'/api/companies/{TICKER}/decision-journal'
    decision = {'decision': 'watch', 'rationale': 'Esperar hasta tener el dato estructurado.'}
    response = client.post(endpoint, json={**decision, 'filing_alert_id': informational.id})
    assert response.status_code == 422, response.text
    assert client.get(endpoint).json() == []

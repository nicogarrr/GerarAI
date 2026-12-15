"""PIT selection uses availability dates, not just the period or quote date."""
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FinancialFact
from app.services.valuation_service import _assert_no_lookahead_guard
from app.valuation.call_cache import valuation_call_cache
from app.valuation.engines.ddm_fcfe import DividendDiscountEngine
from app.valuation.engines.relative_multiples import _fundamentals
from app.valuation.fact_reference import latest_fact, latest_facts, latest_facts_multi
from app.valuation.point_in_time import LookaheadError


@pytest.fixture
def world():
    eng = create_engine('sqlite://')
    Base.metadata.create_all(eng)
    with Session(eng) as db:
        company = Company(ticker='PITFILING', name='PIT filing test', exchange='NYSE', company_type='listed', valuation_model='relative_multiples')
        db.add(company)
        db.flush()
        for metric, value, period, fy, filed, inserted in [
            ('revenue', 100, '2024-12-31:FY', 2024, date(2025, 3, 1), 1),
            ('revenue', 900, '2024-12-31:FY', 2024, date(2025, 10, 1), 2),
            ('net_income', 99, '2024-12-31:FY', 2024, None, 3),
        ]:
            db.add(FinancialFact(
                company_id=company.id, metric=metric, value=value, period=period, fiscal_year=fy,
                fiscal_quarter='FY', source_type='sec', filed=filed,
                created_at=datetime(2025, 12, inserted, tzinfo=UTC),
            ))
        db.commit()
        yield db, company
    eng.dispose()


@pytest.mark.parametrize('read', [latest_facts, latest_facts_multi])
def test_replay_uses_available_filing_and_cache_keeps_cutoffs_separate(world, read):
    db, company = world
    keys = ['revenue', 'net_income']
    with valuation_call_cache(db):
        live = read(db, company.id, keys)
        march = read(db, company.id, keys, as_of=date(2025, 3, 1), cutoff=date(2025, 2, 28))
        february = read(db, company.id, keys, as_of=date(2025, 2, 28))
        october = read(db, company.id, keys, as_of=date(2025, 10, 1))
    assert live['revenue'].value == 900 and live['net_income'].value == 99
    assert march['revenue'].value == 100 and 'net_income' not in march
    assert march['revenue'].as_trace()['filed'] == '2025-03-01'
    assert not february
    assert october['revenue'].value == 900


def test_relative_fundamentals_and_single_alias_propagate_cutoff(world):
    db, company = world
    cutoff = date(2025, 6, 1)
    assert _fundamentals(db, company.id, as_of=cutoff)['revenue'] == 100
    assert latest_fact(db, company.id, 'net_income', 'revenue', as_of=cutoff).value == 100


def test_valuation_guard_rejects_old_reporting_period_filed_after_cutoff():
    valuation = {'trace': {'input_provenance': {'revenue': {'period': '2024-12-31:FY', 'filed': '2025-10-01'}}}}
    with pytest.raises(LookaheadError, match='filed'):
        _assert_no_lookahead_guard(valuation, as_of=date(2025, 6, 1))



def test_ddm_currency_uses_the_same_available_dividend_as_its_model(world):
    db, company = world
    for filed, unit in [(date(2025, 3, 1), "USD"), (date(2025, 10, 1), "EUR")]:
        db.add(FinancialFact(
            company_id=company.id, metric="dividend_per_share", value=1, unit=unit,
            period="2024-12-31:FY", fiscal_year=2024, fiscal_quarter="FY",
            source_type="sec", filed=filed, created_at=datetime.combine(filed, datetime.min.time(), UTC),
        ))
    db.commit()
    context = SimpleNamespace(db=db, company=company, as_of=date(2025, 6, 1))
    assert DividendDiscountEngine().currency_input_units(context) == ["USD"]

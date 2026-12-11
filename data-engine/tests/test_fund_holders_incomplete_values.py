"""Unknown N-PORT components must not become complete subtotals or zero."""
from datetime import date
from decimal import Decimal

import pytest

from app.services import fund_holders as fh
from app.services.connectors import form_nport_dataset as nport
from tests.test_fund_holders import APPLE, REF, _db, _zip


@pytest.mark.parametrize('missing_first', [False, True])
def test_missing_component_absorbs_value_and_weight_in_either_order(missing_first):
    rows = [f'A1\t9\tApple\t\tCOM\t{APPLE}\t10\tNS\t\tUSD\t\t\t\tLong']
    reports = nport.parse_dataset(_zip(rows), {APPLE})
    rep = reports['A1']
    assert rep.value[APPLE] is None
    assert rep.weight[APPLE] is None
    # Also exercise unknown-before-known, independent of ZIP ordering.
    if missing_first:
        reports = nport.parse_dataset(_zip(rows + [
            f'A1\t10\tApple\t\tCOM\t{APPLE}\t10\tNS\t\tUSD\t500\t\t1\tLong'
        ]), {APPLE})
        assert reports['A1'].value[APPLE] is None
        assert reports['A1'].weight[APPLE] is None


def test_incomplete_value_is_unknown_through_storage_and_public_contract():
    db = _db()
    try:
        reports = nport.parse_dataset(_zip([
            f'A1\t9\tApple\t\tCOM\t{APPLE}\t10\tNS\t\tUSD\t\t\t\tLong'
        ]), {APPLE})
        summary = fh.summarize(nport.latest_by_series(reports), APPLE)
        assert summary['value'] is None
        assert summary['shares'] == 1070
        fh.ingest_reports(db, reports, REF, 'incomplete', fh.universe_cusips(db))
        view = fh.fund_holders(db, 'AAPL')
        assert view['totals']['value_usd'] is None
        assert view['totals']['funds'] == 2
        assert view['totals']['shares'] == 1070
        assert view['top_funds'][0]['value_usd'] is None
        assert view['top_funds'][0]['weight_pct'] is None
        assert any('incomplet' in note.lower() for note in view['limitations'])
    finally:
        db.close()


def test_missing_whole_fund_value_is_not_zero_and_real_zero_is_preserved():
    rep = nport.FundReport('A', date(2026, 8, 20), date(2026, 6, 30), 'NPORT-P',
        shares={APPLE: Decimal(1)})
    assert fh.summarize({'A': rep}, APPLE)['value'] is None
    rep.value[APPLE] = Decimal(0)
    assert fh.summarize({'A': rep}, APPLE)['value'] == 0
    assert fh.summarize({}, APPLE)['value'] == 0


def test_legacy_snapshot_keeps_shares_but_not_unverified_money_or_weights():
    from app.models.public_market_data import PublicFinancialFact

    db = _db()
    try:
        fh.ingest_reports(db, nport.parse_dataset(_zip(), {APPLE}), REF, 'legacy', fh.universe_cusips(db))
        assert not any('previo' in note for note in fh.fund_holders(db, 'AAPL')['limitations'])
        for fact in db.query(PublicFinancialFact).all():
            fact.derived_from_refs = [ref for ref in (fact.derived_from_refs or []) if ref != fh.INTEGRITY_REF]
        db.commit()
        view = fh.fund_holders(db, 'AAPL')
        assert view['totals']['value_usd'] is None
        assert view['totals']['shares'] == 1060
        assert view['top_funds'][0]['value_usd'] is None and not view['by_weight']
        assert any('no verificada hasta recalcular' in note for note in view['limitations'])
    finally:
        db.close()


def test_absent_share_total_is_unknown_and_sourced_zero_stays_zero():
    from app.models.public_market_data import PublicFinancialFact

    db = _db()
    try:
        fh.ingest_reports(db, nport.parse_dataset(_zip(), {APPLE}), REF, 'shares', fh.universe_cusips(db))
        total = db.query(PublicFinancialFact).filter_by(concept_name=fh.TOTAL, metric='nport.total.shares').one()
        total.value = Decimal(0)
        db.commit()
        assert fh.fund_holders(db, 'AAPL')['totals']['shares'] == 0
        db.delete(total)
        db.commit()
        view = fh.fund_holders(db, 'AAPL')
        assert view['totals']['shares'] is None
        assert view['totals']['value_usd'] == 212000
        assert any('incomplet' in note.lower() for note in view['limitations'])
    finally:
        db.close()


@pytest.mark.parametrize(('metric', 'field', 'wrong_unit'), [
    ('nport.fund.value', 'value_usd', 'EUR'),
    ('nport.fund.shares', 'shares', 'contracts'),
    ('nport.fund.weight_pct', 'weight_pct', 'decimal'),
])
@pytest.mark.parametrize('derived', [False, True])
def test_only_same_listing_direct_filing_amounts_and_units_are_served(metric, field, wrong_unit, derived):
    from app.models.public_market_data import PublicFinancialFact

    db = _db()
    try:
        fh.ingest_reports(db, nport.parse_dataset(_zip(), {APPLE}), REF, 'basis', fh.universe_cusips(db))
        fact = db.query(PublicFinancialFact).filter_by(metric=metric, accession='A1').one()
        if derived:
            fact.derived = True
        else:
            fact.unit = wrong_unit
        db.commit()
        view = fh.fund_holders(db, 'AAPL')
        row = next(row for row in view['top_funds'] if row['accession'] == 'A1')
        assert row[field] is None
        assert view['totals']['funds'] == 2
        if field in ('value_usd', 'shares'):
            assert view['totals'][field] is None
        else:
            assert [row['accession'] for row in view['by_weight']] == ['B2']
    finally:
        db.close()


def test_missing_fund_count_is_not_a_measured_zero():
    from app.models.public_market_data import PublicFinancialFact

    db = _db()
    try:
        fh.ingest_reports(db, nport.parse_dataset(_zip(), {APPLE}), REF, 'missing-count', fh.universe_cusips(db))
        db.delete(db.query(PublicFinancialFact).filter_by(metric='nport.total.funds').one())
        db.commit()
        view = fh.fund_holders(db, 'AAPL')
        assert view['status'] == 'sin_datos' and 'totals' not in view
    finally:
        db.close()


@pytest.mark.parametrize('metric', ['nport.total.value', 'nport.total.funds', 'nport.total.shares'])
def test_aggregate_usd_requires_its_own_integrity_ref(metric):
    from app.models.public_market_data import PublicFinancialFact

    with _db() as db:
        fh.ingest_reports(db, nport.parse_dataset(_zip(), {APPLE}), REF, 'per-metric', fh.universe_cusips(db))
        total = db.query(PublicFinancialFact).filter_by(metric=metric).one()
        total.derived_from_refs = [tag for tag in total.derived_from_refs if tag != fh.INTEGRITY_REF]
        db.commit()
        view = fh.fund_holders(db, 'AAPL')
        assert view['totals'] == {
            'funds': 2, 'shares': 1060, 'value_usd': None if metric == 'nport.total.value' else 212000,
        }
        if metric == 'nport.total.funds':
            assert not view['by_weight'] and view['top_funds'][0]['value_usd'] is None


@pytest.mark.parametrize('conflicting_values', [False, True])
def test_rejected_share_fact_cannot_set_report_date_name_source_or_rank(conflicting_values):
    from app.models.public_market_data import PublicFinancialFact

    with _db() as db:
        fh.ingest_reports(db, nport.parse_dataset(_zip(), {APPLE}), REF, 'report-date', fh.universe_cusips(db))
        rejected = db.query(PublicFinancialFact).filter_by(metric='nport.fund.shares', accession='A1').one()
        money = db.query(PublicFinancialFact).filter_by(metric='nport.fund.value', accession='A1').one()
        weight = db.query(PublicFinancialFact).filter_by(metric='nport.fund.weight_pct', accession='A1').one()
        rejected.unit = 'contracts'
        rejected.period_end = date(2026, 4, 30)
        rejected.concept_name = 'WRONG|Rejected name'
        rejected.derived_from_refs = ['role:top', 'cik:999999', 'net_assets:1']
        money.derived_from_refs = weight.derived_from_refs = ['role:by_weight', 'cik:100', 'net_assets:500000']
        if conflicting_values:
            weight.period_end = date(2026, 3, 31)
        db.commit()
        view = fh.fund_holders(db, 'AAPL')
        assert view['totals']['shares'] is None and view['totals']['funds'] == 2
        assert [row['accession'] for row in view['top_funds']] == ['B2']
        if conflicting_values:
            assert [row['accession'] for row in view['by_weight']] == ['B2']
            assert view['totals']['value_usd'] is None
            assert any('fechas o datos incompatibles' in notice for notice in view['limitations'])
        else:
            row = next(row for row in view['by_weight'] if row['accession'] == 'A1')
            assert row['report_date'] == '2026-06-30' and row['name'] == 'Big Index Fund'
            assert row['shares'] is None and row['value_usd'] == 200000 and row['weight_pct'] == 3.5
            assert row['net_assets_usd'] == 500000
            assert row['filing_url'] == 'https://www.sec.gov/Archives/edgar/data/100/A1/A1-index.htm'
            assert view['totals']['value_usd'] == 212000

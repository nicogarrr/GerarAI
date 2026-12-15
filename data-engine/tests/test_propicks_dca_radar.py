from dataclasses import replace
from datetime import date

import pytest

from app.services.propicks_dca_radar import PAGE_SIZE, UNIVERSE_TARGET, RadarPrice, evaluate_candidate


def series():
    return [RadarPrice(date(2023 + i // 12, i % 12 + 1, 20), 100 + i, 100 + i, 'USD', 'official') for i in range(36)]


def evaluate(rows, **kwargs):
    return evaluate_candidate(rows, as_of=date(2025, 12, 21), settled_through=date(2025, 12, 20), expected_currency='USD', **kwargs)


def test_valid_series_and_universe_budget():
    assert UNIVERSE_TARGET == 1000 and PAGE_SIZE == 20
    result = evaluate(series())
    assert result['status'] == 'ok'
    assert result['current']['status'] == 'forming'
    assert not result['price_verified'] and not result['clear_price_signal']


@pytest.mark.parametrize('change,reason', [
    ({'currency': 'GBp'}, 'currency_mismatch'),
    ({'adjusted_close': None}, 'unverified_adjusted_series'),
    ({'close': 0}, 'unverified_adjusted_series'),
    ({'close': float('nan')}, 'unverified_adjusted_series'),
    ({'source': ''}, 'unverified_adjusted_series'),
])
def test_bad_data_fails_closed(change, reason):
    rows = series(); rows[-1] = replace(rows[-1], **change)
    assert evaluate(rows)['reason'] == reason


def test_conflicting_price_not_a_clear_four_x():
    assert evaluate(series(), reference_close=91.61, reference_date=date(2025, 12, 20))['reason'] == 'conflicting_same_session_price'


def test_reference_must_match_the_session():
    result = evaluate(series(), reference_close=135, reference_date=date(2025, 12, 19))
    assert not result['price_verified']
    assert evaluate(series(), reference_close=135, reference_date=date(2025, 12, 20))['price_verified']


def test_stale_empty_and_duplicates():
    assert evaluate([])['reason'] == 'no_settled_prices'
    assert evaluate(series()[:-1])['reason'] == 'stale'
    assert evaluate(series() + [series()[-1]])['reason'] == 'duplicate_session'


def test_future_rows_cannot_affect_signal():
    rows = series(); extra = RadarPrice(date(2026, 1, 20), 1, 1, 'USD', 'official')
    assert evaluate(rows) == evaluate(rows + [extra])
    assert evaluate_candidate(rows, as_of=date(2025, 12, 1), settled_through=date(2025, 12, 20), expected_currency='USD')['reason'] == 'future_session'


def test_too_young_not_invented():
    assert evaluate(series()[-5:])['reason'] == 'insufficient_history'


def good_quality():
    return dict(sector='Technology', funnel_passed=True, leverage=1.5,
                fcf_current=110, fcf_previous=100, periods_comparable=True,
                fundamentals_age_days=90, median_dollar_volume=10_000_000,
                volume_sessions=20, market_cap_usd=5_000_000_000)


def test_quality_separate_from_price():
    from app.services.propicks_dca_radar import quality_checks
    assert quality_checks(**good_quality())['passed']


@pytest.mark.parametrize('changes,reason', [
    ({'sector': 'Financial Services'}, 'sector_model_required'),
    ({'funnel_passed': False}, 'quality_funnel_not_passed'),
    ({'leverage': None}, 'leverage_missing_or_high'),
    ({'leverage': 3}, 'leverage_missing_or_high'),
    ({'fundamentals_age_days': 151}, 'fundamentals_stale_or_missing'),
    ({'fundamentals_age_days': None}, 'fundamentals_stale_or_missing'),
    ({'periods_comparable': False}, 'fcf_periods_not_comparable'),
    ({'fcf_current': None}, 'fcf_not_positive_and_growing'),
    ({'fcf_previous': -1}, 'fcf_not_positive_and_growing'),
    ({'fcf_current': 90}, 'fcf_not_positive_and_growing'),
    ({'volume_sessions': 19}, 'liquidity_missing_or_low'),
    ({'median_dollar_volume': 4_000_000}, 'liquidity_missing_or_low'),
    ({'market_cap_usd': None}, 'market_cap_missing_or_low'),
])
def test_quality_missing_and_failed_are_not_clear(changes, reason):
    from app.services.propicks_dca_radar import quality_checks
    result = quality_checks(**{**good_quality(), **changes})
    assert not result['passed'] and reason in result['reasons']


def test_stable_twenty_row_pages_and_tracked_exclusion():
    from app.services.propicks_dca_radar import page_candidates
    rows = [{'ticker': f'T{i:03}', 'level': 4} for i in reversed(range(45))]
    first = page_candidates(rows, outside_tracked={'T000'})
    second = page_candidates(rows, page=2, outside_tracked={'T000'})
    assert first['total'] == 44 and len(first['items']) == 20 and first['has_more']
    assert first['items'][0]['ticker'] == 'T001'
    assert not {x['ticker'] for x in first['items']} & {x['ticker'] for x in second['items']}
    assert not page_candidates(rows, page=3)['has_more']
    assert page_candidates(rows, level=3)['total'] == 0
    assert page_candidates(rows, page=0)['page'] == 1


def test_pages_order_by_relevance_not_alphabet():
    """Con el nivel saturado (900/1000 en 4X) manda la relevancia real:
    señal clara, confirmado y profundidad; el ticker solo desempata."""
    from app.services.propicks_dca_radar import page_candidates
    rows = [
        {'ticker': 'AAA', 'level': 4, 'drawdown': 0.05, 'sma_gap': 0.07},
        {'ticker': 'ZZZ', 'level': 4, 'drawdown': 0.62, 'sma_gap': 0.30},
        {'ticker': 'MMM', 'level': 4, 'drawdown': 0.45, 'clear_price_signal': True,
         'confirmed_level': 4, 'status': 'confirmed', 'price_verified': True},
        {'ticker': 'BBB', 'level': 3, 'drawdown': 0.90, 'price_verified': True},
    ]
    ordered = [row['ticker'] for row in page_candidates(rows)['items']]
    assert ordered == ['MMM', 'ZZZ', 'AAA', 'BBB']


def test_clear_opportunity_needs_both_quality_and_current_confirmed_prices():
    from app.services.propicks_dca_radar import explain_candidate
    price = dict(status='ok', price_verified=True, current={'level': 4, 'status': 'forming'},
                 confirmed={'level': 4, 'status': 'confirmed'})
    assert explain_candidate(price, {'passed': True})['clear_opportunity']
    assert not explain_candidate({**price, 'price_verified': False}, {'passed': True})['clear_opportunity']
    assert not explain_candidate({**price, 'current': {'level': 1}}, {'passed': True})['clear_opportunity']
    assert not explain_candidate({**price, 'confirmed': None}, {'passed': True})['clear_opportunity']
    assert not explain_candidate(price, {'passed': False})['clear_opportunity']
    assert explain_candidate(price, {'passed': False, 'reasons': ['fcf_missing']})['reasons'] == ['fcf_missing']
    assert explain_candidate({'status': 'invalid', 'reason': 'stale'}, {})['reasons'] == ['stale']
    assert explain_candidate({}, {})['reasons'] == ['price_unavailable']


def test_recent_changes_need_comparable_prior_scans_not_month_status():
    from app.services.propicks_dca_radar import signal_change
    current = dict(status='ok', formula_version='nico-v2', price_date='2026-10-29', current={'level': 4})
    previous = {**current, 'price_date': '2026-10-28', 'current': {'level': 3}}
    assert signal_change(current, None) == {'status': 'history_pending', 'changed': None}
    assert signal_change(current, previous)['changed'] is True
    assert signal_change(current, {**previous, 'current': {'level': 4}})['changed'] is False
    assert signal_change(current, current)['status'] == 'not_newer'
    assert signal_change(current, {**previous, 'formula_version': 'nico-v0'})['status'] == 'not_comparable'
    assert signal_change(current, {**previous, 'status': 'invalid'})['changed'] is None
    assert signal_change({**current, 'formula_version': None}, previous)['changed'] is None



def test_staleness_is_measured_against_today_not_self_declared_last_session():
    rows = series()
    result = evaluate_candidate(rows, as_of=date(2026, 1, 2),
                                settled_through=date(2025, 12, 20), expected_currency='USD')
    assert result['reason'] == 'stale'


def test_daily_drawdown_is_context_only_and_does_not_change_formula():
    rows = series()
    rows[-1] = replace(rows[-1], close=120, adjusted_close=120)
    result = evaluate(rows)
    assert result['daily_close_drawdown'] == pytest.approx(1 - 120 / 134)
    assert result['current']['metrics']['signal'] == 'combined'
    assert 'not intraday high' in result['drawdown_basis']


def test_implausible_adjusted_price_gate():
    from app.services.propicks_dca_radar import implausible_adjusted_price

    assert implausible_adjusted_price({"drawdown": 0.99, "sma_gap": 0.5})
    assert implausible_adjusted_price({"drawdown": 0.5, "sma_gap": 0.95})
    assert implausible_adjusted_price({"drawdown": float("inf")})
    # 90-95 % solo con precio verificado; sin verificar es dudoso.
    assert implausible_adjusted_price({"drawdown": 0.94, "sma_gap": 0.9})
    assert implausible_adjusted_price({"drawdown": 0.90})
    assert implausible_adjusted_price({"sma_gap": 0.92, "price_verified": False})
    assert not implausible_adjusted_price(
        {"drawdown": 0.94, "sma_gap": 0.9, "price_verified": True})
    assert not implausible_adjusted_price({"drawdown": 0.89, "sma_gap": 0.5})
    # Sin métricas no se inventa la exclusión: manda el filtro de calidad.
    assert not implausible_adjusted_price({"drawdown": None, "sma_gap": None})
    assert not implausible_adjusted_price({})


def test_implausible_gate_rejects_corrupt_metrics_and_zero_price():
    """Auditoría 4f486e06: bool/texto/negativo no encabeza ni se pinta 0,00."""
    from app.services.propicks_dca_radar import implausible_adjusted_price, page_candidates

    # True se leía como profundidad 1,0 en _depth: caída del 100 % fantasma.
    assert implausible_adjusted_price({"drawdown": True})
    assert implausible_adjusted_price({"sma_gap": "0.99"})
    assert implausible_adjusted_price({"drawdown": -0.2})
    assert implausible_adjusted_price({"drawdown": 0.5, "close": 0})
    assert implausible_adjusted_price({"drawdown": 0.5, "close": -1.5})
    assert not implausible_adjusted_price({"drawdown": 0.5, "sma_gap": -0.3, "close": 12.4})
    rows = [
        {'ticker': 'DEAD', 'level': 4, 'drawdown': 0.999, 'close': 0.01},
        {'ticker': 'ZERO', 'level': 4, 'drawdown': 0.9, 'close': 0},
        {'ticker': 'BOOL', 'level': 4, 'drawdown': True, 'close': 10},
        {'ticker': 'OKAY', 'level': 4, 'drawdown': 0.62, 'close': 25.0},
    ]
    page = page_candidates(rows)
    assert [row['ticker'] for row in page['items']] == ['OKAY']
    assert page['total'] == 1


def test_freshness_counts_business_days_not_weekend_days():
    """Cierre de viernes: vigente martes y miércoles, antiguo el jueves.

    Con días naturales caducaba el martes (4 días) y el radar pasaba a
    0 vigentes / ~900 antiguas de golpe tras un fin de semana con la
    ingesta del lunes perdida.
    """
    from app.services.propicks_dca_radar import business_days_between, is_fresh, snapshot_at

    friday = date(2026, 12, 11)
    assert friday.weekday() == 4
    assert business_days_between(friday, date(2026, 12, 14)) == 1  # lunes
    assert business_days_between(friday, date(2026, 12, 15)) == 2  # martes
    assert is_fresh(friday, as_of=date(2026, 12, 16))  # miércoles: 3 sesiones
    assert not is_fresh(friday, as_of=date(2026, 12, 17))  # jueves: 4
    payload = {
        "status": "ok", "price_date": "2026-12-11", "price_verified": True,
        "current": {"signal_date": "2026-12-11", "status": "forming",
                    "close_kind": "close", "close": 10.0, "level": 4},
        "confirmed": None, "clear_price_signal": False,
    }
    assert snapshot_at(payload, scan_day=friday, as_of=date(2026, 12, 15))["status"] == "ok"
    assert snapshot_at(payload, scan_day=friday, as_of=date(2026, 12, 17))["status"] == "stale"


def test_page_beyond_last_clamps_to_last_page_with_rows():
    """URL guardada o barrido encogido: total>0 nunca devuelve items=[].

    Antes la vista leía esa página vacía como «sin oportunidades con
    estos filtros» pese a haber candidatos vigentes.
    """
    from app.services.propicks_dca_radar import page_candidates
    rows = [{'ticker': f'T{i:03}', 'level': 4} for i in range(45)]
    page = page_candidates(rows, page=99)
    assert page['total'] == 45
    assert page['page'] == 3
    assert len(page['items']) == 5
    assert not page['has_more']
    # Sin candidatos la página declarada sigue siendo la 1, sin inventar filas.
    empty = page_candidates(rows, page=99, level=3)
    assert empty == {'page': 1, 'page_size': 20, 'total': 0, 'items': [], 'has_more': False}


def test_outside_tracked_matches_ticker_case_insensitively():
    from app.services.propicks_dca_radar import page_candidates
    rows = [{'ticker': 't01', 'level': 4}, {'ticker': 'T02', 'level': 4}]
    page = page_candidates(rows, outside_tracked={'T01'})
    assert [row['ticker'] for row in page['items']] == ['T02']
    assert page['total'] == 1


def test_stale_candidate_carries_its_last_settled_price_date():
    # La cobertura fecha el hueco de frescura con este price_date; sin él
    # la caducada contaba como inválida y sin fecha que mostrar.
    result = evaluate(series()[:-1])
    assert result['reason'] == 'stale'
    assert result['price_date'] == '2025-11-20'


def test_penny_stock_floor_excludes_sub5_and_minor_units():
    from app.services.propicks_dca_radar import is_penny_stock, page_candidates

    assert is_penny_stock({"close": 4.99, "currency": "USD"})
    assert is_penny_stock({"close": 0.35, "currency": "EUR"})
    assert not is_penny_stock({"close": 5.0, "currency": "USD"})
    assert not is_penny_stock({"close": 25.0, "currency": "USD"})
    # Subunidad: 450 GBp = 4,50 GBP (penny); 450 GBP no lo es.
    assert is_penny_stock({"close": 450, "currency": "GBp"})
    assert not is_penny_stock({"close": 450, "currency": "GBP"})
    assert not is_penny_stock({"close": 500, "currency": "GBp"})
    # Sin cierre declarado no se inventa la exclusión.
    assert not is_penny_stock({})
    assert not is_penny_stock({"close": None, "currency": "USD"})
    rows = [
        {'ticker': 'PENNY', 'level': 4, 'drawdown': 0.9, 'close': 0.8, 'currency': 'USD'},
        {'ticker': 'OKAY', 'level': 4, 'drawdown': 0.62, 'close': 25.0, 'currency': 'USD'},
    ]
    page = page_candidates(rows)
    assert [r['ticker'] for r in page['items']] == ['OKAY']
    assert page['total'] == 1


def test_extreme_verified_fall_does_not_head_the_radar():
    """Guardarraíl extremo: una caída verificada del 92 % se lista, pero no
    encabeza su nivel por haber caído más que una oportunidad del 60 %."""
    from app.services.propicks_dca_radar import page_candidates
    rows = [
        {'ticker': 'DESTRUIDA', 'level': 4, 'drawdown': 0.92, 'sma_gap': 0.90,
         'price_verified': True, 'close': 8.0},
        {'ticker': 'SANA', 'level': 4, 'drawdown': 0.60, 'sma_gap': 0.40,
         'price_verified': True, 'close': 40.0},
        {'ticker': 'LEVE', 'level': 4, 'drawdown': 0.10, 'sma_gap': 0.05,
         'price_verified': True, 'close': 90.0},
    ]
    ordered = [row['ticker'] for row in page_candidates(rows)['items']]
    assert ordered == ['SANA', 'LEVE', 'DESTRUIDA']


def test_rank_depth_saturates_beyond_eighty_percent():
    """Pasar del 80 % de caída no suma puestos: 81 % y 89 % empatan en
    profundidad de orden y desempata el ticker, no el desplome mayor."""
    from app.services.propicks_dca_radar import page_candidates
    rows = [
        {'ticker': 'ZZZ', 'level': 4, 'drawdown': 0.89, 'price_verified': True, 'close': 11.0},
        {'ticker': 'AAA', 'level': 4, 'drawdown': 0.81, 'price_verified': True, 'close': 19.0},
    ]
    ordered = [row['ticker'] for row in page_candidates(rows)['items']]
    assert ordered == ['AAA', 'ZZZ']
def test_extreme_verified_fall_does_not_head_ranking_or_reward_depth():
    from app.services.propicks_dca_radar import extreme_drawdown, page_candidates

    rows = [
        {'ticker': 'CTVA', 'level': 4, 'drawdown': 0.90, 'close': 12.0,
         'currency': 'USD', 'price_verified': True, 'status': 'confirmed',
         'confirmed_level': 4},
        {'ticker': 'ORD', 'level': 4, 'drawdown': 0.55, 'close': 40.0,
         'currency': 'USD', 'price_verified': True, 'status': 'confirmed',
         'confirmed_level': 4},
        {'ticker': 'DEEP', 'level': 4, 'drawdown': 0.79, 'close': 30.0,
         'currency': 'USD', 'price_verified': True, 'status': 'confirmed',
         'confirmed_level': 4},
    ]
    assert extreme_drawdown(rows[0])
    assert not extreme_drawdown(rows[1])
    page = page_candidates(rows)
    assert [r['ticker'] for r in page['items']] == ['DEEP', 'ORD', 'CTVA']


def test_penny_floor_uses_listing_suffix_minor_units():
    from app.services.propicks_dca_radar import is_penny_stock

    assert is_penny_stock({'ticker': 'VOD.L', 'close': 450, 'currency': 'GBP'})
    assert is_penny_stock({'ticker': 'VOD.L', 'close': 450, 'currency': None})
    assert not is_penny_stock({'ticker': 'VOD.L', 'close': 550, 'currency': 'GBP'})
    assert is_penny_stock({'ticker': 'XYZ.JO', 'close': 450, 'currency': 'ZAR'})
    assert not is_penny_stock({'ticker': 'BRK.B', 'close': 450, 'currency': 'USD'})


def test_quality_summary_partitions_and_breaks_down_reasons():
    from app.services.propicks_dca_radar import summarize_quality_reasons

    summary = summarize_quality_reasons([
        {'passed': True, 'reasons': []},
        {'passed': False, 'reasons': ['liquidity_missing_or_low', 'market_cap_missing_or_low']},
        {'passed': False, 'reasons': ['liquidity_missing_or_low']},
        None,
    ])
    assert summary['evaluated'] == 4
    assert summary['passed'] == 1
    assert summary['excluded'] == 3
    assert summary['passed'] + summary['excluded'] == summary['evaluated']
    assert summary['by_reason']['liquidity_missing_or_low'] == 2
    assert summary['by_reason']['quality_unavailable'] == 1

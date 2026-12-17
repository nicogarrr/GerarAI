import { beforeEach, expect, it } from 'vitest';
import { createPrivateViewScope, type PrivateViewScope } from '@/lib/auth/private-view-cache';

import {
    readCachedRecommendations,
    writeCachedRecommendations,
    type CachedRecommendations,
} from '@/lib/research/recommendations-cache';

const entry: CachedRecommendations = {
    items: [
        {
            ticker: 'AAA',
            verdict: 'estudiar',
            verdict_label: 'Estudiar',
            score: 80,
            score_max: 100,
            confidence: 0.9,
            score_components: { valoracion: 30 },
            confidence_blocks_present: ['valoracion'],
            confidence_blocks_total: 10,
            confidence_cap: null,
            confidence_cap_reason: null,
            quality_score: 75,
            completeness_score: 90,
            study_blockers: [],
            study_blocker_reason: null,
            upside_pct: 0.4,
            what: 'Empresa de ejemplo',
            missing_data: [],
            fair_value: {
                thesis_version: 1,
                publishable: true,
                stale: false,
                plausible: true,
                scenario_range: { low: 90, high: 150 },
                model_discrepancy: false,
                as_of: '2026-12-14',
            },
            price_as_of: '2026-12-14',
            thesis_as_of: '2026-12-14',
        },
    ],
    origins: { AAA: 'portfolio' },
    missing: ['BBB'],
    fetchedAt: '2026-12-15T07:30:00.000Z',
};

let scope: PrivateViewScope;
beforeEach(() => { localStorage.clear(); scope = createPrivateViewScope('one'); });

it('scopes reads and writes by account, keeping the fetch date', () => {
    writeCachedRecommendations(scope, 'one', entry);
    expect(readCachedRecommendations(scope, 'one')).toEqual(entry);
    expect(readCachedRecommendations(scope, 'two')).toBeNull();
});

it('an empty ranking is not a usable snapshot', () => {
    writeCachedRecommendations(scope, 'one', { ...entry, items: [] });
    expect(readCachedRecommendations(scope, 'one')).toBeNull();
});

it.each([
    null,
    'bad',
    {},
    { ...entry, fetchedAt: 'not-a-date' },
    { ...entry, items: 'AAA' },
    { ...entry, items: [{ ...entry.items[0], verdict: 'comprar' }] },
    { ...entry, items: [{ ...entry.items[0], score: '80' }] },
    { ...entry, items: [{ ...entry.items[0], fair_value: { publishable: 'yes', stale: false } }] },
    { ...entry, origins: { AAA: 'otra-cuenta' } },
    { ...entry, missing: [42] },
])('rejects malformed cache entry %s', (raw) => {
    scope.write('recommendations', 'one', raw);
    expect(readCachedRecommendations(scope, 'one')).toBeNull();
});

it.each([
    { ...entry, items: [entry.items[0], { ...entry.items[0], ticker: 'aaa' }] },
    { ...entry, missing: ['BBB', 'bbb'] },
    { ...entry, missing: ['AAA'] },
    { ...entry, fetchedAt: '9999-01-01T00:00:00.000Z' },
    { ...entry, items: [{ ...entry.items[0], fair_value: { ...entry.items[0].fair_value!, as_of: 20261214 } }] },
    { ...entry, items: [{ ...entry.items[0], price_as_of: { date: '2026-12-14' } }] },
    { ...entry, items: [{ ...entry.items[0], fair_value: { ...entry.items[0].fair_value!, plausible: 'yes' } }] },
])('rejects duplicated/future/type-broken cache entry %s', (raw) => {
    scope.write('recommendations', 'one', raw);
    expect(readCachedRecommendations(scope, 'one')).toBeNull();
});

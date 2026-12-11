import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createPrivateViewScope, type PrivateViewScope } from '@/lib/auth/private-view-cache';

import { readCachedPlan, writeCachedPlan, type CachedPlan } from '@/lib/plan/plan-cache';

const entry: CachedPlan = {
    plan: { plan_exists: true, monthly_contribution: 100, base_currency: 'EUR' },
    contributions: [{ id: 1, date: '2026-01-01', amount: 100, currency: 'EUR' }],
    drift: { plan_exists: true, status: 'on_track' },
    split: null,
    currencyContractEnabled: true,
    fetchedAt: '2026-12-11T10:00:00.000Z',
};

let scope: PrivateViewScope;
beforeEach(() => { localStorage.clear(); scope = createPrivateViewScope('one'); });
afterEach(() => vi.restoreAllMocks());

it('scopes reads and writes by account', () => {
    writeCachedPlan(scope, 'one', entry);
    expect(readCachedPlan(scope, 'one')).toEqual(entry);
    expect(readCachedPlan(scope, 'two')).toBeNull();
});

it('accepts a snapshot with no plan yet (null plan, empty contributions)', () => {
    const noPlan: CachedPlan = { ...entry, plan: null, contributions: [], drift: null };
    writeCachedPlan(scope, 'one', noPlan);
    expect(readCachedPlan(scope, 'one')).toEqual(noPlan);
});

it.each([
    null,
    'bad',
    '{}',
    'null',
    JSON.stringify({ ...entry, fetchedAt: 'not-a-date' }),
    JSON.stringify({ ...entry, plan: [] }),
    JSON.stringify({ ...entry, contributions: {} }),
    JSON.stringify({ ...entry, contributions: ['not-a-record'] }),
    JSON.stringify({ ...entry, drift: 'on_track' }),
    JSON.stringify({ ...entry, split: { plan_exists: 'yes' } }),
    JSON.stringify({ ...entry, currencyContractEnabled: 'yes' }),
])('rejects malformed cache entry %s', (raw) => {
    let value: unknown = raw;
    if (raw) { try { value = JSON.parse(raw); } catch { /* deliberately malformed */ } }
    scope.write('plan', 'one', value);
    expect(readCachedPlan(scope, 'one')).toBeNull();
});

it('denied storage does not block reading or writing', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
        throw new Error('denied');
    });
    expect(readCachedPlan(scope, 'one')).toBeNull();
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
        throw new Error('full');
    });
    const isolated = createPrivateViewScope('one');
    expect(() => writeCachedPlan(isolated, 'one', entry)).not.toThrow();
    expect(readCachedPlan(isolated, 'one')).toEqual(entry);
});

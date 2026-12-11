import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createPrivateViewScope, type PrivateViewScope } from '@/lib/auth/private-view-cache';

import { readCachedAlertsOverview, writeCachedAlertsOverview, type CachedAlertsOverview } from '@/lib/alerts/alerts-cache';
import type { Alert, TriggeredAlertDelivery } from '@/lib/actions/alerts.actions';

const alert = {
    _id: '1',
    symbol: 'AAPL',
    type: 'price_above',
    condition: { operator: '>', value: 200 },
    isActive: true,
    createdAt: '2026-01-01T00:00:00.000Z',
    updatedAt: '2026-01-02T00:00:00.000Z',
    channels: ['in_app'],
    triggerCount: 0,
    lastValue: '199.50',
    lastCloseDate: '2026-01-02',
} as Alert;

const recent = {
    id: 7,
    title: 'AAPL por encima de 200',
    message: 'AAPL cerró a 201',
    severity: 'info',
    status: 'triggered',
    alert_type: 'price_above',
    channels: ['in_app'],
    deliveries: { in_app: { status: 'delivered' } },
    ticker: 'AAPL',
    triggeredAt: '2026-01-02T15:30:00.000Z',
    sourceUrl: null,
    companyName: 'Apple Inc.',
    eventDate: null,
    eventDateSource: null,
    eventForm: null,
    createdAt: '2026-01-02T15:30:00.000Z',
} as TriggeredAlertDelivery;

const entry: CachedAlertsOverview = {
    alerts: [alert],
    recent: [recent],
    fetchedAt: '2026-12-11T10:00:00.000Z',
};

let scope: PrivateViewScope;
beforeEach(() => { localStorage.clear(); scope = createPrivateViewScope('one'); });
afterEach(() => vi.restoreAllMocks());

it('scopes reads and writes by account', () => {
    writeCachedAlertsOverview(scope, 'one', entry);
    expect(readCachedAlertsOverview(scope, 'one')).toEqual(entry);
    expect(readCachedAlertsOverview(scope, 'two')).toBeNull();
});

it.each([
    null,
    'bad',
    '{}',
    'null',
    JSON.stringify({ ...entry, fetchedAt: 'not-a-date' }),
    JSON.stringify({ ...entry, alerts: [{ ...alert, symbol: 5 }] }),
    JSON.stringify({ ...entry, alerts: [{ ...alert, type: 5 }] }),
    JSON.stringify({ ...entry, alerts: [{ ...alert, condition: { operator: '>>', value: 1 } }] }),
    JSON.stringify({ ...entry, alerts: [{ ...alert, triggerCount: 'many' }] }),
    JSON.stringify({ ...entry, alerts: [{ ...alert, channels: 'in_app' }] }),
    JSON.stringify({ ...entry, recent: [{ ...recent, id: 'seven' }] }),
    JSON.stringify({ ...entry, recent: [{ ...recent, deliveries: [] }] }),
    JSON.stringify({ ...entry, fetchedAt: '2026-12-11T10:00:00.000Z', alerts: 'none' }),
])('rejects malformed cache entry %s', (raw) => {
    let value: unknown = raw;
    if (raw) { try { value = JSON.parse(raw); } catch { /* deliberately malformed */ } }
    scope.write('alerts', 'one', value);
    expect(readCachedAlertsOverview(scope, 'one')).toBeNull();
});

it('denied storage does not block reading or writing', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
        throw new Error('denied');
    });
    expect(readCachedAlertsOverview(scope, 'one')).toBeNull();
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
        throw new Error('full');
    });
    const isolated = createPrivateViewScope('one');
    expect(() => writeCachedAlertsOverview(isolated, 'one', entry)).not.toThrow();
    expect(readCachedAlertsOverview(isolated, 'one')).toEqual(entry);
});

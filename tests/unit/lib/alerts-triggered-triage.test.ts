import { describe, expect, it } from 'vitest';
import { groupTriggeredAlerts, type TriggeredGroupable } from '@/lib/alerts/triggered-groups';

const item = (over: Partial<TriggeredGroupable>): TriggeredGroupable => ({
    id: 1,
    severity: 'medium',
    alert_type: 'price_above',
    ticker: 'MSFT',
    triggeredAt: '2026-12-14T10:00:00Z',
    createdAt: '2026-12-14T10:00:00Z',
    status: 'open',
    ...over,
});

describe('groupTriggeredAlerts: triaje dentro del grupo', () => {
    it('accionables primero: abierta crítica, luego alta, reconocida, silenciada y resuelta', () => {
        const groups = groupTriggeredAlerts([
            item({ id: 5, severity: 'critical', status: 'resolved', triggeredAt: '2026-12-14T12:00:00Z' }),
            item({ id: 4, severity: 'critical', status: 'snoozed', triggeredAt: '2026-12-14T11:00:00Z' }),
            item({ id: 3, severity: 'critical', status: 'acknowledged', triggeredAt: '2026-12-14T11:30:00Z' }),
            item({ id: 2, severity: 'high', triggeredAt: '2026-12-14T12:30:00Z' }),
            item({ id: 1, severity: 'critical', triggeredAt: '2026-12-14T09:00:00Z' }),
        ]);
        expect(groups).toHaveLength(1);
        expect(groups[0].items.map((entry) => entry.id)).toEqual([1, 2, 3, 4, 5]);
    });

    it('a igual estado y severidad, la más reciente primero', () => {
        const groups = groupTriggeredAlerts([
            item({ id: 1, severity: 'high', triggeredAt: '2026-12-13T10:00:00Z' }),
            item({ id: 2, severity: 'high', triggeredAt: '2026-12-14T10:00:00Z' }),
        ]);
        expect(groups[0].items.map((entry) => entry.id)).toEqual([2, 1]);
    });

    it('la noticia crítica sin titular ni fuente no encabeza su grupo', () => {
        const groups = groupTriggeredAlerts([
            item({ id: 1, severity: 'critical', alert_type: 'tracked_news', title: 'Noticia sobre MSFT', triggeredAt: '2026-12-14T12:00:00Z' }),
            item({ id: 2, severity: 'critical', alert_type: 'tracked_news',
                eventHeadline: 'MSFT comunica los resultados del trimestre', sourceUrl: 'https://example.test/resultados',
                triggeredAt: '2026-12-14T09:00:00Z' }),
            item({ id: 3, severity: 'high', triggeredAt: '2026-12-14T10:00:00Z' }),
        ]);
        const news = groups.find((group) => group.alertType === 'news');
        const price = groups.find((group) => group.alertType === 'price');
        expect(news?.items.map((entry) => entry.id)).toEqual([2, 1]);
        expect(news?.severityCounts).toEqual({ high: 1, medium: 1 });
        expect(price?.items.map((entry) => entry.id)).toEqual([3]);
    });
});

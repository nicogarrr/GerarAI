import { describe, expect, it } from 'vitest';
import { dedupeSortCatalystEvents, summarizeCatalystEvents } from '@/lib/calendar/catalyst-events';
import type { CatalystEvent } from '@/lib/actions/catalysts.actions';

const event = (over: Partial<CatalystEvent>): CatalystEvent => ({
    date: '2026-12-16', ticker: 'AAPL', type: 'earnings', title: 'Resultados',
    detail: null, source: 'nasdaq', origin: 'cartera', ...over,
});

describe('catalyst-events', () => {
    it('ordena cronológico ascendente aunque el backend lo sirva al revés', () => {
        const out = dedupeSortCatalystEvents([
            event({ date: '2026-12-20', ticker: 'MSFT' }),
            event({ date: '2026-12-16' }),
            event({ date: '2026-12-18', ticker: 'NVDA' }),
        ]);
        expect(out.map((row) => row.date)).toEqual(['2026-12-16', '2026-12-18', '2026-12-20']);
    });

    it('el mismo hecho dos veces es una fila; manda cartera con detalle', () => {
        const out = dedupeSortCatalystEvents([
            event({ origin: 'watchlist', detail: null }),
            event({ origin: 'cartera', detail: 'BPA estimado 1,50' }),
            event({ type: 'dividend_ex', title: 'Ex-dividendo' }),
        ]);
        expect(out).toHaveLength(2);
        expect(out.find(row => row.type === 'earnings')).toMatchObject({
            origin: 'cartera', detail: 'BPA estimado 1,50',
        });
        expect(out.filter(row => row.type === 'dividend_ex')).toHaveLength(1);
    });

    it('resumen: próximos 7 días, origen y qué requiere revisar', () => {
        const events = dedupeSortCatalystEvents([
            event({ date: '2026-12-16' }),
            event({ date: '2026-12-20', ticker: 'BN', type: 'corporate_action', title: 'Split' }),
            event({ date: '2027-01-10', ticker: 'MSFT', origin: 'watchlist' }),
        ]);
        const summary = summarizeCatalystEvents(events, '2026-12-15');
        expect(summary).toMatchObject({ total: 3, next7: 2, fromPortfolio: 2, fromWatchlist: 1, needsReview: 1 });
        expect(summary.next?.ticker).toBe('AAPL');
    });
});

import { describe, expect, it, vi } from 'vitest';

const researchRequest = vi.fn();

vi.mock('@/lib/research/client', () => ({
    researchRequest: (...args: unknown[]) => researchRequest(...args),
}));

import { fetchDatedChanges } from '@/lib/market/dated-change';

describe('fetchDatedChanges', () => {
    it('publica el cierre datado aunque la variación sea N/D (AMZN/GOOGL)', async () => {
        researchRequest.mockResolvedValue({
            items: {
                AMZN: {
                    price: 230.5,
                    currency: 'USD',
                    change: null,
                    change_pct: null,
                    previous_close: null,
                    date: '2026-12-11',
                    source: 'yfinance',
                    registered_at: null,
                },
                GOOGL: {
                    price: 315.25,
                    currency: 'USD',
                    change: 1.5,
                    change_pct: 0.48,
                    previous_close: 313.75,
                    date: '2026-12-11',
                    source: 'yfinance',
                    registered_at: null,
                },
                BAD: {
                    price: 0,
                    currency: 'USD',
                    change: null,
                    change_pct: null,
                    previous_close: null,
                    date: null,
                },
            },
        });

        const out = await fetchDatedChanges(['AMZN', 'GOOGL', 'BAD']);

        expect(out.AMZN?.price).toBe(230.5);
        expect(out.AMZN?.changePercent).toBeNull();
        expect(out.AMZN?.date).toBe('2026-12-11');
        expect(out.GOOGL?.changePercent).toBe(0.48);
        // Sin precio válido no se finge una cotización.
        expect(out.BAD).toBeUndefined();
    });
});

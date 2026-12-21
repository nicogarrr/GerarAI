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

    it('conserva el último precio utilizable aunque la variación no cuadre', async () => {
        // Split sin ajustar o unidad mezclada: el cierre real no se tira;
        // solo la variación incoherente queda N/D (absoluta Y porcentual).
        researchRequest.mockResolvedValue({
            items: {
                SPLIT: { price: 10, currency: 'USD', change: 5, change_pct: 5, previous_close: 100, date: '2026-12-11', source: null, registered_at: null },
            },
        });
        const out = await fetchDatedChanges(['SPLIT']);
        expect(out.SPLIT?.price).toBe(10);
        expect(out.SPLIT?.change).toBeNull();
        expect(out.SPLIT?.changePercent).toBeNull();
        expect(out.SPLIT?.date).toBe('2026-12-11');
    });

    it('invalida una fecha de sesión futura y conserva el cierre sin datar', async () => {
        researchRequest.mockResolvedValue({
            items: {
                FUT: { price: 10, currency: 'USD', change: 1, change_pct: 11.11, previous_close: 9, date: '2999-01-01', source: null, registered_at: null },
            },
        });
        const out = await fetchDatedChanges(['FUT']);
        expect(out.FUT?.price).toBe(10);
        expect(out.FUT?.change).toBe(1);
        expect(out.FUT?.changePercent).toBe(11.11);
        expect(out.FUT?.date).toBeNull();
    });

    it('conserva el cierre pero no publica sesiones inexistentes en el calendario', async () => {
        const base = { price: 110, currency: 'USD', change: 10, change_pct: 10, previous_close: 100, source: 'yfinance' };
        researchRequest.mockResolvedValue({
            items: {
                BAD: { ...base, date: '2026-02-29', previous_date: '2026-02-27' },
                BADPREV: { ...base, date: '2026-03-02', previous_date: '2026-02-29' },
                LEAP: { ...base, date: '2024-03-01', previous_date: '2024-02-29' },
            },
        });
        const out = await fetchDatedChanges(['BAD', 'BADPREV', 'LEAP']);
        expect(out.BAD).toMatchObject({ price: 110, date: null, changePercent: 10 });
        expect(out.BADPREV).toMatchObject({ price: 110, date: '2026-03-02', changePercent: 10, previousDate: null });
        expect(out.LEAP?.previousDate).toBe('2024-02-29');
    });

    it('no publica un porcentaje incompatible aunque el cambio absoluto cuadre', async () => {
        // De 100 a 10: el absoluto −90 es coherente y se conserva; el
        // −900 % (corresponde −90 %) no se publica.
        researchRequest.mockResolvedValue({
            items: {
                SPLIT: { price: 10, currency: 'USD', change: -90, change_pct: -900, previous_close: 100, date: '2026-12-11', source: null, registered_at: null },
            },
        });
        const out = await fetchDatedChanges(['SPLIT']);
        expect(out.SPLIT?.price).toBe(10);
        expect(out.SPLIT?.change).toBe(-90);
        expect(out.SPLIT?.changePercent).toBeNull();
        expect(out.SPLIT?.date).toBe('2026-12-11');
    });
});

describe('fetchDatedChanges previousDate', () => {
    it('declara la sesión del cierre anterior solo si la variación se publica', async () => {
        researchRequest.mockResolvedValue({
            items: {
                OK: { price: 110, currency: 'USD', change: 10, change_pct: 10, previous_close: 100, date: '2026-12-16', previous_date: '2026-12-15', source: 'yfinance', registered_at: null },
                STALE: { price: 110, currency: 'USD', change: null, change_pct: null, previous_close: null, date: '2026-12-14', previous_date: null, source: 'yfinance', registered_at: null },
                BADPREV: { price: 110, currency: 'USD', change: 10, change_pct: 10, previous_close: 100, date: '2026-12-16', previous_date: '2026-12-16', source: 'yfinance', registered_at: null },
            },
        });
        const out = await fetchDatedChanges(['OK', 'STALE', 'BADPREV']);
        expect(out.OK?.previousDate).toBe('2026-12-15');
        expect(out.STALE?.previousDate).toBeNull();
        // Una sesión previa que no es anterior no se declara.
        expect(out.BADPREV?.previousDate).toBeNull();
    });
});

import { beforeEach, describe, expect, it, vi } from 'vitest';

// Auditoría watchlist: primeras filas sin precio. El backend devuelve el
// cierre oficial datado con change_pct null cuando la variación no es
// comparable (sesión no común / sin cierre previo inmediato) y el frontend
// tiraba la fila entera, precio incluido. El cierre debe sobrevivir como
// fallback etiquetado (fecha + fuente) con la variación en null.
const h = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: h.request }));

import { fetchDatedChanges } from '@/lib/market/dated-change';

beforeEach(() => {
    h.request.mockReset();
});

describe('fetchDatedChanges: cierre sin variación comparable', () => {
    it('conserva precio, fecha y fuente con changePercent null (nunca 0 % fabricado)', async () => {
        h.request.mockResolvedValue({
            items: {
                'SAN.MC': {
                    price: 4.21,
                    currency: 'EUR',
                    change: null,
                    change_pct: null,
                    previous_close: null,
                    date: '2026-12-11',
                    source: 'yfinance',
                    registered_at: '2026-12-11T18:00:00+01:00',
                },
            },
        });
        const out = await fetchDatedChanges(['SAN.MC']);
        expect(out['SAN.MC']).toEqual({
            price: 4.21,
            currency: 'EUR',
            change: null,
            changePercent: null,
            previousClose: null,
            date: '2026-12-11',
            previousDate: null,
            source: 'yfinance',
            registeredAt: '2026-12-11T18:00:00+01:00',
        });
    });

    it('con variación comparable la conserva igual que antes', async () => {
        h.request.mockResolvedValue({
            items: {
                AAPL: {
                    price: 190,
                    currency: 'USD',
                    change: 1,
                    change_pct: 0.53,
                    previous_close: 189,
                    date: '2026-12-11',
                    source: 'yfinance',
                    registered_at: null,
                },
            },
        });
        const out = await fetchDatedChanges(['AAPL']);
        expect(out.AAPL.changePercent).toBe(0.53);
        expect(out.AAPL.previousClose).toBe(189);
    });

    it('sin precio válido (null, 0 o no finito) el ticker no aparece', async () => {
        h.request.mockResolvedValue({
            items: {
                SINPRECIO: { price: null, currency: null, change: null, change_pct: null, previous_close: null, date: null, source: null },
                CERO: { price: 0, currency: 'USD', change: null, change_pct: null, previous_close: null, date: '2026-12-11', source: 'yfinance' },
                NAN: { price: Number.NaN, currency: 'USD', change: null, change_pct: 1, previous_close: 10, date: '2026-12-11', source: 'yfinance' },
            },
        });
        expect(await fetchDatedChanges(['SINPRECIO', 'CERO', 'NAN'])).toEqual({});
    });

    it('cierre anterior no positivo o variación no finita quedan en null, el precio se queda', async () => {
        h.request.mockResolvedValue({
            items: {
                XYZ: {
                    price: 10,
                    currency: 'USD',
                    change: Number.POSITIVE_INFINITY,
                    change_pct: Number.NaN,
                    previous_close: 0,
                    date: '2026-12-11',
                    source: 'yfinance',
                },
            },
        });
        const out = await fetchDatedChanges(['XYZ']);
        expect(out.XYZ.price).toBe(10);
        expect(out.XYZ.change).toBeNull();
        expect(out.XYZ.changePercent).toBeNull();
        expect(out.XYZ.previousClose).toBeNull();
    });
});

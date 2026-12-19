import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ request: vi.fn(), user: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: m.request }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: m.user }));

import { getPortfolioHistory } from '@/lib/actions/portfolio-history.actions';

beforeEach(() => {
    m.request.mockReset();
    m.user.mockReset();
    m.user.mockResolvedValue({ id: 'user-1' });
});

describe('getPortfolioHistory', () => {
    it('pide el historial único con kind/limit/offset y mapea el contrato', async () => {
        m.request.mockResolvedValue({
            items: [
                {
                    id: 7, kind: 'buy', date: '2026-01-15', symbol: 'AAPL', name: 'Apple Inc.',
                    isin: 'US0378331005', quantity: 3, price: 10.5, gross: 31.5, net: 32.5,
                    fees: 1, currency: 'EUR', fx_rate: 0.92, amount: null, notes: 'Compra mensual',
                },
                {
                    id: 'c1', kind: 'contribution', date: '2026-01-10', symbol: null, name: null,
                    isin: null, quantity: null, price: null, gross: null, net: null,
                    fees: null, currency: 'EUR', fx_rate: null, amount: 500,
                },
            ],
            total: 120, has_more: true, next_offset: 100,
        });
        const result = await getPortfolioHistory('user-1', 'all', 50, 50);
        expect(m.request).toHaveBeenCalledWith(
            '/api/portfolio/history?kind=all&limit=50&offset=50',
            { fast: true },
        );
        expect(result.total).toBe(120);
        expect(result.hasMore).toBe(true);
        expect(result.nextOffset).toBe(100);
        expect(result.items[0]).toMatchObject({ id: 'transaction-7', transactionId: '7', kind: 'buy', fxRate: 0.92, isin: 'US0378331005', notes: 'Compra mensual' });
        expect(result.items[1]).toMatchObject({ kind: 'contribution', transactionId: null, amount: 500, symbol: null, notes: '' });
    });

    it('valores no finitos o vacíos llegan como ausencia (null), no como 0', async () => {
        m.request.mockResolvedValue({
            items: [{
                id: 1, kind: 'sell', date: '2026-01-15', symbol: ' ', name: '',
                isin: null, quantity: Number.NaN, price: Infinity, gross: null, net: null,
                fees: null, currency: null, fx_rate: null, amount: null,
            }],
            total: 1, has_more: false, next_offset: null,
        });
        const result = await getPortfolioHistory('user-1', 'sell');
        expect(result.items[0]).toMatchObject({
            symbol: null, name: null, quantity: null, price: null, currency: null,
        });
        expect(result.hasMore).toBe(false);
    });

    it('mantiene claves separadas por fuente y rechaza IDs no canónicos sin extraer un fragmento', async () => {
        const date = '2026-01-15';
        m.request.mockResolvedValue({ items: [
            { id: 19, source: 'transaction', kind: 'sell', date },
            { id: 19, source: 'plan', kind: 'contribution', date },
            { id: 19, source: 'broker', kind: 'contribution', date },
            { id: 'transaction-23', source: 'transaction', kind: 'buy', date },
            { id: '-23', source: 'transaction', kind: 'buy', date },
            { id: '9007199254740992', source: 'transaction', kind: 'buy', date },
            { id: 23, source: 'unknown', kind: 'buy', date },
        ], total: 7, has_more: false, next_offset: null });
        const result = await getPortfolioHistory('user-1');
        expect(result.items.slice(0, 3).map((item) => item.id)).toEqual(['transaction-19', 'plan-19', 'broker-19']);
        expect(result.items.map((item) => item.transactionId)).toEqual(['19', null, null, null, null, null, null]);
    });

    it('kind/offset/limit inválidos se sanean antes de llamar', async () => {
        m.request.mockResolvedValue({ items: [], total: 0, has_more: false, next_offset: null });
        await getPortfolioHistory('user-1', 'dividend' as never, -5, 0);
        expect(m.request).toHaveBeenCalledWith(
            '/api/portfolio/history?kind=all&limit=50&offset=0',
            { fast: true },
        );
    });

    it('pedir la cartera de otro usuario no llama al backend', async () => {
        await expect(getPortfolioHistory('otro')).rejects.toThrow(/another user/);
        expect(m.request).not.toHaveBeenCalled();
    });
});

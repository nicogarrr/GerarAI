import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ request: vi.fn(), user: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest: m.request, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: m.user }));
vi.mock('next/cache', () => ({ revalidatePath: vi.fn() }));

import { refreshPortfolioQuotes } from '@/lib/actions/portfolio.actions';
import { requestCache } from '@/lib/cache/requestCache';
import { AuthorizationError } from '@/lib/types/errors';

const urls = () => m.request.mock.calls.map((c) => String(c[0]));

beforeEach(() => {
    m.request.mockReset();
    m.user.mockReset();
    m.user.mockResolvedValue({ id: 'user-1' });
    m.request.mockImplementation((url: string) => {
        if (url.includes('/positions')) return Promise.resolve({ items: [], total: 0, page: 1, page_size: 200 });
        return Promise.resolve({});
    });
});

describe('refreshPortfolioQuotes', () => {
    it('sin sesión no pide nada al backend', async () => {
        m.user.mockImplementation(() => Promise.reject(new AuthorizationError('no session')));
        await expect(refreshPortfolioQuotes('user-1')).rejects.toBeInstanceOf(AuthorizationError);
        expect(m.request).not.toHaveBeenCalled();
    });

    it('rechaza la cartera de otro usuario antes de refrescar cotizaciones', async () => {
        await expect(refreshPortfolioQuotes('otro-usuario')).rejects.toThrow('Cannot access another user portfolio');
        expect(m.request).not.toHaveBeenCalled();
    });

    it('lanza el refresh acotado (POST, 55 s) ANTES de releer la cartera, e invalida la caché del usuario', async () => {
        const invalidate = vi.spyOn(requestCache, 'invalidate');
        await refreshPortfolioQuotes('user-1');
        const calls = m.request.mock.calls;
        expect(calls[0][0]).toBe('/api/portfolio/refresh-quotes');
        expect(calls[0][1]).toEqual({ method: 'POST', timeoutMs: 55_000 });
        expect(urls().filter((u) => u === '/api/portfolio/refresh-quotes')).toHaveLength(1);
        // La relectura ocurre después del POST (no sirve la caché de 15 s anterior).
        expect(urls().slice(1).some((u) => u.includes('/api/portfolio/positions'))).toBe(true);
        for (const suffix of ['positions', 'summary', 'transactions', 'scores', 'tearsheet', 'dividends']) {
            expect(invalidate).toHaveBeenCalledWith(`portfolio:user-1:${suffix}`);
        }
        expect(invalidate).not.toHaveBeenCalledWith(expect.stringContaining('other'));
    });

    it('devuelve summary y scores de la cartera releída', async () => {
        const result = await refreshPortfolioQuotes('user-1');
        expect(result).toHaveProperty('summary');
        expect(result).toHaveProperty('scores');
        expect(result.summary.holdings).toEqual([]);
    });

    it('si el POST falla propaga el error sin releer la cartera (el botón cae a su fallback)', async () => {
        m.request.mockImplementation(() => Promise.reject(new Error('timeout proveedor')));
        await expect(refreshPortfolioQuotes('user-1')).rejects.toThrow('timeout proveedor');
        expect(m.request).toHaveBeenCalledTimes(1);
    });
    it('la cartera releída marca suspensión de valoración, coste sin verificar y nulos sin inventar valores', async () => {
        const base = { analysis: null, native_currency: 'USD', base_currency: 'EUR', quantity: 1 };
        const items = [
            { ...base, ticker: 'HELD', market_price: 10, market_value_base: 10, cost_basis_base: 5, unrealized_pnl_base: 5, average_cost: 5, valuation_hold: { reason: 'split', effective_date: '2026-11-01' } },
            { ...base, ticker: 'COST', market_price: 10, market_value_base: 10, cost_basis_base: 5, unrealized_pnl_base: 5, average_cost: null, cost_reconciliation: { status: 'review', message: '' } },
            { ...base, ticker: 'NULLS', market_price: null, market_value_base: null, cost_basis_base: null, unrealized_pnl_base: null, average_cost: 2, quote_missing: true },
        ];
        m.request.mockImplementation((url: string) => {
            if (url.includes('/positions')) return Promise.resolve({ items, total: 3, page: 1, page_size: 200 });
            return Promise.resolve({});
        });
        const { summary } = await refreshPortfolioQuotes('user-1');
        const by = Object.fromEntries(summary.holdings.map((h) => [h.symbol, h]));
        expect(by.HELD.currentPrice).toBeNull();
        expect(by.HELD.fxMissing).toBe(true);
        expect(by.HELD.valuationHold).toEqual({ reason: 'split', effectiveDate: '2026-11-01' });
        expect(by.COST.costReviewMessage).toBe('Divisa del coste de IBKR sin verificar.');
        expect(by.COST.avgPrice).toBe(0);
        expect(by.NULLS.value).toBe(0);
        expect(by.NULLS.valueMissing).toBe(true);
        expect(by.NULLS.quoteMissing).toBe(true);
        expect(by.NULLS.gainPercent).toBe(0);
    });
});

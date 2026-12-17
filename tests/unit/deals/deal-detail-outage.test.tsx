import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ auth: vi.fn(), request: vi.fn(), notFound: vi.fn(() => { throw new Error('NOT_FOUND'); }) }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: 'es' }) }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ notFound: mocks.notFound }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.auth }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.request }));

import DealPage from '@/app/(root)/deals/[id]/page';
import { AppError, AuthenticationError, ExternalAPIError } from '@/lib/types/errors';

const page = (id = '42') => DealPage({ params: Promise.resolve({ id }) });
async function documentForPage() {
    const { prelude } = await prerender(await page());
    return new DOMParser().parseFromString(await new Response(prelude).text(), 'text/html');
}

beforeEach(() => {
    mocks.auth.mockReset().mockResolvedValue({ id: 'fixture' });
    mocks.request.mockReset();
    mocks.notFound.mockClear();
});

describe('/deals/[id] keeps product gates and temporary read failures separate', () => {
    it.each(['deal_not_found', 'public_deals_disabled'])('preserves the real 404: %s', async (reason) => {
        mocks.request.mockRejectedValueOnce(new AppError(reason, 'RESEARCH_API_ERROR', 404));
        await expect(page()).rejects.toThrow('NOT_FOUND');
        expect(mocks.request).toHaveBeenCalledTimes(1);
    });

    it.each([
        new AppError('Too Many Requests', 'RESEARCH_API_ERROR', 429),
        new AppError('deal_not_found', 'RESEARCH_API_ERROR', 503),
        new AppError('Not Found', 'RESEARCH_API_ERROR', 404),
        new ExternalAPIError('synthetic transport failure', 'research'),
    ])('offers a deliberate same-detail retry rather than a false 404: %s', async (error) => {
        mocks.request.mockRejectedValueOnce(error);
        const doc = await documentForPage();
        expect(doc.querySelector('[role="status"]')?.textContent).toContain('no está disponible ahora mismo');
        expect(doc.querySelector('a[href="/deals/42"]')?.textContent?.trim()).toBe('Reintentar');
        expect(doc.querySelector('a[href="/deals"]')).not.toBeNull();
        expect(mocks.notFound).not.toHaveBeenCalled();
        expect(mocks.request).toHaveBeenCalledTimes(1);
    });

    it('retries a truncated detail payload instead of throwing or calling it a 404', async () => {
        mocks.request.mockResolvedValueOnce({ id: 42, target_name: 'Fixture', status: 'anunciado' });
        const doc = await documentForPage();
        expect(doc.querySelector('[role="status"]')?.textContent).toContain('no está disponible ahora mismo');
        expect(doc.querySelector('a[href="/deals/42"]')?.textContent?.trim()).toBe('Reintentar');
        expect(mocks.notFound).not.toHaveBeenCalled();
    });

    const complete = {
        id: 42, target_name: 'Fixture', target_ticker: null, buyer_name: null, buyer_ticker: null,
        cash_price: 25, currency: 'USD', announced_on: '2026-12-14', outside_date: null,
        expected_close_text: null, estimated_close_on: null, estimated_close_is_estimate: false,
        pre_announcement_price: null, pre_announcement_source: null, status: 'anunciado',
        completeness: 'completo', missing: [], conditions: [], sources: [], current_price: null,
        math: {
            spread_gross_pct: null, spread_annualized_pct: null, days_to_estimated_close: null,
            gain_per_share: null, gain_per_1000: null, loss_if_broken_pct: null,
            loss_per_1000: null, implied_probability_pct: null,
        },
    };

    it('renders valid detail with explicit missing prices and metrics', async () => {
        mocks.request.mockResolvedValueOnce(complete);
        const doc = await documentForPage();
        expect(doc.querySelector('h1')?.textContent).toContain('Fixture');
        expect(doc.querySelector('[role="status"]')).toBeNull();
        expect(mocks.notFound).not.toHaveBeenCalled();
    });

    it.each([
        { ...complete, id: 43 },
        { ...complete, status: 'unknown' },
        { ...complete, math: { ...complete.math, loss_per_1000: '25' } },
    ])('does not render facts from a mismatched or malformed response', async (payload) => {
        mocks.request.mockResolvedValueOnce(payload);
        const doc = await documentForPage();
        expect(doc.querySelector('[role="status"]')).not.toBeNull();
        expect(doc.querySelector('h1')?.textContent).not.toContain('Fixture');
        expect(mocks.notFound).not.toHaveBeenCalled();
    });

    it('session failure is not a product state and never makes the data read', async () => {
        const error = new AuthenticationError();
        mocks.auth.mockRejectedValueOnce(error);
        await expect(page()).rejects.toBe(error);
        expect(mocks.request).not.toHaveBeenCalled();
    });
});

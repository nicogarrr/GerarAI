import { prerender } from 'react-dom/static';
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ picks: vi.fn(), strategies: vi.fn(), watchlist: vi.fn() }));
vi.mock('@/lib/actions/proPicks.actions', () => ({
    generateEnhancedProPicksWithRun: mocks.picks,
    getAvailableStrategies: mocks.strategies,
}));
vi.mock('@/lib/actions/watchlist.actions', () => ({ getWatchlistState: mocks.watchlist }));
vi.mock('@/components/proPicks/ProPicksTabs', () => ({ default: () => null }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: 'es' }) }), headers: async () => new Headers() }));

import ProPicksPage from '@/app/(root)/propicks/page';
import { AppError } from '@/lib/types/errors';

async function retryHref(searchParams: Record<string, string | string[]>) {
    const element = await ProPicksPage({ searchParams: Promise.resolve(searchParams) });
    const { prelude } = await prerender(element);
    const doc = new DOMParser().parseFromString(await new Response(prelude).text(), 'text/html');
    return Array.from(doc.querySelectorAll('a')).find((link) => link.textContent?.trim() === 'Reintentar')?.getAttribute('href');
}

beforeEach(() => {
    mocks.picks.mockReset().mockRejectedValue(new AppError('offline', 'RESEARCH_API_ERROR', 503));
    mocks.strategies.mockReset().mockResolvedValue([]);
    mocks.watchlist.mockReset().mockResolvedValue({ items: [] });
});

it.each([
    [{ tab: 'estrategia', strategy: 'value', unknown: 'drop' }, '/propicks?tab=estrategia&strategy=value'],
    [{ strategy: 'momentum' }, '/propicks?strategy=momentum'],
    [{ tab: 'backtest' }, '/propicks?tab=backtest'],
    [{ tab: 'picks', strategy: 'value' }, '/propicks?tab=picks'],
    [{ tab: 'paper', ticker: 'BRK.B' }, '/propicks?tab=paper&ticker=BRK.B'],
    [{ tab: 'paper', ticker: ['AAA', 'BBB'], strategy: ['value', 'momentum'] }, '/propicks?tab=paper&ticker=AAA&ticker=BBB'],
    [{ tab: ['picks', 'backtest'], strategy: 'value', unrelated: 'secret-fixture' }, '/propicks'],
    [{ tab: 'estrategia', strategy: 'not-in-catalog' }, '/propicks?tab=estrategia'],
] as Array<[Record<string, string | string[]>, string]>)('keeps the supported read-only destination of a failed view, %o', async (query, href) => {
    await expect(retryHref(query)).resolves.toBe(href);
});


it('DCA directo no aplaza el radar por lecturas de otras vistas', async () => {
    await expect(retryHref({ tab: 'oportunidades', dcaQ: 'A&B', dcaPage: '2' })).resolves.toBeUndefined();
    expect(mocks.picks).not.toHaveBeenCalled();
    expect(mocks.strategies).not.toHaveBeenCalled();
    expect(mocks.watchlist).not.toHaveBeenCalled();
});

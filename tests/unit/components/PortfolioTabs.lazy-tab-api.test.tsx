import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { PortfolioSummary } from '@/lib/actions/portfolio.actions';

const nav = vi.hoisted(() => ({ params: new URLSearchParams() }));
vi.mock('next/navigation', () => ({
    useSearchParams: () => nav.params,
    usePathname: () => '/portfolio',
    useRouter: () => ({ refresh: vi.fn(), push: vi.fn(), replace: vi.fn() }),
}));
vi.mock('@/components/portfolio/PortfolioDividends', () => ({
    default: () => <div data-testid="dividends-loaded">Dividendos cargados</div>,
}));
vi.mock('@/components/portfolio/PortfolioAtAGlance', () => ({
    default: () => <div>Vistazo</div>,
    PortfolioNetWorth: () => <div>Patrimonio</div>,
}));
vi.mock('@/components/portfolio/PortfolioDailyDecision', () => ({ default: () => null }));
vi.mock('@/components/portfolio/PortfolioSummary', () => ({ default: () => null }));
vi.mock('@/components/portfolio/PortfolioAllocation', () => ({ default: () => null }));
vi.mock('@/components/portfolio/PortfolioDataNotice', () => ({
    default: () => null,
    cashFreshness: () => ({}),
}));
vi.mock('@/components/portfolio/CashBalanceDialog', () => ({ default: () => null }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/PortfolioReportButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/RefreshPortfolioButton', () => ({ default: () => null }));

import PortfolioTabs from '@/components/portfolio/PortfolioTabs';

const summary: PortfolioSummary = {
    totalValue: 1000,
    equityValue: 1000,
    totalCost: 900,
    totalGain: 100,
    totalGainPercent: 11.1,
    baseCurrency: 'EUR',
    holdings: [],
    cash: 0,
    fxRates: [],
    missingFx: [],
    valuationHold: [],
    status: 'ok',
    valuedAt: '2026-12-20T12:00:00Z',
};

describe('PortfolioTabs lazy /api/portfolio/tab', () => {
    beforeEach(() => {
        nav.params = new URLSearchParams();
        window.history.replaceState(null, '', '/portfolio');
    });
    afterEach(() => {
        vi.unstubAllGlobals();
        vi.restoreAllMocks();
    });

    it('fetches /api/portfolio/tab?tab=dividendos once and caches it on revisit', async () => {
        const fetchMock = vi.fn<typeof fetch>(() => Promise.resolve(
            Response.json({
                tab: 'dividendos',
                streams: { dividends: { value: { rows: [], totals: {} }, error: null } },
            }),
        ));
        vi.stubGlobal('fetch', fetchMock);

        render(
            <PortfolioTabs
                summary={summary}
                scores={Promise.resolve({ value: { quality: null, growth: null, value: null, dividend: null, cagr3y: null }, error: null })}
                tearsheet={Promise.resolve({ value: null, error: null })}
                userId="u1"
            />,
        );

        expect(fetchMock).not.toHaveBeenCalled();

        const dividendsTab = screen.getByRole('tab', { name: 'Dividendos' });
        fireEvent.mouseDown(dividendsTab, { button: 0 });
        fireEvent.click(dividendsTab);

        await screen.findByTestId('dividends-loaded');
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/portfolio/tab?tab=dividendos');

        const summaryTab = screen.getByRole('tab', { name: 'Resumen' });
        fireEvent.mouseDown(summaryTab, { button: 0 });
        fireEvent.click(summaryTab);

        fireEvent.mouseDown(dividendsTab, { button: 0 });
        fireEvent.click(dividendsTab);
        await screen.findByTestId('dividends-loaded');
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });
});

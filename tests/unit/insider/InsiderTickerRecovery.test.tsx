import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    signals: vi.fn(), filings: vi.fn(), more: vi.fn(), push: vi.fn(), refresh: vi.fn(), locale: 'es',
}));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: api.locale }) }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: api.push, refresh: api.refresh }) }));
vi.mock('@/lib/actions/insider.actions', () => ({
    getInsiderSignals: api.signals, getInsiderFilings: api.filings, loadMoreInsiderFilings: api.more,
}));
vi.mock('@/lib/actions/finnhub.actions', () => ({ searchStocksWithStatus: vi.fn() }));
vi.mock('@/components/insider/PoliticiansListSection', () => ({ loadPoliticiansSection: vi.fn() }));
vi.mock('@/components/system/BackendOffline', () => ({ default: ({ retryHref }: { retryHref: string }) => <a href={retryHref}>Offline</a> }));

import InsiderPage from '@/app/(root)/insider/page';
import { LocaleProvider } from '@/lib/i18n/client';
import { AuthenticationError, AuthorizationError, ExternalAPIError, NotFoundError } from '@/lib/types/errors';

const offline = new ExternalAPIError('timeout', 'research');
const signals = (ticker: string) => ({
    ticker, status: 'ok', buy_count: 1,
    signals: [{ signal: 'big_buy', insider: 'Test Buyer', date: '2026-10-02', value: 2_000_000 }],
});
const filings = (ticker: string, count = 1, total = count, offset = 0) => ({
    ticker, status: 'ok', count, total,
    filings: Array.from({ length: count }, (_, i) => ({
        accession_number: ticker + (offset + i), form: '4', is_amendment: false,
        filing_date: '2026-10-01', source_url: 'https://www.sec.gov/test/' + ticker + (offset + i),
        transactions: [{ insider: ticker + ' Person ' + (offset + i), code: 'P', shares: 10, price: 2, value: 20 }],
    })),
});

async function page(ticker = ' aapl ', locale: 'es' | 'en' = 'es') {
    api.locale = locale;
    const view = await InsiderPage({ searchParams: Promise.resolve({ ticker, lado: 'buy', dias: '30' }) });
    return <LocaleProvider locale={locale}>{view}</LocaleProvider>;
}

beforeEach(() => {
    vi.resetAllMocks();
    api.signals.mockImplementation(async (ticker: string) => signals(ticker));
    api.filings.mockImplementation(async (ticker: string) => filings(ticker));
});

describe('/insider?ticker: cada lectura conserva su alcance', () => {
    it.each([offline, new NotFoundError()])('mantiene los Form 4 y permite reintentar si fallan las señales: %s', async (error) => {
        api.signals.mockRejectedValueOnce(error);
        const view = render(await page());
        expect(screen.getByText('AAPL Person 0')).toBeVisible();
        expect(screen.getByRole('link', { name: /Ver filing SEC/ })).toHaveAttribute('href', 'https://www.sec.gov/test/AAPL0');
        expect(screen.getByRole('alert')).toHaveTextContent('No se pudieron cargar las señales de AAPL');
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(api.refresh).toHaveBeenCalledOnce();
        expect(api.push).not.toHaveBeenCalled();
        view.rerender(await page());
        expect(screen.getByText('Test Buyer')).toBeVisible();
        expect(screen.getAllByText('AAPL Person 0')).toHaveLength(1);
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it.each([offline, new NotFoundError()])('conserva las señales sin convertir un histórico ilegible en cero: %s', async (error) => {
        api.filings.mockRejectedValueOnce(error);
        render(await page('META', 'en'));
        expect(screen.getByText('Test Buyer')).toBeVisible();
        expect(screen.getByRole('alert')).toHaveTextContent(/filings/i);
        expect(screen.queryByText(/\b0 filings/)).toBeNull();
        expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled();
    });

    it('mantiene el reintento completo con los filtros si ambos servicios están caídos', async () => {
        api.signals.mockRejectedValueOnce(offline);
        api.filings.mockRejectedValueOnce(offline);
        render(await page());
        expect(screen.getByRole('link', { name: 'Offline' })).toHaveAttribute('href', '/insider?ticker=AAPL&lado=buy&dias=30');
    });

    it.each([new AuthenticationError(), new AuthorizationError(), new Error('unexpected')])('no oculta excepciones tras un fallo de la otra fuente: %s', async (error) => {
        api.signals.mockRejectedValueOnce(offline);
        api.filings.mockRejectedValueOnce(error);
        await expect(page()).rejects.toBe(error);
    });

    it('al cambiar de empresa no mezcla páginas ni respuestas tardías del ticker anterior', async () => {
        const late = Promise.withResolvers<ReturnType<typeof filings>>();
        api.filings.mockImplementation(async (ticker: string) => filings(ticker, 20, 21));
        api.more.mockReturnValueOnce(late.promise).mockResolvedValueOnce(filings('META', 1, 21, 20));
        const view = render(await page());
        const next = () => screen.getByRole('button', { name: /Página siguiente/ });
        fireEvent.click(next());
        expect(api.more).toHaveBeenCalledWith('AAPL', 20);
        view.rerender(await page('META'));
        await act(async () => late.resolve(filings('AAPL', 1, 21, 20)));
        expect(screen.getByRole('combobox')).toHaveValue('META');
        expect(screen.queryByText(/AAPL Person/)).toBeNull();
        expect(screen.getByText('META Person 0')).toBeVisible();
        fireEvent.click(next());
        expect(await screen.findByText('META Person 20')).toBeVisible();
        expect(api.more).toHaveBeenLastCalledWith('META', 20);
    });
});

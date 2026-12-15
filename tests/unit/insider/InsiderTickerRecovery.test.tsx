import { act, fireEvent, render, screen } from '@testing-library/react';
import { Children, isValidElement, type ReactElement, type ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
    signals: vi.fn(), filings: vi.fn(), more: vi.fn(), push: vi.fn(), refresh: vi.fn(), locale: 'es',
}));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: api.locale }) }), headers: async () => new Headers() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));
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

type TickerStreamProps = { retryHref: string; ticker: string };
type TickerStreamNode = ReactElement<TickerStreamProps, (props: TickerStreamProps) => Promise<ReactNode>>;

function findTickerStream(node: ReactNode): TickerStreamNode | null {
    if (!isValidElement<{ children?: ReactNode }>(node)) return null;
    if (typeof node.type === 'function' && node.type.name === 'TickerSignalsStream') return node as TickerStreamNode;
    for (const child of Children.toArray(node.props.children)) {
        const found = findTickerStream(child);
        if (found) return found;
    }
    return null;
}

async function page(ticker = ' aapl ', locale: 'es' | 'en' = 'es') {
    api.locale = locale;
    // React Testing Library is a client renderer; Next executes this child
    // on the server inside Suspense. Resolve that real server subtree first.
    const shell = await InsiderPage({ searchParams: Promise.resolve({ ticker, lado: 'buy', dias: '30' }) });
    const stream = findTickerStream(shell);
    if (!stream) throw new Error('Missing ticker stream');
    const view = await stream.type(stream.props);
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

    it.each(['success', 'failure'] as const)('no mezcla una respuesta %s con la primera página revisada del mismo emisor', async (result) => {
        const late = Promise.withResolvers<ReturnType<typeof filings>>();
        api.filings.mockImplementationOnce(async () => filings('AAPL', 20, 21));
        api.more.mockReturnValueOnce(late.promise);
        const view = render(await page());
        fireEvent.click(screen.getByRole('button', { name: /Página siguiente/ }));
        expect(api.more).toHaveBeenCalledWith('AAPL', 20);
        const newer = filings('AAPL', 20, 22, -1);  // Se añadió un filing al inicio.
        api.filings.mockResolvedValueOnce(newer);
        view.rerender(await page());
        await act(async () => {
            if (result === 'success') late.resolve(filings('AAPL', 1, 21, 20));
            else late.reject(new Error('fetch failed'));
        });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByText('Página 1 de 2')).toBeInTheDocument();
        expect(screen.getByText('AAPL Person -1')).toBeVisible();
        expect(screen.queryByText('AAPL Person 20')).not.toBeInTheDocument();
        api.more.mockResolvedValueOnce(filings('AAPL', 2, 22, 19));
        fireEvent.click(screen.getByRole('button', { name: /Página siguiente/ }));
        expect(await screen.findByText('AAPL Person 19')).toBeVisible();
        expect(screen.getAllByText('AAPL Person 20')).toHaveLength(1);
        expect(api.more).toHaveBeenLastCalledWith('AAPL', 20);
    });

    it('mantiene texto y foco si la lectura de reintento cambia la primera página mientras se escribe', async () => {
        api.signals.mockRejectedValueOnce(offline);
        api.filings.mockResolvedValueOnce(filings('AAPL', 20, 21));
        const view = render(await page());
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(api.refresh).toHaveBeenCalledOnce();
        const search = screen.getByRole('combobox');
        search.focus();
        fireEvent.change(search, { target: { value: ' MSF' } });
        expect(search).toHaveFocus();

        const fresh = filings('AAPL', 20, 21);
        fresh.filings.reverse();  // Mismo total, orden de offsets distinto.
        api.filings.mockResolvedValueOnce(fresh);
        view.rerender(await page());

        expect(screen.getByRole('combobox')).toBe(search);
        expect(search).toHaveValue(' MSF');
        expect(search).toHaveFocus();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(api.push).not.toHaveBeenCalled();
    });
});

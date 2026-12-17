import { Suspense } from 'react';
import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CompanyHeaderQuote } from '@/components/research/CompanyHeaderQuote';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { LocaleProvider } from '@/lib/i18n/client';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

vi.mock('@/components/research/CompanyTechnicalWorkspace', () => ({ CompanyTechnicalWorkspace: () => null }));

const msft = { ticker: 'MSFT', currency: 'USD', exchange: 'NASDAQ', history: [] } as unknown as CompanyMarketSnapshot;
const aapl = { ticker: 'AAPL', currency: 'USD', exchange: 'NASDAQ', history: [] } as unknown as CompanyMarketSnapshot;

function quote(fields: Partial<ExtendedQuote>): ExtendedQuote {
    return {
        ticker: 'MSFT', listing_symbol: 'MSFT', status: 'available', currency: 'USD', source: 'fixture',
        session: 'post', price_session: 'post', trading_date: '2026-12-14',
        timestamp: Date.parse('2026-12-14T22:08:00Z') / 1000,
        fetched_at: Math.floor(Date.now() / 1000),
        price: 428.82, change: 0.63, change_percent: 0.15,
        regular_close: 428.19, regular_close_date: '2026-12-14',
        previous_close: 439.91, previous_close_date: '2026-12-11',
        ...fields,
    };
}

function tree(snapshot: CompanyMarketSnapshot, initialQuote: Promise<ExtendedQuote | null>) {
    return (
        <Suspense fallback="loading">
            <LocaleProvider locale="es">
                <CompanyHeaderQuote snapshot={snapshot} initialQuote={initialQuote} compact />
            </LocaleProvider>
        </Suspense>
    );
}

beforeEach(() => {
    // El sondeo de cliente nunca resuelve: lo que se pinta es la semilla.
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(() => {})));
});
afterEach(() => vi.unstubAllGlobals());

it('al navegar a otra ficha sin remontar no pinta el precio ni la variación del ticker anterior', async () => {
    const fetchedAt = Math.floor(Date.now() / 1000);
    let view!: ReturnType<typeof render>;
    await act(async () => { view = render(tree(msft, Promise.resolve(quote({ fetched_at: fetchedAt })))); });
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('428,82');
    expect(screen.getByTestId('company-header-quote-status')).toHaveTextContent('+0,63');

    const next = quote({
        ticker: 'AAPL', listing_symbol: 'AAPL', fetched_at: fetchedAt + 120,
        session: 'regular', price_session: 'regular',
        timestamp: Date.parse('2026-12-14T20:00:00Z') / 1000,
        price: 200, change: -2, change_percent: -0.99,
        regular_close: null, regular_close_date: null,
        previous_close: 202, previous_close_date: '2026-12-11',
    });
    await act(async () => { view.rerender(tree(aapl, Promise.resolve(next))); });
    const block = screen.getByTestId('company-header-price-block');
    expect(block).toHaveTextContent('200,00');
    expect(block).not.toHaveTextContent('428,82');
    const status = screen.getByTestId('company-header-quote-status');
    expect(status).toHaveTextContent('-2,00');
    expect(status).not.toHaveTextContent('+0,63');
});

it('al cambiar de pestaña adopta la semilla de servidor más fresca del mismo ticker', async () => {
    const fetchedAt = Math.floor(Date.now() / 1000);
    let view!: ReturnType<typeof render>;
    await act(async () => { view = render(tree(msft, Promise.resolve(quote({ fetched_at: fetchedAt })))); });
    expect(screen.getByTestId('company-header-quote-status')).toHaveTextContent('+0,63');

    const fresher = quote({
        fetched_at: fetchedAt + 120,
        timestamp: Date.parse('2026-12-14T23:08:00Z') / 1000,
        price: 430, change: 1.81, change_percent: 0.42,
    });
    await act(async () => { view.rerender(tree(msft, Promise.resolve(fresher))); });
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('430,00');
    const status = screen.getByTestId('company-header-quote-status');
    expect(status).toHaveTextContent('+1,81');
    expect(status).not.toHaveTextContent('+0,63');
});

it('sin semilla para el nuevo ticker no conserva la variación anterior mientras carga', async () => {
    const fetchedAt = Math.floor(Date.now() / 1000);
    let view!: ReturnType<typeof render>;
    await act(async () => { view = render(tree(msft, Promise.resolve(quote({ fetched_at: fetchedAt })))); });
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('428,82');

    await act(async () => { view.rerender(tree(aapl, Promise.resolve(null))); });
    const block = screen.getByTestId('company-header-price-block');
    expect(block).not.toHaveTextContent('428,82');
    expect(screen.getByTestId('company-header-quote-status')).not.toHaveTextContent('+0,63');
});

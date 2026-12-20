import { Suspense } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

vi.mock('@/lib/i18n/client', async () => {
    const { createFormatters } = await import('@/lib/format');
    const fmt = createFormatters('es');
    const t = (key: string) => key;
    return { useFormat: () => fmt, useLocale: () => 'es', useT: () => t };
});
vi.mock('@/components/research/CompanyTechnicalWorkspace', () => ({ CompanyTechnicalWorkspace: () => <div data-testid="chart" /> }));
import { CompanyHeaderQuote } from '@/components/research/CompanyHeaderQuote';

const snapshot = { ticker: 'MSFT', currency: 'USD', exchange: 'NASDAQ', history: [] } as unknown as CompanyMarketSnapshot;
const live = {
    ticker: 'MSFT', fetched_at: 1788966000, source: 'fixture', status: 'available', price: 336.56, currency: 'USD', timestamp: 1788966000,
    price_session: 'regular', session: 'regular', listing_symbol: 'MSFT', trading_date: '2026-09-09',
    previous_close: 334.22, previous_close_date: '2026-09-08', change: 2.34, change_percent: 0.7,
} as ExtendedQuote;
let resolve: (value: Response) => void;
let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
    fetchMock = vi.fn(() => new Promise<Response>(r => { resolve = r; }));
    vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });
async function respond(value: unknown, status = 200) {
    await act(async () => { resolve(new Response(JSON.stringify(value), { status })); });
}

it('reserves price and variation rows while loading and when a quote arrives', async () => {
    render(<CompanyHeaderQuote snapshot={snapshot} compact />);
    const price = screen.getByTestId('company-header-price-block');
    expect(price.querySelector('[aria-busy="true"]')).toHaveClass('min-h-10', 'sm:min-h-12');
    expect(price.querySelector('[aria-hidden="true"]')).toHaveClass('block', 'h-10', 'sm:h-12');
    expect(screen.getByTestId('company-header-quote-status')).toHaveClass('flow-root', 'min-h-17', 'sm:min-h-9');
    expect(screen.queryByText(/0,70/)).not.toBeInTheDocument();
    await respond(live);
    expect(price).toHaveTextContent('336,56');
    expect(price).toHaveTextContent('+0,70');
    expect(price.querySelector('[aria-busy]')).not.toBeInTheDocument();
    expect(screen.queryByTestId('chart')).not.toBeInTheDocument();
});

it.each([
    ['negative', { price: 331.88, change: -2.34, change_percent: -0.7 }, '-0,70'],
    ['flat', { previous_close: 336.56, change: 0, change_percent: 0 }, '336,56'],
    ['closed', { session: 'cerrado', price: 331.88, change: -2.34, change_percent: -0.7,
        close_change_percent: -0.7, close_change: -2.34, close_change_date: '2026-09-09', close_change_previous_date: '2026-09-08' }, '-0,70'],
])('keeps the same reserved status slot for %s quotes', async (_name, overrides, text) => {
    render(<CompanyHeaderQuote snapshot={snapshot} compact />);
    await respond({ ...live, ...overrides });
    expect(screen.getByTestId('company-header-quote-status')).toHaveClass('flow-root', 'min-h-17', 'sm:min-h-9');
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent(text);
});

it('keeps the MSFT print and its clock, not a daily change dated a session earlier', async () => {
    render(<CompanyHeaderQuote snapshot={snapshot} compact />);
    await respond({ ...live, session: 'cerrado', trading_date: '2026-09-08',
        close_change: -2.34, close_change_percent: -0.7, close_change_date: '2026-09-08', close_change_previous_date: '2026-09-07' });
    const block = screen.getByTestId('company-header-price-block');
    expect(block).toHaveTextContent('336,56');
    expect(block).toHaveTextContent('17:00');
    expect(screen.queryByTestId('close-change')).not.toBeInTheDocument();
    expect(screen.getByTestId('company-header-quote-status')).toBeEmptyDOMElement();
});

it.each([
    ['MSFT', 'NASDAQ', 'USD', 'MSFT', '2026-09-08', true],
    ['MSFT', 'NASDAQ', 'USD', 'MSFT', '2026-09-09', false],
    ['SAN', 'BME', 'EUR', 'SAN.MC', '2026-09-09', true],
    ['SAN', 'BME', 'EUR', 'SAN.MC', '2026-09-08', false],
] as const)('checks the %s listing day across midnight (%#)', async (ticker, exchange, currency, listing_symbol, day, matches) => {
    // Synthetic date boundary, not exchange hours: 18:30 in New York, 00:30 the next day in Madrid.
    const timestamp = Date.parse('2026-09-08T22:30:00Z') / 1000;
    render(<CompanyHeaderQuote snapshot={{ ...snapshot, ticker, exchange, currency }} />);
    await respond({ ...live, ticker, listing_symbol, currency, timestamp, fetched_at: timestamp, session: 'cerrado',
        trading_date: day, previous_close_date: '2026-09-04', close_change: 2.34, close_change_percent: 0.7, close_change_date: day, close_change_previous_date: '2026-09-04' });
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('336,56');
    if (matches) expect(screen.getByTestId('close-change')).toHaveTextContent('+0,70');
    else expect(screen.getByTestId('company-header-quote-status')).toBeEmptyDOMElement();
});

it('paints chart OHLC already in the snapshot while the live quote still loads', async () => {
    render(<CompanyHeaderQuote snapshot={{ ...snapshot, history: [
        { date: '2026-09-07', open: 329, high: 332, low: 328, close: 330, volume: null },
        { date: '2026-09-08', open: 331, high: 336, low: 330, close: 335, volume: null },
    ] }} />);
    // Sin responder la cotización: el precio sigue en skeleton, pero la
    // tira OHLC de la última vela (ya en el snapshot) se pinta fechada.
    const strip = screen.getByTestId('company-metric-strip');
    for (const value of ['331', '336', '330']) expect(strip).toHaveTextContent(value);
    expect(screen.getByTestId('company-header-metrics-session')).toHaveTextContent('research.headerQuote.metricsChart');
    expect(screen.getByTestId('company-header-price-block').querySelector('[aria-busy="true"]')).not.toBeNull();
    await respond(live);
});

it('full view keeps real metrics and the chart outside the reserved price block', async () => {
    render(<CompanyHeaderQuote snapshot={snapshot} />);
    await respond({ ...live, metrics_timestamp: live.timestamp, metrics_session: 'regular', open: 330, high: 340, low: 329,
        previous_close: 334.22, previous_close_timestamp: live.timestamp! - 86400 });
    // Antes: scripts/company-metric-grid.test.ts (clases del grid en el
    // fuente). Aquí se comprueba lo visible: las cuatro métricas OHLC.
    const strip = screen.getByTestId('company-metric-strip');
    for (const value of ['330', '340', '329', '334,22']) expect(strip).toHaveTextContent(value);
    expect(screen.getByTestId('chart')).toBeInTheDocument();
    expect(screen.getByTestId('company-header-price-block').querySelector('[data-testid="chart"]')).toBeNull();
});

it.each([['unavailable', { status: 'unavailable' }, 200], ['http error', {}, 503]])('shows honest %s in the reserved row', async (_name, value, status) => {
    render(<CompanyHeaderQuote snapshot={snapshot} compact />);
    await respond(value, status);
    expect(screen.getByTestId('company-header-quote-status')).toHaveTextContent('research.headerQuote.liveUnavailable');
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('N/D');
});

it('on a failed read uses a dated chart fallback without pretending it is live', async () => {
    fetchMock.mockRejectedValueOnce(new Error('offline'));
    render(<CompanyHeaderQuote snapshot={{ ...snapshot, history: [
        { date: '2026-09-07', close: 330, volume: null }, { date: '2026-09-08', close: 335, volume: null },
    ] }} />);
    await waitFor(() => expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('335'));
    expect(screen.getByTestId('company-header-quote-status')).toHaveTextContent('research.headerQuote.liveUnavailable');
    expect(screen.getByTestId('company-metric-strip')).toHaveTextContent('330');
});

it('an initial server quote uses the same slots and does not issue another initial fetch', async () => {
    // fetched_at fresco: una semilla vieja sí se refresca al montar (hora
    // de premercado antigua, ficha ASTS/BRK.B); la de SSR llega recién leída.
    const initialQuote = Promise.resolve({ ...live, fetched_at: Math.floor(Date.now() / 1000) });
    await act(async () => { render(<Suspense fallback="loading"><CompanyHeaderQuote snapshot={snapshot} initialQuote={initialQuote} compact /></Suspense>); });
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('336,56');
    expect(fetchMock).not.toHaveBeenCalled();
});

it('al reconectar conserva la última operación si la siguiente lectura viene atrasada', async () => {
    vi.useFakeTimers();
    const view = render(<CompanyHeaderQuote snapshot={snapshot} compact />);
    await respond(live);
    await act(async () => {
        vi.advanceTimersByTime(16_000);
        window.dispatchEvent(new Event('online'));
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await respond({ ...live, fetched_at: live.fetched_at + 16, timestamp: live.timestamp! - 60, price: 100 });
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('336,56');
    view.unmount();
});

it('unmount aborts a pending read and does not publish its late response', async () => {
    const view = render(<CompanyHeaderQuote snapshot={snapshot} compact />);
    const signal = fetchMock.mock.calls[0][1].signal as AbortSignal;
    view.unmount();
    expect(signal.aborted).toBe(true);
    await respond(live);
    expect(screen.queryByTestId('company-header-quote')).not.toBeInTheDocument();
});

it('polls only while visible at 20 seconds, preserves a dated quote after HTTP failure, and clears it on explicit unavailable', async () => {
    vi.useFakeTimers();
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
    try {
        const view = render(<CompanyHeaderQuote snapshot={snapshot} compact />);
        await respond(live);
        const price = screen.getByTestId('company-header-price-block');
        const datedPrice = price.textContent;
        expect(datedPrice).toContain('336,56');
        await act(async () => { vi.advanceTimersByTime(19_999); });
        expect(fetchMock).toHaveBeenCalledTimes(1);
        await act(async () => { vi.advanceTimersByTime(1); });
        expect(fetchMock).toHaveBeenCalledTimes(2);
        await respond({}, 503);
        expect(price.textContent).toBe(datedPrice);
        visibility.mockReturnValue('hidden');
        await act(async () => { vi.advanceTimersByTime(60_000); });
        expect(fetchMock).toHaveBeenCalledTimes(2);
        visibility.mockReturnValue('visible');
        await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
        expect(fetchMock).toHaveBeenCalledTimes(3);
        await respond({ ...live, status: 'unavailable', price: null, timestamp: null });
        expect(price).toHaveTextContent('N/D');
        expect(price).not.toHaveTextContent('336,56');
        view.unmount();
        await act(async () => { vi.advanceTimersByTime(1_800_000); });
        expect(fetchMock).toHaveBeenCalledTimes(3);
    } finally {
        visibility.mockRestore();
    }
});

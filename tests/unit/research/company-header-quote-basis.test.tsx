import { Suspense } from 'react';
import { act, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { CompanyHeaderQuote } from '@/components/research/CompanyHeaderQuote';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { LocaleProvider } from '@/lib/i18n/client';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

vi.mock('@/components/research/CompanyTechnicalWorkspace', () => ({ CompanyTechnicalWorkspace: () => null }));

const snapshot = { ticker: 'MSFT', currency: 'USD', exchange: 'NASDAQ', history: [] } as unknown as CompanyMarketSnapshot;
const post: ExtendedQuote = {
    ticker: 'MSFT', listing_symbol: 'MSFT', status: 'available', currency: 'USD', source: 'fixture',
    session: 'post', price_session: 'post', trading_date: '2026-12-14',
    timestamp: Date.parse('2026-12-14T22:08:00Z') / 1000, fetched_at: Date.parse('2026-12-14T22:08:03Z') / 1000,
    price: 428.82, change: 0.63, change_percent: 0.15,
    regular_close: 428.19, regular_close_date: '2026-12-14',
    previous_close: 439.91, previous_close_date: '2026-12-11',
};
const official = {
    close_change: -11.72, close_change_percent: -2.66,
    close_change_date: '2026-12-14', close_change_previous_date: '2026-12-11',
};

async function show(fields: Partial<ExtendedQuote>, locale: 'es' | 'en' = 'es', compact = false) {
    const initialQuote = Promise.resolve({ ...post, ...fields });
    await act(async () => {
        render(<Suspense fallback="loading"><LocaleProvider locale={locale}>
            <CompanyHeaderQuote snapshot={snapshot} initialQuote={initialQuote} compact={compact} />
        </LocaleProvider></Suspense>);
    });
    return screen.getByTestId('company-header-quote-status');
}

it.each([
    ['es', 'Post-cierre', '428,82', '+0,63 US$ · +0,15 %', 'vs cierre regular', '428,19 US$', '14 dic 2026', '439,91 US$', '11 dic 2026'],
    ['en', 'After hours', '428.82', '+$0.63 · +0.15%', 'vs regular close', '$428.19', '14 Dec 2026', '$439.91', '11 Dec 2026'],
] as const)('MSFT separates the two closing prices and dates (%s)', async (locale, title, price, delta, reference, basis, day, previous, priorDay) => {
    const status = await show({}, locale);
    const block = screen.getByTestId('company-header-price-block');
    for (const value of [title, price]) expect(block).toHaveTextContent(value);
    for (const value of [delta, reference, basis, day]) expect(status).toHaveTextContent(value);
    expect(status).not.toHaveTextContent(previous);
    const strip = screen.getByTestId('company-metric-strip');
    for (const value of [previous, priorDay]) expect(strip).toHaveTextContent(value);
});

it.each([
    ['post', 'cerrado', '2026-12-14T23:15:00Z', '2026-12-14', 'Último post-cierre'],
    ['pre', 'pre', '2026-12-15T12:00:00Z', '2026-12-15', 'Premercado'],
    ['overnight', 'cerrado', '2026-12-15T07:10:00Z', '2026-12-15', 'Negociación nocturna'],
    ['post', 'regular', '2026-12-14T22:00:00Z', '2026-12-14', 'Último post-cierre'],
] as const)('uses the %s print, not the current %s session, including after midnight', async (price_session, session, time, trading_date, label) => {
    const status = await show({ ...official, price_session, session, timestamp: Date.parse(time) / 1000, trading_date }, 'es', true);
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent(label);
    expect(status).toHaveTextContent('vs cierre regular');
    expect(status).toHaveTextContent('428,19 US$');
    expect(status).toHaveTextContent('14 dic 2026');
    expect(screen.queryByTestId('close-change')).not.toBeInTheDocument();
});

it.each([
    { regular_close: null }, { regular_close: 0 }, { regular_close: -1 }, { regular_close: NaN },
    { regular_close_date: null }, { regular_close_date: '2026-02-31' }, { regular_close_date: '2026-12-11' },
    { regular_close_timestamp: post.timestamp! + 1 }, { change: -11.72 }, { change_percent: 2.66 },
    { change: 0, change_percent: 0, price: 428.19 }, { change: null, change_percent: null },
])('no unverifiable extended delta, nor daily fallback: %j', async fields => {
    const status = await show({ ...official, ...fields, session: 'cerrado' });
    expect(screen.getByTestId('company-header-price-block')).toHaveTextContent('price' in fields ? '428,19' : '428,82');
    expect(status).toBeEmptyDOMElement();
});

it('regular hours use only the dated previous close, including negative moves', async () => {
    const status = await show({ session: 'regular', price_session: 'regular', price: 428.19, change: -11.72, change_percent: -2.66 }, 'es', true);
    for (const value of ['Cierre anterior', '439,91 US$', '11 dic 2026', '-11,72 US$', '-2,66 %']) expect(status).toHaveTextContent(value);
    expect(status).not.toHaveTextContent('vs cierre regular');
});

it('a regular price without a valid previous close cannot borrow the extended base', async () => {
    const status = await show({ session: 'regular', price_session: 'regular', previous_close: null });
    expect(status).toBeEmptyDOMElement();
});

it('keeps the dated daily DB change only for the corresponding regular close', async () => {
    const status = await show({ ...official, session: 'cerrado', price_session: 'regular', price: 428.19 });
    expect(status).toHaveTextContent('Cierre 14 dic 2026');
    expect(status).toHaveTextContent('-2,66 %');
    expect(status).not.toHaveTextContent('+0,15 %');
});

it.each([
    { timestamp: Date.parse('2026-12-15T16:00:00Z') / 1000, fetched_at: Date.parse('2026-12-15T16:00:03Z') / 1000 },
    { listing_symbol: 'MSFT.L' }, { currency: 'EUR' }, { close_change_percent: NaN }, { close_change: 11.72 },
    { close_change_date: '2026-12-11' }, { close_change_previous_date: '2026-12-14' }, { close_change_previous_date: '2026-02-31' },
])('suppresses unrelated or contradictory daily closes: %j', async fields => {
    const status = await show({ ...official, session: 'cerrado', price_session: 'regular', price: 428.19, ...fields });
    expect(status).toBeEmptyDOMElement();
});

it('a malformed previous close cannot contaminate the strip or hide a valid post-market move', async () => {
    const status = await show({ previous_close: -439.91 });
    expect(status).toHaveTextContent('+0,15 %');
    expect(screen.getByTestId('company-metric-strip')).not.toHaveTextContent('439,91');
});

it('uses a timestamped regular reference and preserves a percent-only loss', async () => {
    const status = await show({ price_session: 'regular', session: 'regular', previous_close_date: null,
        previous_close_timestamp: Date.parse('2026-12-11T21:00:00Z') / 1000, change: null, change_percent: -2.52 });
    expect(status).toHaveTextContent('11 dic 2026');
    expect(status).toHaveTextContent('-2,52 %');
    expect(status).not.toHaveTextContent('-11,09');
});


it('a close from the daily series is not labeled as the previous market close', async () => {
    const pre = Promise.resolve({ ...post, session: 'pre', price_session: 'pre', trading_date: '2026-12-16',
        timestamp: Date.parse('2026-12-16T13:00:00Z') / 1000, previous_close: null, previous_close_date: null } satisfies ExtendedQuote);
    const history = [
        { date: '2026-12-11', open: 404, high: 406, low: 403, close: 405, volume: null },
        { date: '2026-12-14', open: 428, high: 431, low: 426, close: 429, volume: null },
    ];
    await act(async () => {
        render(<Suspense fallback="loading"><LocaleProvider locale="es">
            <CompanyHeaderQuote snapshot={{ ...snapshot, history }} initialQuote={pre} />
        </LocaleProvider></Suspense>);
    });
    expect(screen.getByTestId('company-metric-strip')).toHaveTextContent('Cierre previo de la serie diaria');
    expect(screen.getByTestId('company-metric-strip')).toHaveTextContent('11 dic 2026');
    expect(screen.getByTestId('company-header-metrics-session')).toHaveTextContent('la serie diaria llega hasta el 14 dic 2026');
});


it.each([
    ['es', 'Cierre anterior', '11 dic 2026'],
    ['en', 'Previous close', '11 Dec 2026'],
] as const)('date-only close never borrows the quote time (%s)', async (locale, label, date) => {
    await show({ previous_close_timestamp: null }, locale);
    const strip = screen.getByTestId('company-metric-strip');
    const row = Array.from(strip.querySelectorAll('dt')).find((node) => node.textContent === label)?.parentElement;
    expect(row).toBeDefined();
    expect(row).toHaveTextContent(date);
    expect(row).not.toHaveTextContent(/\b\d{1,2}:\d{2}\b/);
});

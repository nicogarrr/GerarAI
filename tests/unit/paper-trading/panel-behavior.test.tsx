import { horizonDefaults } from '@/lib/profile/horizon';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { ManualDemoPanel, type ManualDemoPanelProps, type RefreshResult } from '@/components/paper-trading/ManualDemoPanel';
import type { DemoPositionView, DemoStateView, HistoryPageResult, HistoryRow } from '@/components/paper-trading/submit';
import type { DemoValuation } from '@/lib/market/demo-valuation';
const refreshPage = vi.hoisted(() => vi.fn());
vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search), useRouter: () => ({ refresh: refreshPage }) }));
vi.mock('@/components/search/TickerSearchInput', () => ({
    TickerSearchInput: ({ onSelect }: { onSelect: (stock: { symbol: string; name: string }) => void }) =>
        <button type="button" onClick={() => onSelect({ symbol: 'MSFT', name: 'Microsoft' })}>MSFT</button>,
}));
const position: DemoPositionView = { instrumentKey: 'A:MSFT', name: 'Microsoft', kind: 'accion', currency: 'USD', quantity: 2, avgCost: 100, realizedPnl: 0, optionExpiry: null, optionBadge: null };
const account: DemoStateView = { cashEUR: 1000, cashUSD: 500, realizedEUR: 0, realizedUSD: 0, positions: [position], violations: [], notices: [] };
const valuation: DemoValuation = { rows: [{ ...position, status: 'valorada', price: 120, marketValue: 240, unrealizedPnl: 40, unrealizedPct: 20, currencyBasis: 'finnhub-listado', quoteLabel: 'Fixture quote', note: null }], totals: [{ currency: 'USD', marketValue: 240, unrealizedPnl: 40, costBasis: 200, valuedPositions: 1 }], coverage: { valued: 1, total: 1 } };
const success = (extra: Partial<Extract<RefreshResult, { ok: true }>> = {}): RefreshResult => ({ ok: true, valuation, asOf: Date.UTC(2026, 0, 1), listingUnavailable: false, quoteFetchFailed: false, retryAfterSeconds: null, ...extra });
const row = (i: number): HistoryRow => ({ clientOrderId: `row-${i}`, kind: 'accion', symbol: `T${i}`, name: `Trade ${i}`, side: 'buy', openClose: 'open', quantity: 1, status: 'filled', fillPrice: i, currency: 'USD', fee: 0, executedAt: Date.UTC(2026, 0, 1), rejectReason: null, createdAt: i, simulated: true });
const initialRows = Array.from({ length: 10 }, (_, i) => row(i));
function setup(overrides: Partial<ManualDemoPanelProps> = {}, locale: 'en' | 'es' = 'en') {
    const props: ManualDemoPanelProps = { account, ledger: [], submitFill: vi.fn(), submitFx: vi.fn(), ...overrides };
    const view = render(<LocaleProvider locale={locale}><ManualDemoPanel {...props} /></LocaleProvider>);
    const tab = async (name: string) => { await act(async () => { fireEvent.mouseDown(screen.getByRole('tab', { name }), { button: 0, ctrlKey: false }); await vi.dynamicImportSettled(); }); };
    const rerender = (next: Partial<ManualDemoPanelProps>) => { Object.assign(props, next); view.rerender(<LocaleProvider locale={locale}><ManualDemoPanel {...props} /></LocaleProvider>); };
    return { ...view, tab, rerender };
}
beforeEach(() => {
    window.history.replaceState(null, '', '/paper-trading');
    refreshPage.mockClear();
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
    vi.useFakeTimers(); vi.setSystemTime(new Date('2026-11-15T12:00:00Z'));
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
const tick = async (ms = 60_000) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };
const visible = async (state: 'hidden' | 'visible') => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: state });
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
};

describe('valuation refresh gates', () => {
    it('waits one minute, pauses while hidden, resumes on visible and cleans up on unmount', async () => {
        const refresh = vi.fn().mockResolvedValue(success()); const ui = setup({ refreshValuation: refresh });
        await tick(59_999); expect(refresh).not.toHaveBeenCalled(); await tick(1); expect(refresh).toHaveBeenCalledOnce();
        await visible('hidden'); await tick(180_000); expect(refresh).toHaveBeenCalledOnce();
        await visible('visible'); expect(refresh).toHaveBeenCalledTimes(2);
        ui.unmount(); await tick(180_000); await visible('visible'); expect(refresh).toHaveBeenCalledTimes(2);
    });
    it('does not poll accounts with no positions', async () => {
        const refresh = vi.fn(); setup({ account: { ...account, positions: [] }, refreshValuation: refresh });
        await tick(600_000); await visible('visible'); expect(refresh).not.toHaveBeenCalled();
    });
    it('shares one in-flight lock between manual and automatic refresh', async () => {
        let resolve!: (value: RefreshResult) => void; const refresh = vi.fn(() => new Promise<RefreshResult>(r => { resolve = r; }));
        const ui = setup({ refreshValuation: refresh }); await ui.tab('Positions');
        const button = screen.getByRole('button', { name: /check quotes/i }); fireEvent.click(button);
        expect(button).toBeDisabled(); await tick(180_000); expect(refresh).toHaveBeenCalledOnce();
        await act(async () => { resolve(success()); });
        expect(screen.getByRole('button', { name: /update quotes/i })).toBeEnabled();
        expect(screen.getAllByText(/Fixture quote/).length).toBeGreaterThan(0);
    });
    it.each(['error', 'network', 'listing', 'quotes'] as const)('backs off on %s, then resets to60s on success', async mode => {
        const refresh = vi.fn();
        if (mode === 'network') refresh.mockRejectedValueOnce(new Error('offline'));
        else refresh.mockResolvedValueOnce(mode === 'error' ? { ok: false, error: 'offline' } : success({ listingUnavailable: mode === 'listing', quoteFetchFailed: mode === 'quotes' }));
        refresh.mockResolvedValue(success()); setup({ refreshValuation: refresh });
        await tick(); expect(refresh).toHaveBeenCalledOnce(); await tick(); expect(refresh).toHaveBeenCalledOnce();
        await tick(); expect(refresh).toHaveBeenCalledTimes(2); await tick(); expect(refresh).toHaveBeenCalledTimes(3);
    });
    it('honors Retry-After independently of success/backoff', async () => {
        const refresh = vi.fn().mockResolvedValueOnce(success({ retryAfterSeconds: 240 })).mockResolvedValue(success()); setup({ refreshValuation: refresh });
        await tick(); await tick(180_000); expect(refresh).toHaveBeenCalledOnce(); await tick(); expect(refresh).toHaveBeenCalledTimes(2);
    });
    it('caps exponential backoff at16min instead of abandoning refresh', async () => {
        const refresh = vi.fn().mockResolvedValue({ ok: false, error: 'offline' }); setup({ refreshValuation: refresh });
        await tick();
        for (const gap of [120_000, 240_000, 480_000, 960_000, 960_000]) {
            const count = refresh.mock.calls.length; await tick(gap - 60_000); expect(refresh).toHaveBeenCalledTimes(count); await tick(); expect(refresh).toHaveBeenCalledTimes(count + 1);
        }
    });
    it.each(['quotes', 'network'] as const)('keeps the server snapshot when an earlier refresh finishes late (%s)', async (mode) => {
        let resolve!: (value: RefreshResult) => void;
        let reject!: (error: Error) => void;
        const refresh = vi.fn(() => new Promise<RefreshResult>((ok, fail) => { resolve = ok; reject = fail; }));
        const ui = setup({ valuation, valuationAsOf: Date.UTC(2026, 0, 1, 10), refreshValuation: refresh });
        await ui.tab('Positions');
        fireEvent.click(screen.getByRole('button', { name: /update quotes/i }));
        const fresh = { ...valuation, rows: [{ ...valuation.rows[0]!, quoteLabel: 'New server quote' }] };
        ui.rerender({ valuation: fresh, valuationAsOf: Date.UTC(2026, 0, 1, 12) });
        await act(async () => {
            if (mode === 'network') reject(new Error('offline'));
            else resolve(success({ asOf: Date.UTC(2026, 0, 1, 13) }));
        });
        expect(screen.getAllByText('New server quote').length).toBeGreaterThan(0);
        expect(screen.queryByText('Fixture quote')).not.toBeInTheDocument();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('accepts a manual refresh requested after the server update even when asOf is unchanged', async () => {
        const fresh = { ...valuation, rows: [{ ...valuation.rows[0]!, quoteLabel: 'New manual quote' }] };
        const refresh = vi.fn().mockResolvedValue(success({ valuation: fresh, asOf: Date.UTC(2026, 0, 1, 11) }));
        const ui = setup({ valuation, valuationAsOf: Date.UTC(2026, 0, 1, 10), refreshValuation: refresh });
        await ui.tab('Positions');
        ui.rerender({ valuation: { ...valuation }, valuationAsOf: Date.UTC(2026, 0, 1, 11) });
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: /update quotes/i })); });
        expect(screen.getAllByText('New manual quote').length).toBeGreaterThan(0);
        expect(screen.queryByText('Fixture quote')).not.toBeInTheDocument();
    });

    it('uses a matching server valuation after a fill changes the position', async () => {
        const ui = setup({ valuation, valuationAsOf: Date.UTC(2026, 0, 1, 12), refreshValuation: vi.fn() });
        await ui.tab('Positions');
        const newPosition = { ...position, quantity: 3 };
        const revalued = { ...valuation, rows: [{ ...valuation.rows[0]!, ...newPosition, marketValue: 360, unrealizedPnl: 60, quoteLabel: 'New position quote' }], totals: [{ ...valuation.totals[0]!, marketValue: 360, costBasis: 300, unrealizedPnl: 60 }] };
        ui.rerender({ account: { ...account, positions: [newPosition] }, valuation: revalued, valuationAsOf: Date.UTC(2026, 0, 1, 11) });
        expect(screen.getAllByText('New position quote').length).toBeGreaterThan(0);
        expect(screen.queryByText('Fixture quote')).not.toBeInTheDocument();
    });

    it('hides stale totals after quantity changes and explains why a new valuation is needed', async () => {
        const ui = setup({ valuation, refreshValuation: vi.fn() }); await ui.tab('Positions');
        expect(screen.getByText(/1 of 1|1 position/)).toBeInTheDocument();
        ui.rerender({ account: { ...account, positions: [{ ...position, quantity: 3 }] } });
        expect(screen.queryByText(/1 of 1|1 position/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: /check quotes/i })).toBeEnabled();
        expect(screen.queryByText('Fixture quote')).not.toBeInTheDocument();
    });
});

describe.each(['es', 'en'] as const)('demo read failures (%s)', locale => {
    const es = locale === 'es';
    const history = es ? 'Historial' : 'History';
    const positions = es ? 'Posiciones' : 'Positions';
    const noTrades = es ? 'Sin operaciones registradas' : 'No trades recorded';
    const noPositions = es ? 'Sin posiciones abiertas' : 'No open positions';
    const unavailable = 'No se pudo completar la operación. Inténtalo de nuevo en unos minutos.';

    it('never claims an empty ledger on a failed read; manual retry keeps the tab and never submits', async () => {
        const submit = vi.fn();
        const ui = setup({ loadError: unavailable, submitFill: submit, submitFx: submit }, locale);
        await ui.tab(history);
        expect(screen.queryByText(noTrades)).toBeNull();
        expect(screen.getByRole('alert')).toHaveTextContent(es ? /Historial de operaciones: No se pudo/ : /Trade history: The operation/);
        expect(screen.queryByRole('navigation')).toBeNull();
        expect(refreshPage).not.toHaveBeenCalled();
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: es ? 'Actualizar historial' : 'Refresh history' })); });
        expect(refreshPage).toHaveBeenCalledOnce();
        expect(submit).not.toHaveBeenCalled();
        ui.rerender({ loadError: null, ledger: [row(100)] });
        await act(async () => { await vi.dynamicImportSettled(); });
        expect(screen.getByRole('tab', { name: history, selected: true })).toBeVisible();
        expect(screen.getByText('T100')).toBeVisible();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('does not present missing account data as no positions or no orders', async () => {
        const ui = setup({ account: null, loadError: 'Inicia sesión para usar la cuenta demo.' }, locale);
        await ui.tab(positions);
        expect(screen.queryByText(noPositions)).toBeNull();
        expect(screen.getByRole('alert')).toHaveTextContent(es ? /Inicia sesión/ : /Sign in to use/);
        await ui.tab(history);
        expect(screen.queryByText(noTrades)).toBeNull();
        expect(screen.getByRole('button', { name: es ? 'Reintentar' : 'Retry' })).toBeEnabled();
    });

    it('still shows genuine empty states and lets positions work independently of history', async () => {
        const ui = setup({ account: { ...account, positions: [] }, loadError: unavailable }, locale);
        await ui.tab(positions);
        expect(screen.getByText(noPositions)).toBeVisible();
        ui.rerender({ loadError: null, ledger: [] });
        await ui.tab(history);
        expect(screen.getByText(noTrades)).toBeVisible();
        expect(screen.queryByRole('alert')).toBeNull();
    });
});

describe('cursor history: competing first page', () => {
    it.each(['rows', 'failure', 'transport'] as const)('ignores stale %s after the server refreshes the ledger', async outcome => {
        let resolve!: (value: HistoryPageResult) => void;
        let reject!: (error: Error) => void;
        const load = vi.fn().mockImplementationOnce(() => new Promise<HistoryPageResult>((ok, fail) => {
            resolve = ok;
            reject = fail;
        })).mockResolvedValueOnce({ ok: true, orders: [row(210)], hasMore: false, nextBefore: null });
        const ui = setup({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'old', loadMoreHistory: load });
        await ui.tab('History');
        const next = () => screen.getByRole('button', { name: /next/i });
        fireEvent.click(next());
        expect(load).toHaveBeenCalledWith('old');
        ui.rerender({ ledger: Array.from({ length: 10 }, (_, i) => row(200 + i)), historyHasMore: true, historyNextBefore: 'fresh' });
        expect(screen.getByText('T200')).toBeVisible();
        await act(async () => {
            if (outcome === 'rows') resolve({ ok: true, orders: [row(10)], hasMore: false, nextBefore: null });
            else if (outcome === 'failure') resolve({ ok: false, message: 'Old error' });
            else reject(new Error('offline'));
        });
        expect(screen.queryByText('T10')).toBeNull();
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByText('T200')).toBeVisible();
        await act(async () => { fireEvent.click(next()); });
        expect(load.mock.calls).toEqual([['old'], ['fresh']]);
        expect(screen.getByText('T210')).toBeVisible();
    });

    it('keeps the refreshed read error, then accepts an error from the new cursor and retries that cursor', async () => {
        let reject!: (error: Error) => void;
        const load = vi.fn().mockImplementationOnce(() => new Promise<HistoryPageResult>((_, fail) => { reject = fail; }))
            .mockResolvedValueOnce({ ok: false, message: 'Current cursor error' })
            .mockResolvedValueOnce({ ok: true, orders: [row(210)], hasMore: false, nextBefore: null });
        const ui = setup({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'old', loadMoreHistory: load });
        await ui.tab('History');
        const next = () => screen.getByRole('button', { name: /next/i });
        fireEvent.click(next());
        const failedPage: HistoryRow[] = [];
        ui.rerender({ ledger: failedPage, historyHasMore: false, historyNextBefore: null, loadError: 'Current read error' });
        await act(async () => { reject(new Error('old network failure')); });
        expect(screen.getByRole('alert')).toHaveTextContent('Current read error');
        expect(screen.queryByRole('navigation')).toBeNull();
        ui.rerender({ ledger: Array.from({ length: 10 }, (_, i) => row(200 + i)), historyHasMore: true, historyNextBefore: 'fresh', loadError: null });
        await act(async () => { fireEvent.click(next()); });
        expect(screen.getByRole('alert')).toHaveTextContent('Current cursor error');
        expect(screen.getByText('T200')).toBeVisible();
        await act(async () => { fireEvent.click(next()); });
        expect(load.mock.calls).toEqual([['old'], ['fresh'], ['fresh']]);
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByText('T210')).toBeVisible();
    });

    it('does not resurrect a stale page even when returning to the original first-page object', async () => {
        let resolve!: (value: HistoryPageResult) => void;
        const load = vi.fn(() => new Promise<HistoryPageResult>(ok => { resolve = ok; }));
        const ui = setup({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'old', loadMoreHistory: load });
        await ui.tab('History');
        fireEvent.click(screen.getByRole('button', { name: /next/i }));
        ui.rerender({ ledger: [row(100)], historyHasMore: false, historyNextBefore: null });
        ui.rerender({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'new' });
        await act(async () => { resolve({ ok: true, orders: [row(10)], hasMore: false, nextBefore: null }); });
        expect(screen.getByText('T0')).toBeVisible();
        expect(screen.queryByText('T10')).toBeNull();
        expect(screen.getByRole('button', { name: /next/i })).toBeEnabled();
    });
});

describe('cursor history', () => {
    it.each(['es', 'en'] as const)('keeps rows on transport failure and retries only on Next (%s)', async locale => {
        const load = vi.fn().mockRejectedValueOnce(new Error('raw transport details'))
            .mockResolvedValueOnce({ ok: true, orders: [row(10)], hasMore: false, nextBefore: null });
        const ui = setup({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'cursor-A', loadMoreHistory: load }, locale);
        await ui.tab(locale === 'es' ? 'Historial' : 'History');
        const next = () => screen.getByRole('button', { name: locale === 'es' ? /siguiente/i : /next/i });
        await act(async () => { fireEvent.click(next()); });
        expect(screen.getByRole('alert')).toHaveTextContent(locale === 'es' ? /historial.*Siguiente/ : /history.*Next/);
        expect(screen.getByRole('alert')).not.toHaveTextContent('raw transport details');
        expect(screen.getByText('T0')).toBeVisible();
        expect(screen.getByText('T9')).toBeVisible();
        expect(next()).toBeEnabled();
        await tick(120_000);
        expect(load).toHaveBeenCalledOnce();
        await act(async () => { fireEvent.click(next()); });
        expect(load.mock.calls).toEqual([['cursor-A'], ['cursor-A']]);
        expect(screen.getByText('T10')).toBeVisible();
        expect(screen.queryByRole('alert')).toBeNull();
    });
    it('loads the next cursor, deduplicates rows, supports previous and resets extras when first page changes', async () => {
        const load = vi.fn().mockResolvedValue({ ok: true, orders: [row(9), row(10)], hasMore: false, nextBefore: null });
        const ui = setup({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'cursor-A', loadMoreHistory: load }); await ui.tab('History');
        expect(screen.getByText('T0')).toBeInTheDocument();
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: /next/i })); });
        expect(load).toHaveBeenCalledWith('cursor-A'); expect(screen.getByText('T10')).toBeInTheDocument(); expect(screen.queryByText('T9')).not.toBeInTheDocument();
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: /previous/i })); });
        expect(screen.getByText('T9')).toBeInTheDocument(); expect(load).toHaveBeenCalledOnce();
        ui.rerender({ ledger: [row(100)], historyHasMore: false, historyNextBefore: null });
        expect(screen.getByText('T100')).toBeInTheDocument(); expect(screen.queryByText('T10')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /next/i })).not.toBeInTheDocument();
    });
    it('shows load errors without throwing away the first page and can retry the same cursor', async () => {
        const load = vi.fn().mockResolvedValueOnce({ ok: false, message: 'History offline' }).mockResolvedValue({ ok: true, orders: [row(10)], hasMore: false, nextBefore: null });
        const ui = setup({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'cursor-A', loadMoreHistory: load }); await ui.tab('History');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: /next/i })); });
        expect(screen.getByRole('alert')).toHaveTextContent('History offline'); expect(screen.getByText('T0')).toBeInTheDocument();
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: /next/i })); });
        expect(load.mock.calls).toEqual([['cursor-A'], ['cursor-A']]); expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
    it('keeps page1 when the server has no more entries and disables pagination while loading', async () => {
        let resolve!: (value: HistoryPageResult) => void; const load = vi.fn(() => new Promise<HistoryPageResult>(r => { resolve = r; }));
        const ui = setup({ ledger: initialRows, historyHasMore: true, historyNextBefore: 'cursor-A', loadMoreHistory: load }); await ui.tab('History');
        fireEvent.click(screen.getByRole('button', { name: /next/i })); expect(screen.getByRole('button', { name: /next/i })).toBeDisabled();
        await act(async () => { resolve({ ok: true, orders: [], hasMore: false, nextBefore: null }); });
        expect(screen.getByText('T0')).toBeInTheDocument(); expect(screen.queryByRole('button', { name: /next/i })).not.toBeInTheDocument();
    });
});

describe.each(['es', 'en'] as const)('unconfirmed demo submissions (%s)', locale => {
    it.each(['EUR', 'USD', 'option', 'fx', 'split'])('keeps the %s draft and id while checking History', async kind => {
        let reject!: (error: Error) => void;
        const submit = vi.fn().mockImplementationOnce(() => new Promise((_, fail) => { reject = fail; }))
            .mockResolvedValueOnce({ ok: true, outcome: 'duplicate', reason: null, state: account });
        const ui = setup({ ledger: initialRows, submitFill: submit, submitFx: submit, submitSplit: submit }, locale);
        const es = locale === 'es';
        const currencies = kind === 'fx' || kind === 'split';
        const ticketTab = currencies ? (es ? 'Divisas' : 'Currencies') : (es ? 'Operar' : 'Trade');
        if (currencies) await ui.tab(ticketTab);
        const form = screen.getByRole('form', { name: kind === 'fx' ? /conversi/i : kind === 'split' ? /split/i : /operación|trade/i });
        const field = (suffix: string) => form.querySelector<HTMLInputElement>(`[id$="-${suffix}"]`)!;
        const enter = (suffix: string, value: string) => fireEvent.change(field(suffix), { target: { value } });
        if (kind === 'fx') {
            enter('amount', '100,50'); enter('rate', '1.1');
        } else if (kind === 'split') {
            enter('symbol', 'MSFT'); enter('new', '3');
        } else {
            fireEvent.click(screen.getByRole('button', { name: 'MSFT' }));
            if (kind === 'option') {
                fireEvent.click(screen.getByRole('button', { name: /option|opción/i }));
                enter('strike', '100'); enter('expiry', '2026-01-02');
            }
            fireEvent.click(screen.getByRole('button', { name: kind === 'EUR' ? 'EUR' : 'USD' }));
            enter('quantity', '2'); enter('price', '12,50');
        }
        enter('executed', '2026-01-01T10:00');
        const button = form.querySelector('button[type="submit"]')!;
        fireEvent.click(button);
        expect(submit).toHaveBeenCalledOnce();
        expect(button).toBeDisabled();
        const history = es ? 'Historial' : 'History';
        await ui.tab(history);
        expect(screen.queryByRole('form')).toBeNull();
        expect(screen.getAllByRole('tabpanel')).toHaveLength(1);
        await act(async () => { reject(new Error('raw transport details')); });
        await ui.tab(ticketTab);
        expect(screen.getByRole('alert')).toHaveTextContent(es ? /no se pudo confirmar.*Historial/i : /could not confirm.*History/i);
        expect(screen.getByRole('alert')).not.toHaveTextContent('raw transport details');
        expect(button).toBeEnabled();
        await ui.tab(history);
        expect(screen.queryByRole('alert')).toBeNull();
        expect(refreshPage).not.toHaveBeenCalled();
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: es ? /actualizar historial/i : /refresh history/i })); });
        expect(refreshPage).toHaveBeenCalledOnce();
        ui.rerender({ ledger: [row(99)] });
        expect(screen.getByText('T99')).toBeVisible();
        await ui.tab(ticketTab);
        await tick(60_000);
        expect(submit).toHaveBeenCalledOnce();
        expect(button).toBeVisible();
        expect(field('executed')).toHaveValue('2026-01-01T10:00');
        expect(submit.mock.calls[0][0].clientOrderId).toBeTruthy();
        await act(async () => { fireEvent.click(button); });
        expect(submit).toHaveBeenCalledTimes(2);
        expect(submit.mock.calls[1][0]).toEqual(submit.mock.calls[0][0]);
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByRole('status')).toBeVisible();
        await ui.tab(history);
        expect(form).not.toBeInTheDocument();
    });
});

describe('valuation summary: plurales, español y bordes', () => {
    it('en inglés con 2 posiciones, sin totales y sin hora: plural y noTotals', async () => {
        const pos2: DemoPositionView = { instrumentKey: 'A:SAN', name: 'Santander', kind: 'accion', currency: 'EUR', quantity: 5, avgCost: 4, realizedPnl: 0, optionExpiry: null, optionBadge: null };
        const acc2: DemoStateView = { ...account, positions: [position, pos2] };
        const noQuote = (p: DemoPositionView) => ({ ...p, status: 'sin-cotizacion' as const, price: null, marketValue: null, unrealizedPnl: null, unrealizedPct: null, currencyBasis: null, quoteLabel: null, note: null });
        const v2: DemoValuation = { rows: [noQuote(position), noQuote(pos2)], totals: [], coverage: { valued: 0, total: 2 } };
        const ui = setup({ account: acc2, valuation: v2, valuationAsOf: null });
        await ui.tab('Positions');
        expect(screen.getByText(/Valued 0 of 2 positions/)).toBeTruthy();
        expect(screen.getByText(/No totals: no position has a quote/)).toBeTruthy();
        expect(screen.queryByText(/checked at/)).toBeNull();
    });
    it('en español con 1 posición y totales: singular y línea de total', async () => {
        const props: ManualDemoPanelProps = { account, ledger: [], submitFill: vi.fn(), submitFx: vi.fn(), valuation, valuationAsOf: Date.UTC(2026, 0, 1) };
        render(<LocaleProvider locale="es"><ManualDemoPanel {...props} /></LocaleProvider>);
        await act(async () => { fireEvent.mouseDown(screen.getByRole('tab', { name: 'Posiciones' }), { button: 0, ctrlKey: false }); await vi.dynamicImportSettled(); });
        expect(screen.getByText(/Valoradas 1 de 1 posición/)).toBeTruthy();
        expect(screen.getByText(/USD: valor/)).toBeTruthy();
        expect(screen.getByText(/consultado a las/)).toBeTruthy();
    });
    it('sin refreshValuation no hay botón de actualizar cotizaciones', async () => {
        const ui = setup({ valuation });
        await ui.tab('Positions');
        expect(screen.queryByRole('button', { name: 'Update quotes' })).toBeNull();
    });
});

describe('valuation summary: error de refresco manual', () => {
    it('un fallo del servidor muestra el aviso con el motivo', async () => {
        const refresh = vi.fn().mockResolvedValue({ ok: false, error: 'boom' });
        const ui = setup({ valuation, refreshValuation: refresh });
        await ui.tab('Positions');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Update quotes' })); });
        expect(screen.getByRole('alert').textContent).toContain('Could not update quotes: boom');
    });
    it('un fallo de red muestra el aviso genérico de red', async () => {
        const refresh = vi.fn().mockRejectedValue(new Error('network down'));
        const ui = setup({ valuation, refreshValuation: refresh });
        await ui.tab('Positions');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Update quotes' })); });
        expect(screen.getByRole('alert').textContent).toContain('Could not update quotes: network or server failure');
    });
});

describe.each(['es', 'en'] as const)('valuation refresh interval (%s)', locale => {
    const openPositions = async (refreshSeconds: number, refreshValuation?: ManualDemoPanelProps['refreshValuation']) => {
        render(
            <LocaleProvider locale={locale}>
                <ManualDemoPanel account={account} ledger={[]} submitFill={vi.fn()} submitFx={vi.fn()}
                    valuation={valuation} refreshValuation={refreshValuation} refreshSeconds={refreshSeconds} />
            </LocaleProvider>,
        );
        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: locale === 'es' ? 'Posiciones' : 'Positions' }), { button: 0 });
            await vi.dynamicImportSettled();
        });
    };
    it.each([['intradia', 1], ['corto', 1], ['medio', 5], ['largo', 15], ['floor', 1]] as const)(
        'matches the visible cadence to the first refresh and backoff for %s', async (horizon, minutes) => {
            const refresh = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(success());
            const seconds = horizon === 'floor' ? 5 : horizonDefaults(horizon).paperRefreshSeconds;
            await openPositions(seconds, refresh);
            const cadence = locale === 'es' ? `aproximadamente cada ${minutes} min` : `roughly every ${minutes} min`;
            expect(screen.getByText(cadence, { exact: false })).toBeVisible();
            const interval = minutes * 60_000;
            await tick(interval - 1);
            expect(refresh).not.toHaveBeenCalled();
            await tick(1);
            expect(refresh).toHaveBeenCalledOnce();
            await tick(interval);
            expect(refresh).toHaveBeenCalledOnce();
            await tick(interval);
            expect(refresh).toHaveBeenCalledTimes(2);
            await tick(interval);
            expect(refresh).toHaveBeenCalledTimes(3);
        },
    );
    it('never advertises automatic or manual refresh without the action', async () => {
        await openPositions(300);
        expect(screen.queryByText(/aproximadamente cada|roughly every|con el botón|with the button/i)).toBeNull();
    });
});

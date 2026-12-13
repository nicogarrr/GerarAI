/**
 * Recientes y prioridad en la paleta (equipo 3 busqueda, 2026-12-12):
 * antes abria siempre con populares del proveedor y un valor en cartera
 * competia en igualdad con cualquier homonimo.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    push: vi.fn(), prefetch: vi.fn(), search: vi.fn(), loadPopular: vi.fn(),
    close: vi.fn(), priority: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: m.push, prefetch: m.prefetch }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: (q: string) => m.search(q),
}));
vi.mock('@/lib/search/priority-symbols-fetch', () => ({
    fetchPrioritySymbols: () => m.priority(),
}));
vi.mock('@/lib/popular-stocks-loader', () => ({ loadPopularStocks: (...a: unknown[]) => m.loadPopular(...a) }));
vi.mock('@/lib/search/search-command-store', () => ({ closeSearchCommand: () => m.close() }));

import { LocaleProvider } from '@/lib/i18n/client';
import SearchCommandDialog from '@/components/SearchCommandDialog';
import { RECENT_STOCKS_KEY } from '@/lib/search/recent-stocks';

const stock = (symbol: string) => ({
    symbol, name: `${symbol} Corp`, exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false,
}) as unknown as StockWithWatchlistStatus;

function mount(initialStocks: StockWithWatchlistStatus[] = []) {
    return render(
        <LocaleProvider locale="es">
            <SearchCommandDialog open initialStocks={initialStocks} getFocusTarget={() => null} />
        </LocaleProvider>,
    );
}

beforeEach(() => {
    Object.values(m).forEach((fn) => fn.mockReset());
    m.search.mockResolvedValue({ status: 'ok', stocks: [] });
    m.loadPopular.mockResolvedValue([]);
    m.priority.mockResolvedValue({ portfolio: [], watchlist: [] });
    window.localStorage.clear();
});

describe('buscador: recientes y lo tuyo primero', () => {
    it('sin consulta muestra Recientes antes que las populares, sin duplicar', async () => {
        window.localStorage.setItem(RECENT_STOCKS_KEY, JSON.stringify([
            { symbol: 'SAN', name: 'Banco Santander', exchange: 'BME', type: 'Common Stock' },
        ]));
        mount([stock('AAPL'), stock('SAN')]);
        expect(await screen.findByText('Recientes')).toBeInTheDocument();
        expect(screen.getByText('Banco Santander')).toBeInTheDocument();
        const options = screen.getAllByRole('option').map((o) => o.textContent ?? '');
        const sanRows = screen.getAllByRole('option', { name: /^SAN\b/ });
        expect(sanRows).toHaveLength(1);
        expect(options.findIndex((t) => t.includes('Banco Santander')))
            .toBeLessThan(options.findIndex((t) => t.includes('AAPL Corp')));
    });

    it('al seleccionar una empresa queda guardada como reciente', async () => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [stock('NVDA')] });
        mount();
        fireEvent.change(screen.getByRole('combobox'), { target: { value: 'nvda' } });
        const row = await screen.findByText('NVDA Corp');
        fireEvent.mouseDown(row.closest('[role="option"]') as HTMLElement, { button: 0 });
        await waitFor(() => expect(m.push).toHaveBeenCalledWith('/research/NVDA'));
        const saved = JSON.parse(window.localStorage.getItem(RECENT_STOCKS_KEY) ?? '[]');
        expect(saved[0].symbol).toBe('NVDA');
    });

    it('un resultado en cartera sube primero y se etiqueta', async () => {
        m.priority.mockResolvedValue({ portfolio: ['SAN'], watchlist: [] });
        m.search.mockResolvedValue({
            status: 'ok',
            stocks: [stock('AAPL'), stock('SAN')],
        });
        mount();
        fireEvent.change(screen.getByRole('combobox'), { target: { value: 'santander' } });
        expect(await screen.findByText(/En tu cartera/)).toBeInTheDocument();
        const options = screen.getAllByRole('option').map((o) => o.textContent ?? '');
        expect(options.findIndex((t) => t.includes('SAN Corp')))
            .toBeLessThan(options.findIndex((t) => t.includes('AAPL Corp')));
    });
});

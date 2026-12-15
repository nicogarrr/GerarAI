/**
 * Auditoría 4f486e06 del buscador universal (paleta Ctrl+K):
 * - «notas»/«diario»/«tesis» ponen su sección primero, sin pseudo-símbolo.
 * - La misma empresa no sale dos veces ni infla la cuenta.
 * - Sin resultados se dice claro y Enter durante la carga no abre la ficha
 *   de un símbolo inexistente.
 * - Recientes no title-casea el ticker dentro del nombre guardado.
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

const stock = (symbol: string, name: string) => ({
    symbol, name, exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false,
});

function mount() {
    render(
        <LocaleProvider locale="es">
            <SearchCommandDialog open initialStocks={[]} getFocusTarget={() => null} />
        </LocaleProvider>,
    );
    return screen.getByRole('combobox');
}

const optionTexts = () => screen.getAllByRole('option').map((o) => o.textContent ?? '');

beforeEach(() => {
    Object.values(m).forEach((fn) => fn.mockReset());
    m.search.mockResolvedValue({ status: 'ok', stocks: [] });
    m.loadPopular.mockResolvedValue([]);
    m.priority.mockResolvedValue({ portfolio: [], watchlist: [] });
    window.localStorage.clear();
});

describe('buscador universal (auditoría 4f486e06)', () => {
    it.each([
        ['notas', 'Biblioteca', stock('NOTAS', 'Notas Homónimas SA')],
        ['diario', 'Laboratorio', stock('DIARIO', 'Diario Homónimo SA')],
        ['tesis', 'Biblioteca', stock('TESIS.IS', 'Tesis Tekstil Sanayi')],
    ])('«%s» pone %s primero y no ofrece pseudo-símbolo', async (query, section, homonym) => {
        m.search.mockResolvedValue({ status: 'ok', stocks: [homonym] });
        fireEvent.change(mount(), { target: { value: query } });
        await screen.findByRole('option', { name: new RegExp(homonym.name.split(' ')[0]) });
        const names = optionTexts();
        expect(names.findIndex((n) => n.includes(section)))
            .toBeLessThan(names.findIndex((n) => n.includes(homonym.name)));
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
    });

    it('la misma empresa devuelta dos veces sale una vez y cuenta una', async () => {
        m.search.mockResolvedValue({
            status: 'ok',
            stocks: [stock('AAPL', 'Apple Inc'), stock('aapl', 'Apple Inc'), stock('MSFT', 'Microsoft Corp')],
        });
        fireEvent.change(mount(), { target: { value: 'apple' } });
        expect(await screen.findByText('Empresas (2)')).toBeInTheDocument();
        expect(screen.getAllByRole('option', { name: /Apple Inc/ })).toHaveLength(1);
    });

    it('sin resultados: durante la carga no hay ficha directa y al resolver lo dice', async () => {
        let resolveSearch: (value: unknown) => void = () => {};
        m.search.mockReturnValue(new Promise((resolve) => { resolveSearch = resolve; }));
        const input = mount();
        fireEvent.change(input, { target: { value: 'zzzqqq' } });
        await waitFor(() => expect(m.search).toHaveBeenCalledWith('zzzqqq'));
        // Aún sin respuesta del proveedor: nada de abrir /research/ZZZQQQ.
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
        fireEvent.keyDown(input, { key: 'Enter' });
        expect(m.push).not.toHaveBeenCalledWith('/research/ZZZQQQ');

        resolveSearch({ status: 'ok', stocks: [] });
        expect(await screen.findByText('Sin resultados')).toBeInTheDocument();
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
        expect(m.push).not.toHaveBeenCalledWith('/research/ZZZQQQ');
    });

    it('Recientes conserva el ticker dentro del nombre guardado', async () => {
        window.localStorage.setItem(RECENT_STOCKS_KEY, JSON.stringify([
            { symbol: 'AAPL', name: 'AAPL INC', exchange: 'NASDAQ', type: 'Common Stock' },
            { symbol: 'NVDA', name: 'NVDA CORPORATION', exchange: 'NASDAQ', type: 'Common Stock' },
        ]));
        mount();
        expect(await screen.findByText('Recientes')).toBeInTheDocument();
        expect(screen.getByText('AAPL Inc')).toBeInTheDocument();
        expect(screen.queryByText(/Aapl/)).toBeNull();
        expect(screen.queryByText(/Nvda/)).toBeNull();
    });
});

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.fn();
const searchStocksWithStatus = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push, prefetch: vi.fn() }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: (q: string) => searchStocksWithStatus(q),
}));
vi.mock('@/lib/search/popular-stocks-fetch', () => ({
    fetchPopularStocks: vi.fn().mockResolvedValue({ status: 'ok', stocks: [] }),
}));
import { LocaleProvider } from '@/lib/i18n/client';
import SearchCommandDialog from '@/components/SearchCommandDialog';

const stock = (symbol: string, name: string) => ({ symbol, name, exchange: 'NYSE', type: 'Common Stock', isInWatchlist: false });

function open() {
    render(<SearchCommandDialog open initialStocks={[stock('AAPL', 'Apple Inc')]} getFocusTarget={() => null} />);
    return screen.getByLabelText('Buscar acciones o secciones');
}

describe('buscador global: ir a la ficha por símbolo', () => {
    beforeEach(() => {
        push.mockReset();
        searchStocksWithStatus.mockReset();
    });

    it('sin resultados (zzzqqq) lo dice y no ofrece ficha inexistente', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        fireEvent.change(open(), { target: { value: 'zzzqqq' } });
        expect(await screen.findByText('Sin resultados')).toBeInTheDocument();
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
        expect(push).not.toHaveBeenCalled();
    });

    it('mantiene la acción directa en inglés si el proveedor falla', async () => {
        searchStocksWithStatus.mockRejectedValue(new Error('proveedor caído'));
        render(
            <LocaleProvider locale="en">
                <SearchCommandDialog open initialStocks={[stock('AAPL', 'Apple Inc')]} getFocusTarget={() => null} />
            </LocaleProvider>,
        );
        fireEvent.change(await screen.findByRole('combobox', { name: 'Search stocks or sections' }), { target: { value: 'msft' } });
        const item = await screen.findByRole('option', { name: /Open stock page for “MSFT”/ });
        expect(item).toHaveTextContent('Go directly by symbol');
        fireEvent.click(item);
        expect(push).toHaveBeenCalledWith('/research/MSFT');
    });

    it('si la búsqueda falla también deja ir a la ficha', async () => {
        searchStocksWithStatus.mockRejectedValue(new Error('proveedor caído'));
        fireEvent.change(open(), { target: { value: 'sap.de' } });
        expect(await screen.findByRole('option', { name: /Abrir la ficha de «SAP\.DE»/ })).toBeInTheDocument();
    });

    it('no lo ofrece si el símbolo exacto ya está en los resultados, ni para texto que no es un ticker', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('KO', 'Coca-Cola Co')] });
        const input = open();
        fireEvent.change(input, { target: { value: 'ko' } });
        await screen.findByRole('option', { name: /Coca-Cola/ });
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        fireEvent.change(input, { target: { value: 'coca cola' } });
        await waitFor(() => expect(searchStocksWithStatus).toHaveBeenCalledWith('coca cola'));
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
    });

    it('con 0 empresas dice «Sin resultados» aunque quede biblioteca', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        fireEvent.change(open(), { target: { value: 'ko' } });
        await waitFor(() => expect(searchStocksWithStatus).toHaveBeenCalledWith('ko'));
        expect(await screen.findByText('Sin resultados')).toBeInTheDocument();
    });

    it('con sugerencias, las empresas van primero y la ficha directa queda debajo', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('ITX', 'Itex Corp'), stock('ITXN', 'Otra')] });
        fireEvent.change(open(), { target: { value: 'itx.mc' } });
        await screen.findByRole('option', { name: /Itex Corp/ });
        await screen.findByRole('option', { name: /Abrir la ficha de «ITX\.MC»/ });
        const names = screen.getAllByRole('option').map((o) => o.textContent ?? '');
        const direct = names.findIndex((n) => n.includes('Abrir la ficha'));
        expect(names.findIndex((n) => n.includes('Itex Corp'))).toBeLessThan(direct);
        expect(names.findIndex((n) => n.includes('Otra'))).toBeLessThan(direct);
    });
    it('con el motor colgado vence el tope y avisa, sin «Cargando» eterno', async () => {
        vi.useFakeTimers();
        try {
            searchStocksWithStatus.mockImplementation(() => new Promise(() => undefined));
            fireEvent.change(open(), { target: { value: 'msft' } });
            // Debounce (300 ms) + tope de búsqueda (8 s).
            await act(async () => { await vi.advanceTimersByTimeAsync(300); });
            expect(screen.getByText('Cargando acciones...')).toBeInTheDocument();
            await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
            expect(screen.queryByText('Cargando acciones...')).toBeNull();
            expect(screen.getByRole('alert')).toHaveTextContent('No se pudo completar la búsqueda');
            // Y queda la vía directa por símbolo, como con fallo de proveedor.
            expect(screen.getByRole('option', { name: /Abrir la ficha de «MSFT»/ })).toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });
});

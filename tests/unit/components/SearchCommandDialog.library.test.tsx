import { fireEvent, render, screen, waitFor } from '@testing-library/react';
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
import SearchCommandDialog from '@/components/SearchCommandDialog';

const stock = (symbol: string, name: string) => ({ symbol, name, exchange: 'NYSE', type: 'Common Stock', isInWatchlist: false });

function open() {
    render(<SearchCommandDialog open initialStocks={[stock('AAPL', 'Apple Inc')]} getFocusTarget={() => null} />);
    return screen.getByLabelText('Buscar acciones o secciones');
}

// A18: unificar paleta y /search. La paleta ofrece buscar lo escrito en la
// biblioteca (documentos/evidencia) sin cambiar el primer resultado.
describe('buscador global: puente a la biblioteca (/search)', () => {
    beforeEach(() => {
        push.mockReset();
        searchStocksWithStatus.mockReset();
    });

    it('con consulta ofrece la fila de biblioteca y navega a /search?q=', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        fireEvent.change(open(), { target: { value: 'dividendo sostenible' } });
        const item = await screen.findByRole('option', { name: /Buscar en la biblioteca: «dividendo sostenible»/ });
        fireEvent.click(item);
        expect(push).toHaveBeenCalledWith('/search?q=dividendo%20sostenible');
    });

    it('las empresas siguen primero; la biblioteca va debajo', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('NVDA', 'NVIDIA Corp')] });
        fireEvent.change(open(), { target: { value: 'nvidia' } });
        await screen.findByRole('option', { name: /NVIDIA Corp/ });
        const names = screen.getAllByRole('option').map((o) => o.textContent ?? '');
        expect(names.findIndex((n) => n.includes('NVIDIA Corp')))
            .toBeLessThan(names.findIndex((n) => n.includes('Buscar en la biblioteca')));
    });

    it('sin consulta no hay fila de biblioteca', () => {
        expect(screen.queryByRole('option', { name: /Buscar en la biblioteca/ })).toBeNull();
        open();
        expect(screen.queryByRole('option', { name: /Buscar en la biblioteca/ })).toBeNull();
    });

    it('con comando exacto de ficha no se ofrece (modo terminal intacto)', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        fireEvent.change(open(), { target: { value: 'NVDA FA' } });
        await screen.findByRole('option', { name: /NVDA FA/ });
        await waitFor(() => expect(searchStocksWithStatus).toHaveBeenCalled());
        expect(screen.queryByRole('option', { name: /Buscar en la biblioteca/ })).toBeNull();
    });

    it('con la biblioteca como única salida no dice «Sin resultados» encima', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        fireEvent.change(open(), { target: { value: 'zzzqqq' } });
        await screen.findByRole('option', { name: /Buscar en la biblioteca/ });
        await new Promise((r) => setTimeout(r, 50));
        expect(screen.queryByText('Sin resultados')).toBeNull();
    });
});

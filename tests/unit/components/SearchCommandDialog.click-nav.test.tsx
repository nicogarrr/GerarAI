import { fireEvent, render, screen } from '@testing-library/react';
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

describe('buscador global: pulsar un resultado navega (auditoría 7, hallazgo 13)', () => {
    beforeEach(() => {
        push.mockReset();
        searchStocksWithStatus.mockReset();
    });

    it('mousedown con el botón primario en una empresa navega a su ficha', async () => {
        open();
        const item = await screen.findByRole('option', { name: /Apple Inc/ });
        fireEvent.mouseDown(item, { button: 0 });
        expect(push).toHaveBeenCalledTimes(1);
        expect(push).toHaveBeenCalledWith('/research/AAPL');
    });

    it('el clic clásico sigue navegando', async () => {
        open();
        const item = await screen.findByRole('option', { name: /Apple Inc/ });
        fireEvent.click(item);
        expect(push).toHaveBeenCalledWith('/research/AAPL');
    });

    it('mousedown y clic seguidos navegan una sola vez', async () => {
        open();
        const item = await screen.findByRole('option', { name: /Apple Inc/ });
        fireEvent.mouseDown(item, { button: 0 });
        fireEvent.click(item);
        expect(push).toHaveBeenCalledTimes(1);
    });

    it('el botón derecho no navega (menú contextual intacto)', async () => {
        open();
        const item = await screen.findByRole('option', { name: /Apple Inc/ });
        fireEvent.mouseDown(item, { button: 2 });
        expect(push).not.toHaveBeenCalled();
    });

    it('las empresas van en un solo grupo titulado «Empresas (N)»', async () => {
        open();
        expect(await screen.findByText('Empresas (1)')).toBeInTheDocument();
        expect(screen.queryByText('Acciones populares')).toBeNull();
        expect(screen.queryByText(/Resultados de búsqueda/)).toBeNull();
    });
});

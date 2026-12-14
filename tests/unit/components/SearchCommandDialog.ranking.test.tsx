/**
 * Auditoría 0d1ed8cf del buscador global: «Microsoft» contaba 2 empresas por
 * el pseudo-símbolo directo, «principal» devolvía Inicio/Explorar sin
 * relación, «tesis» priorizaba empresas homónimas sin sección, el grupo
 * «Principal» salía duplicado y Recientes title-caseaba «AAPL» a «Aapl».
 */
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
import { RECENT_STOCKS_KEY } from '@/lib/search/recent-stocks';

const stock = (symbol: string, name: string) => ({
    symbol, name, exchange: 'NASDAQ', type: 'Common Stock', isInWatchlist: false,
});

function open() {
    render(<SearchCommandDialog open initialStocks={[]} getFocusTarget={() => null} />);
    return screen.getByLabelText('Buscar acciones o secciones');
}

describe('buscador global: ranking, dedup y secciones (0d1ed8cf)', () => {
    beforeEach(() => {
        push.mockReset();
        searchStocksWithStatus.mockReset();
        window.localStorage.clear();
    });

    it('«Microsoft» cuenta 1 empresa y no ofrece el pseudo-símbolo', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [stock('MSFT', 'Microsoft Corp')] });
        fireEvent.change(open(), { target: { value: 'Microsoft' } });
        expect(await screen.findByText('Empresas (1)')).toBeInTheDocument();
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
    });

    it('«principal» no devuelve Inicio/Explorar sin relación', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        fireEvent.change(open(), { target: { value: 'principal' } });
        await screen.findByRole('option', { name: /Buscar en la biblioteca/ });
        expect(screen.queryByRole('option', { name: /^Inicio/ })).toBeNull();
        expect(screen.queryByRole('option', { name: /^Explorar/ })).toBeNull();
    });

    it('«tesis» pone la sección (Biblioteca) antes que las empresas homónimas', async () => {
        searchStocksWithStatus.mockResolvedValue({
            status: 'ok',
            stocks: [stock('TESIS.IS', 'Tesis Tekstil Sanayi')],
        });
        fireEvent.change(open(), { target: { value: 'tesis' } });
        await screen.findByRole('option', { name: /Tesis Tekstil/ });
        const names = screen.getAllByRole('option').map((o) => o.textContent ?? '');
        expect(names.findIndex((n) => n.includes('Biblioteca')))
            .toBeLessThan(names.findIndex((n) => n.includes('Tesis Tekstil')));
        expect(screen.queryByRole('option', { name: /Abrir la ficha/ })).toBeNull();
    });

    it('sin consulta el grupo «Principal» sale una sola vez', async () => {
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        open();
        expect(await screen.findAllByText('Principal')).toHaveLength(1);
        expect(screen.getByRole('option', { name: /^Comunidad/ })).toBeInTheDocument();
    });

    it('Recientes no title-casea el símbolo cuando falta el nombre', async () => {
        window.localStorage.setItem(RECENT_STOCKS_KEY, JSON.stringify([
            { symbol: 'AAPL', name: 'AAPL', exchange: 'NASDAQ', type: 'Common Stock' },
            { symbol: 'NVDA', name: 'NVDA', exchange: 'NASDAQ', type: 'Common Stock' },
        ]));
        searchStocksWithStatus.mockResolvedValue({ status: 'ok', stocks: [] });
        open();
        expect(await screen.findByText('Recientes')).toBeInTheDocument();
        expect(screen.queryByText('Aapl')).toBeNull();
        expect(screen.queryByText('Nvda')).toBeNull();
    });
});

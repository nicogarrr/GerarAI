import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RadarDcaOpportunity, RadarDcaResult } from '@/lib/actions/propicks-radar-dca.actions';

vi.mock('@/lib/actions/propicks-radar-dca.actions', () => ({ getRadarDcaOpportunities: vi.fn() }));
import { getRadarDcaOpportunities } from '@/lib/actions/propicks-radar-dca.actions';
import RadarDcaView from '@/components/proPicks/RadarDcaView';

const mockGet = vi.mocked(getRadarDcaOpportunities);

const baseItem: RadarDcaOpportunity = {
    ticker: 'BASE', name: null, sector: null, currency: 'USD',
    level: 2, level_label: '2X DCA', status: 'forming', signal_date: null,
    close: null, price_date: null, source: 'yfinance', price_verified: true,
    confirmed_level: null, confirmed_period: null, clear_price_signal: false, drawdown: null, sma_gap: null,
    change: { status: 'not_comparable', changed: null },
    formula_version: 'nico-v1', scan_date: '2026-10-30',
    quality: { passed: false, reasons: [], policy: 'quality-v1', market_cap_usd: null },
};

const resultOf = (items: RadarDcaOpportunity[], over: Partial<RadarDcaResult> = {}): RadarDcaResult => ({
    as_of: '2026-10-31', page: 1, page_size: 20, total: items.length, has_more: false,
    sectors: ['Technology'], counts_by_level: {}, coverage: { universe: 27, evaluated: 26, ok: 25, invalid: 1, stale: 0 },
    items, ...over,
});

describe('RadarDcaView: variantes de tarjeta y filtros', () => {
    beforeEach(() => {
        mockGet.mockReset();
        mockGet.mockResolvedValue(resultOf([baseItem]));
    });

    it('tarjeta mínima: sin nombre, sector, cierre ni fecha de señal no se inventa nada', async () => {
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('BASE')).toBeInTheDocument());
        expect(screen.queryByText(/Cierre/)).not.toBeInTheDocument();
        expect(screen.getByText('Sin precio válido · sin fecha de señal')).toBeInTheDocument();
    });

    it('un cero u otro cierre inválido no aparece como un precio verificado ni lo sustituye la fecha del barrido', async () => {
        const bad = [0, -1, null, Number.NaN, Number.POSITIVE_INFINITY, '0', ''];
        mockGet.mockResolvedValue(resultOf(bad.map((close, i) => ({
            ...baseItem, ticker: 'BAD' + i, close: close as number | null, level: 4,
            price_date: null, signal_date: '2026-10-29', clear_price_signal: true,
        }))));
        render(<RadarDcaView />);
        await screen.findByText('BAD0');
        for (const card of screen.getAllByRole('listitem')) {
            expect(card).toHaveTextContent('Sin precio válido');
            expect(card).toHaveTextContent('señal 29 oct 2026');
            expect(card).not.toHaveTextContent(/4X claro|Cierre|US\$|NaN|2026-10-|30 oct/);
        }
    });

    it('distingue el cierre y una señal de otro día sin atribuirles un 4X claro', async () => {
        mockGet.mockResolvedValue(resultOf([{
            ...baseItem, close: 12.5, price_date: '2026-10-29', signal_date: '2026-10-28',
            level: 4, clear_price_signal: true,
        }]));
        render(<RadarDcaView />);
        const card = await screen.findByRole('listitem');
        expect(card).toHaveTextContent('Cierre ajustado 12,50 US$ · 29 oct 2026');
        expect(card).toHaveTextContent('señal 28 oct 2026');
        expect(card).not.toHaveTextContent(/4X claro|30 oct/);
    });

    it('sin nivel no hay badge; nivel fuera de escala cae al estilo 1X', async () => {
        mockGet.mockResolvedValue(resultOf([
            { ...baseItem, ticker: 'NONULL', level: null, level_label: null },
            { ...baseItem, ticker: 'ODD', level: 99, level_label: null },
        ]));
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('ODD')).toBeInTheDocument());
        expect(screen.getByText('99X DCA')).toBeInTheDocument();
    });

    it('recorte sin etiqueta del backend: fallback RECORTE', async () => {
        mockGet.mockResolvedValue(resultOf([{ ...baseItem, ticker: 'TRIM2', level: -2, level_label: null }]));
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('RECORTE')).toBeInTheDocument());
    });

    it('confirmado sin periodo: no se pinta una línea coja de último confirmado', async () => {
        mockGet.mockResolvedValue(resultOf([{ ...baseItem, confirmed_level: 2, confirmed_period: null }]));
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('BASE')).toBeInTheDocument());
        expect(screen.queryByText(/Último confirmado/)).not.toBeInTheDocument();
    });

    it('cambio sin fecha ni niveles: marcadores — en vez de huecos', async () => {
        mockGet.mockResolvedValue(resultOf([
            { ...baseItem, change: { status: 'compared', changed: true } },
        ]));
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('Cambio —X → —X')).toBeInTheDocument());
    });

    it('filtro de sector y fuera de cartera llegan a la acción y resetean la página', async () => {
        mockGet.mockResolvedValue(resultOf([baseItem], { sectors: ['Energy', 'Technology'] }));
        render(<RadarDcaView />);
        await waitFor(() => expect(screen.getByText('BASE')).toBeInTheDocument());
        fireEvent.change(screen.getByRole('combobox', { name: 'Sector' }), { target: { value: 'Technology' } });
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            { page: 1, level: null, sector: 'Technology', outsideTracked: false, qualityClear: true, autoRelaxQuality: true },
        ));
        fireEvent.click(screen.getByRole('checkbox', { name: 'Fuera de cartera y watchlist' }));
        await waitFor(() => expect(mockGet).toHaveBeenLastCalledWith(
            { page: 1, level: null, sector: 'Technology', outsideTracked: true, qualityClear: true, autoRelaxQuality: true },
        ));
    });

    it('Anterior vuelve de la página 2 a la 1', async () => {
        mockGet.mockImplementation(async ({ page } = {}) => {
            const served = page ?? 1;
            const items = served === 1
                ? Array.from({ length: 20 }, (_, n) => ({ ...baseItem, ticker: `FIRST${n}` }))
                : [{ ...baseItem, ticker: 'LAST' }];
            return resultOf(items, { page: served, has_more: served === 1, total: 21 });
        });
        render(<RadarDcaView />);
        expect(await screen.findByText('FIRST0')).toBeInTheDocument();
        expect(screen.getByText('Página 1 · 20 por página · 21 en total')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
        expect(await screen.findByText('LAST')).toBeInTheDocument();
        expect(screen.queryByText('FIRST0')).not.toBeInTheDocument();
        expect(screen.getByText('Página 2 · 20 por página · 21 en total')).toBeInTheDocument();
        expect(mockGet).toHaveBeenLastCalledWith({ page: 2, level: null, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true });
        expect(screen.getByRole('button', { name: 'Siguiente' })).toBeDisabled();
        const previous = screen.getByRole('button', { name: 'Anterior' });
        expect(previous).toBeEnabled();
        fireEvent.click(previous);
        expect(await screen.findByText('FIRST0')).toBeInTheDocument();
        expect(screen.queryByText('LAST')).not.toBeInTheDocument();
        expect(screen.getByText('Página 1 · 20 por página · 21 en total')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Anterior' })).toBeDisabled();
        expect(mockGet).toHaveBeenLastCalledWith({ page: 1, level: null, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true });
    });
});

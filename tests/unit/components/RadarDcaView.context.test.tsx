import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RadarDcaOpportunity, RadarDcaQuery, RadarDcaResult } from '@/lib/actions/propicks-radar-dca.actions';

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock('next/link', () => ({
    default: ({ onClick, ...props }: React.ComponentProps<'a'>) => (
        <a {...props} onClick={(event) => { onClick?.(event); event.preventDefault(); }} />
    ),
}));
vi.mock('@/lib/actions/propicks-radar-dca.actions', () => ({ getRadarDcaOpportunities: vi.fn() }));

import { getRadarDcaOpportunities } from '@/lib/actions/propicks-radar-dca.actions';
import { LocaleProvider } from '@/lib/i18n/client';
import RadarDcaView from '@/components/proPicks/RadarDcaView';

const read = vi.mocked(getRadarDcaOpportunities);
const url = '/propicks?tab=oportunidades&origin=discovery#radar';
const initial = location.href;
const item = (ticker: string): RadarDcaOpportunity => ({
    ticker, name: null, sector: 'Energy', currency: null, level: 4, level_label: '4X DCA', status: 'forming',
    signal_date: null, close: null, price_date: null, source: null, price_verified: null,
    confirmed_level: null, confirmed_period: null, clear_price_signal: false,
    change: { status: 'history_pending', changed: null }, formula_version: 'fixture', scan_date: '2026-07-14', drawdown: null, sma_gap: null, quality: null,
});
function result(query: RadarDcaQuery = {}): RadarDcaResult {
    const page = query.page ?? 1;
    return {
        as_of: '2026-07-14', page, page_size: 2, total: 4, has_more: page === 1,
        sectors: query.sector ? [query.sector] : ['Energy', 'Real Estate'], counts_by_level: {},
        coverage: { universe: 8, evaluated: 8, ok: 4, invalid: 0, stale: 0 },
        items: [item('FIRST' + page), item('SECOND' + page)],
    };
}
beforeEach(() => {
    window.history.replaceState(null, '', url);
    read.mockReset().mockImplementation(async query => result(query));
});
afterEach(() => {
    cleanup();
    window.history.replaceState(null, '', initial);
});

describe('oportunidades DCA: contexto de consulta', () => {
    it.each(['es', 'en'] as const)('página, cuatro filtros y foco de la ficha vuelven sin repetir la lectura (%s)', async (locale) => {
        const panel = () => render(<LocaleProvider locale={locale}><RadarDcaView /></LocaleProvider>);
        const first = panel();
        await screen.findByText('FIRST1');
        const [level, sector] = screen.getAllByRole('combobox');
        fireEvent.change(level, { target: { value: '4' } });
        fireEvent.change(sector, { target: { value: 'Real Estate' } });
        // Calidad clara ya viene marcada por defecto; solo se marca fuera
        // de cartera (primer checkbox).
        fireEvent.click(screen.getAllByRole('checkbox')[0]);
        const next = await screen.findByRole('button', { name: /Siguiente|Next/i });
        next.focus();
        fireEvent.click(next);
        await waitFor(() => expect(screen.getByRole('link', { name: 'FIRST2' })).toHaveFocus(), { timeout: 5_000 });
        expect(location.search).toContain('dcaPage=2');
        expect(location.search).toContain('origin=discovery');
        expect(location.hash).toBe('#radar');
        const company = screen.getByRole('link', { name: 'SECOND2' });
        expect(company).toHaveAttribute('href', '/research/SECOND2');
        fireEvent.click(company);
        first.unmount();
        read.mockClear();
        panel();
        await waitFor(() => expect(screen.getByRole('link', { name: 'SECOND2' })).toHaveFocus(), { timeout: 5_000 });
        expect(read).toHaveBeenCalledTimes(1);
        expect(read).toHaveBeenCalledWith({ page: 2, level: 4, sector: 'Real Estate', outsideTracked: true, qualityClear: true, autoRelaxQuality: true });
        const selectors = screen.getAllByRole('combobox');
        expect(selectors[0]).toHaveValue('4');
        expect(selectors[1]).toHaveValue('Real Estate');
        for (const box of screen.getAllByRole('checkbox')) expect(box).toBeChecked();
        fireEvent.change(selectors[1], { target: { value: '' } });
        await screen.findByText('FIRST1');
        expect(location.search).not.toContain('dcaSector');
        expect(location.search).not.toContain('dcaPage');
        fireEvent.change(selectors[0], { target: { value: '' } });
        fireEvent.click(screen.getAllByRole('checkbox')[0]);
        await screen.findByText('FIRST1');
        expect(location.pathname + location.search + location.hash).toBe(url);
    });

    it('mantiene consulta y foco tras reintento sin elegir otra página', async () => {
        window.history.replaceState(null, '', '/propicks?tab=oportunidades&dcaPage=2&dcaLevel=3&dcaSector=Energy');
        read.mockRejectedValueOnce(new Error('fixture'));
        render(<RadarDcaView />);
        fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(screen.getByRole('link', { name: 'FIRST2' })).toHaveFocus(), { timeout: 5_000 });
        expect(read).toHaveBeenCalledTimes(2);
        expect(read.mock.calls[0]).toEqual(read.mock.calls[1]);
        expect(read.mock.calls[1][0]).toMatchObject({ page: 2, level: 3, sector: 'Energy' });
    });

    it('al acotar una página fuera de rango, Anterior parte de la página servida', async () => {
        window.history.replaceState(null, '', '/propicks?tab=oportunidades&dcaPage=99');
        read.mockImplementation(async query => result({ ...query, page: Math.min(query?.page ?? 1, 2) }));
        render(<RadarDcaView />);
        expect(await screen.findByText('FIRST2')).toBeInTheDocument();
        expect(read).toHaveBeenLastCalledWith({ page: 99, level: null, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true });
        expect(screen.getByText('Página 2 · 2 por página · 4 en total')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Siguiente' })).toBeDisabled();
        const previous = screen.getByRole('button', { name: 'Anterior' });
        expect(previous).toBeEnabled();
        fireEvent.click(previous);
        expect(await screen.findByText('FIRST1')).toBeInTheDocument();
        expect(screen.queryByText('FIRST2')).not.toBeInTheDocument();
        expect(read).toHaveBeenLastCalledWith({ page: 1, level: null, sector: null, outsideTracked: false, qualityClear: true, autoRelaxQuality: true });
        expect(location.search).not.toContain('dcaPage');
    });

    it('rechaza números inválidos y no interpreta cualquier bandera como verdadera', async () => {
        window.history.replaceState(null, '', '/propicks?tab=oportunidades&dcaLevel=0&dcaPage=1e6&dcaQuality=0&dcaOutside=no&dcaSector=%20');
        render(<RadarDcaView />);
        await screen.findByText('FIRST1');
        expect(read).toHaveBeenCalledWith({ page: 1, level: null, sector: null, qualityClear: false, outsideTracked: false });
        expect(screen.getByRole('link', { name: 'FIRST1' })).not.toHaveFocus();
    });
});

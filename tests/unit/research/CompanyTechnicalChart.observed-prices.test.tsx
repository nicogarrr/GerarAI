import { act, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import { getCompanyChartHistory } from '@/lib/actions/company-chart.actions';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: vi.fn() }));
// Canvas geometry is covered in the browser, not in jsdom.
vi.mock('lightweight-charts', () => ({ createChart: () => { throw new Error('no canvas in jsdom'); } }));

const { loadChartEngine } = vi.hoisted(() => ({ loadChartEngine: vi.fn(async () => ({ createChart: () => { throw new Error('no canvas in jsdom'); } })) }));
vi.mock('@/components/research/technical-chart-chunks', () => ({ loadChartEngine, CHART_LOAD_LIMIT_MS: 15_000 }));

const history = Array.from({ length: 60 }, (_, i) => ({
    date: new Date(Date.UTC(2026, 7, 29 + i)).toISOString().slice(0, 10),
    open: 100 + i, high: 103 + i, low: 99 + i, close: 102 + i, volume: null,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'AAPL', name: 'Fixture', exchange: 'NASDAQ', currency: 'USD',
    history, historyCurrency: 'USD', historySource: 'Fixture local', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};

describe('daily price finality is not provided by the candle contract', () => {
    beforeEach(() => {
        vi.mocked(getCompanyChartHistory).mockResolvedValue({
            bars: [], source: null, resolution: 'D', currency: null,
        });
    });
    it.each(['2026-10-27T17:45:00Z', '2026-10-28T08:00:00Z'])(
        'does not invent a confirmed close based on the clock (%s)', (now) => {
            vi.spyOn(Date, 'now').mockReturnValue(Date.parse(now));
            render(<CompanyTechnicalChart snapshot={snapshot} />);
            const reading = screen.getByTestId('technical-reading');
            expect(reading).toHaveTextContent('Precios diarios observados hasta');
            expect(reading).toHaveTextContent('Último precio diario');
            expect(reading).toHaveTextContent('no confirma el cierre de la última vela');
            expect(reading).toHaveTextContent('La lectura técnica y los niveles son provisionales');
            expect(reading).not.toHaveTextContent('Pivotes de referencia de la última vela');
            expect(reading).not.toHaveTextContent('Cierres diarios hasta');
            expect(reading).not.toHaveTextContent('Niveles clave del día');
            expect(reading).toHaveTextContent('Niveles de retroceso');
        },
    );
    it('does not claim an observed last price or provisional bar when there are no bars', () => {
        render(<CompanyTechnicalChart snapshot={{ ...snapshot, history: [] }} />);
        expect(screen.getByTestId('technical-reading')).not.toHaveTextContent('Precios diarios observados hasta');
        expect(screen.getByTestId('technical-reading')).not.toHaveTextContent('Último precio diario');
    });

    it('pide el rango remoto cuando la serie local no alcanza para 1M', async () => {
        vi.mocked(getCompanyChartHistory).mockResolvedValue({
            bars: history, source: 'Yahoo Finance', resolution: 'D', currency: 'USD',
        });
        render(<CompanyTechnicalChart snapshot={{ ...snapshot, history: [history[0]] }} />);
        await waitFor(() => expect(getCompanyChartHistory).toHaveBeenCalledWith('AAPL', '1M'));
    });
});


it('the chart engine has its own bounded load after the outer chunk has arrived', async () => {
    vi.useFakeTimers();
    try {
        loadChartEngine.mockImplementationOnce(() => new Promise(() => {}));
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await act(() => vi.advanceTimersByTimeAsync(14_999));
        expect(screen.queryByRole('button', { name: 'Recargar la página' })).not.toBeInTheDocument();
        await act(() => vi.advanceTimersByTimeAsync(1));
        expect(screen.getByRole('button', { name: 'Recargar la página' })).toBeVisible();
    } finally { vi.useRealTimers(); }
});

/**
 * Lote 34 de cobertura frontend (components): research/CompanyTechnicalChart.
 * Baseline medido: 154/229 (67%) con sus suites importadoras en origin/main.
 * Pines: la linea de objetivo (pura) y el camino remoto de rangos (exito,
 * error, reintento, «Desde compra»).
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart, { fairValuePriceLine, targetPriceLine } from '@/components/research/CompanyTechnicalChart';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { getCompanyChartHistory } from '@/lib/actions/company-chart.actions';
import { LocaleProvider } from '@/lib/i18n/client';

const captured = vi.hoisted(() => ({
    events: { events: [], averageCost: null as number | null, firstBuyDate: '2025-08-29' as string | null,
        holdingNotice: null as string | null, eventsNotice: null as string | null,
        target: null as number | null, targetCurrency: 'USD' as string | null },
}));
vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: vi.fn() }));
vi.mock('@/lib/research/chart-events-fetch', () => ({ fetchChartEvents: vi.fn(async () => captured.events) }));
vi.mock('lightweight-charts', () => {
    const stub = (): unknown => new Proxy({}, { get: (_t, key) => (key === 'then' ? undefined : vi.fn(() => stub())) });
    return {
        AreaSeries: 'Area', LineSeries: 'Line', CandlestickSeries: 'Candlestick', HistogramSeries: 'Histogram',
        LineStyle: { Dashed: 2 }, ColorType: { Solid: 'solid' },
        createSeriesMarkers: () => stub(),
        createChart: () => new Proxy({}, { get: (_t, key) => (key === 'then' ? undefined : vi.fn(() => stub())) }),
    };
});

const history = Array.from({ length: 40 }, (_, i) => ({
    date: new Date(Date.UTC(2026, 7, 29 + i)).toISOString().slice(0, 10),
    open: 100 + i, high: 103 + i, low: 99 + i, close: 102 + i, volume: 1000 + i,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'AAPL', name: 'Fixture', exchange: 'NASDAQ', currency: 'USD',
    history, historyCurrency: 'USD', historySource: 'Fixture local', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};
const remote5d = {
    currency: 'USD',
    bars: Array.from({ length: 30 }, (_, i) => ({
        date: new Date(Date.UTC(2026, 8, 1, 9 + i)).toISOString(),
        open: 200, high: 201, low: 199, close: 200 + i * 0.1, volume: 500,
    })),
};
const t = (key: string, vars?: Record<string, string | number>) =>
    key + (vars ? ` ${JSON.stringify(vars)}` : '');
const fmt2: Parameters<typeof targetPriceLine>[3] = { formatNumber: (v) => (v as number).toFixed(2) };

beforeAll(() => {
    if (typeof window.matchMedia !== 'function') {
        window.matchMedia = ((query: string) => ({ matches: false, media: query, onchange: null,
            addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {},
            removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
    }
});
beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(getCompanyChartHistory).mockReset();
    captured.events = { events: [], averageCost: null, firstBuyDate: '2025-08-29',
        holdingNotice: null, eventsNotice: null, target: null, targetCurrency: 'USD' };
});

describe('targetPriceLine: la etiqueta declara la distancia y su color el sentido', () => {
    it('sin distancia -> etiqueta plana sin narrowLabel ni color de eje', () => {
        expect(targetPriceLine(150, null, t, fmt2)).toEqual({
            label: 'research.chart.lineTarget', narrowLabel: '', price: 150, color: 'target' });
    });
    it('potencial positivo -> signo + y eje verde; precio sobre el objetivo -> rojo; cero -> sin color', () => {
        const up = targetPriceLine(150, 52.18, t, fmt2);
        expect(up.label).toBe('research.chart.lineTargetDistance {"distance":"research.chart.fibRatio {\\"value\\":\\"+52.18\\"}"}'
            .replace('\\', '\\'));
        expect(up.narrowLabel).toBe('research.chart.fibRatio {"value":"+52.18"}');
        expect(up.axisLabelColor).toBe('upside');
        expect(targetPriceLine(150, -5, t, fmt2).axisLabelColor).toBe('downside');
        expect(targetPriceLine(150, 0, t, fmt2).axisLabelColor).toBeUndefined();
        // Distancia negativa: sin signo + inventado.
        expect(targetPriceLine(150, -5, t, fmt2).narrowLabel).toContain('-5.00');
    });
});

describe('fairValuePriceLine: valor justo canónico con procedencia y distancia', () => {
    it('declara la fuente (tesis/motor) y el sentido; sin distancia, etiqueta plana', () => {
        const up = fairValuePriceLine(180, 'Tesis publicada v3', 20, t, fmt2);
        expect(up.price).toBe(180);
        expect(up.label).toContain('research.chart.lineFairValueDistance');
        expect(up.label).toContain('Tesis publicada v3');
        expect(up.axisLabelColor).toBe('upside');
        expect(fairValuePriceLine(90, 'Motor de valoración (orientativo) · valor esperado', -10, t, fmt2).axisLabelColor).toBe('downside');
        const flat = fairValuePriceLine(100, 'Tesis publicada v3', null, t, fmt2);
        expect(flat.label).toContain('research.chart.lineFairValue');
        expect(flat.narrowLabel).toBe('');
        expect(flat.axisLabelColor).toBeUndefined();
    });
});

describe('camino remoto de rangos: 5D/1D/5A/Máx no salen de la serie local', () => {
    it('5D pide al proveedor, muestra «Cargando rango 5D» y pinta velas horarias al resolver', async () => {
        let release!: (v: unknown) => void;
        vi.mocked(getCompanyChartHistory).mockReturnValueOnce(
            new Promise((r) => { release = r; }) as never);
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        fireEvent.click(screen.getByRole('button', { name: '5D' }));
        // Estado de carga pineado: mientras el proveedor no responde, se anuncia el rango.
        expect(await screen.findByText('Cargando rango 5D')).toBeInTheDocument();
        expect(getCompanyChartHistory).toHaveBeenCalledWith('AAPL', '5D');
        release(remote5d);
        await waitFor(() => expect(screen.getByText(/velas horarias/)).toBeInTheDocument());
        expect(screen.queryByText('Cargando rango 5D')).not.toBeInTheDocument();
    });
    it('error del proveedor -> aviso role=alert y reintento al pulsar el mismo rango', async () => {
        vi.mocked(getCompanyChartHistory)
            .mockRejectedValueOnce(new Error('proveedor caido'))
            .mockResolvedValueOnce(remote5d as never);
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        fireEvent.click(screen.getByRole('button', { name: '5D' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo cargar este rango');
        // En error el boton del rango activo NO esta deshabilitado: reintenta.
        fireEvent.click(screen.getByRole('button', { name: '5D' }));
        await waitFor(() => expect(getCompanyChartHistory).toHaveBeenCalledTimes(2));
        await waitFor(() => expect(screen.getByText(/velas horarias/)).toBeInTheDocument());
    });
    it.each([
        ['es', 'El historial está temporalmente limitado.', 'Ya puedes reintentar este rango.', 'Reintentar'],
        ['en', 'Historical prices are temporarily limited.', 'You can retry this range now.', 'Retry'],
    ] as const)('la pausa se respeta al cambiar a otro rango remoto y termina sin recargar (%s)', async (locale, waiting, ready, retryLabel) => {
        vi.useFakeTimers();
        try {
            vi.mocked(getCompanyChartHistory)
                .mockResolvedValueOnce({ bars: [], source: null, currency: null, resolution: '60', retryAt: Date.now() + 7000 } as never)
                .mockResolvedValueOnce(remote5d as never);
            const view = render(<LocaleProvider locale={locale}><CompanyTechnicalChart snapshot={snapshot} /></LocaleProvider>);
            try {
                await act(async () => { fireEvent.click(screen.getByRole('button', { name: '5D' })); });
                expect(screen.getByText(waiting)).toBeInTheDocument();
                expect(screen.getByRole('button', { name: retryLabel })).toBeDisabled();
                await act(async () => { fireEvent.click(screen.getByRole('button', { name: '1D' })); });
                expect(screen.getByText(waiting)).toBeInTheDocument();
                expect(getCompanyChartHistory).toHaveBeenCalledExactlyOnceWith('AAPL', '5D');
                await act(() => vi.advanceTimersByTimeAsync(6999));
                expect(screen.getByRole('button', { name: retryLabel })).toBeDisabled();
                await act(() => vi.advanceTimersByTimeAsync(1));
                expect(screen.getByText(ready)).toBeInTheDocument();
                expect(getCompanyChartHistory).toHaveBeenCalledTimes(1);
                await act(async () => { fireEvent.click(screen.getByRole('button', { name: retryLabel })); });
                expect(getCompanyChartHistory).toHaveBeenLastCalledWith('AAPL', '1D');
                expect(getCompanyChartHistory).toHaveBeenCalledTimes(2);
            } finally { view.unmount(); }
        } finally { vi.useRealTimers(); }
    });

    it('con barras del snapshot y pausa vigente, no consulta al abrir otro tramo', async () => {
        const view = render(<CompanyTechnicalChart snapshot={{ ...snapshot, historyRetryAt: Date.now() + 30_000 }} />);
        expect(screen.getByText('El historial está temporalmente limitado.')).toBeInTheDocument();
        expect(screen.getByTestId('technical-price-canvas')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: '5D' }));
        expect(screen.getByRole('button', { name: 'Reintentar' })).toBeDisabled();
        expect(getCompanyChartHistory).not.toHaveBeenCalled();
        view.unmount();
    });

    it('pinta las velas remotas reutilizadas durante la pausa y no duplica la lectura al cambiar de rango', async () => {
        vi.mocked(getCompanyChartHistory).mockResolvedValueOnce({ ...remote5d, retryAt: Date.now() + 30_000 } as never);
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        fireEvent.click(screen.getByRole('button', { name: '5D' }));
        expect(await screen.findByText('El historial está temporalmente limitado.')).toBeInTheDocument();
        expect(screen.getByText(/velas horarias/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: '1D' }));
        expect(screen.queryByText(/velas horarias/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: '5D' }));
        expect(screen.getByText(/velas horarias/)).toBeInTheDocument();
        expect(getCompanyChartHistory).toHaveBeenCalledExactlyOnceWith('AAPL', '5D');
    });

    it('«Desde compra» existe solo con firstBuyDate y salta al rango Máx', async () => {
        vi.mocked(getCompanyChartHistory).mockResolvedValueOnce(remote5d as never);
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        const sinceBuy = await screen.findByRole('button', { name: 'Desde compra' });
        fireEvent.click(sinceBuy);
        await waitFor(() => expect(getCompanyChartHistory).toHaveBeenCalledWith('AAPL', 'Máx'));
        await waitFor(() => expect(screen.getByText(/Máximo disponible del proveedor/)).toBeInTheDocument());
    });
});

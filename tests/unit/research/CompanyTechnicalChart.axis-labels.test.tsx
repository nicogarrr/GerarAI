import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

// Auditoría 8, hallazgo 4 (escritorio): la línea de 1M quedaba en una banda
// central con el eje más ancho que los datos, las burbujas numeradas tapaban
// la línea, las etiquetas R1/R2/S1/S2 se apilaban en el borde derecho y la
// lista de eventos era interminable (esta última se cubre en
// price-events-panel.test.tsx).
type PriceLineOpts = { price: number; title: string; color: string; axisLabelColor?: string; axisLabelTextColor?: string; axisLabelVisible?: boolean };
const captured = vi.hoisted(() => ({
    chartOpts: null as Record<string, unknown> | null,
    timeScaleCalls: [] as Array<{ method: string; arg?: unknown }>,
    markerSets: [] as Array<{ which: string; rows: unknown[] }>,
    markerCreated: 0,
    priceLines: [] as PriceLineOpts[],
    data: {} as Record<string, unknown[]>,
}));
const remoteHistory = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: remoteHistory }));
vi.mock('@/lib/research/chart-events-fetch', () => ({
    fetchChartEvents: vi.fn(async () => ({
        events: [{ id: 'news-1', date: '2026-10-20', kind: 'news', title: 'Noticia', detail: null, source: 'Fuente', source_url: null }],
        averageCost: null, firstBuyDate: null, target: 241.5, targetCurrency: 'USD',
    })),
}));
vi.mock('lightweight-charts', () => {
    const stub = (): unknown => new Proxy({}, { get: (_t, key) => (key === 'then' ? undefined : vi.fn(() => stub())) });
    const seriesStub = (kind: string): unknown => new Proxy({}, { get: (_t, key) => {
        if (key === 'then') return undefined;
        if (key === 'setData') return (rows: unknown[]) => { captured.data[kind] = rows; };
        if (key === 'createPriceLine') return (opts: PriceLineOpts) => { captured.priceLines.push(opts); return stub(); };
        return vi.fn(() => stub());
    } });
    return {
        AreaSeries: 'Area', LineSeries: 'Line', CandlestickSeries: 'Candlestick', HistogramSeries: 'Histogram', LineStyle: { Dashed: 2 }, ColorType: { Solid: 'solid' },
        createSeriesMarkers: () => {
            // El gráfico crea primero los marcadores de la línea y luego los
            // de las velas; el contador se reinicia en cada createChart.
            const which = captured.markerCreated === 0 ? 'line' : 'candles';
            captured.markerCreated += 1;
            return { setMarkers: (rows: unknown[]) => { captured.markerSets.push({ which, rows }); } };
        },
        createChart: (_el: unknown, opts: Record<string, unknown>) => {
            captured.chartOpts = opts;
            captured.markerCreated = 0;
            const timeScale = {
                applyOptions: (arg: unknown) => { captured.timeScaleCalls.push({ method: 'applyOptions', arg }); },
                fitContent: () => { captured.timeScaleCalls.push({ method: 'fitContent' }); },
                setVisibleLogicalRange: (arg: unknown) => { captured.timeScaleCalls.push({ method: 'setVisibleLogicalRange', arg }); },
            };
            return new Proxy({}, { get: (_t, key) => {
                if (key === 'timeScale') return () => timeScale;
                if (key === 'addSeries') return (kind: string, o: Record<string, unknown>, pane?: number) => seriesStub(kind);
                if (key === 'panes') return () => [stub(), stub()];
                if (key === 'then') return undefined;
                return vi.fn(() => stub());
            } });
        },
    };
});

// 60 sesiones 29-ago..27-oct-2026, cierre 102+i; 1M recorta a 32 barras
// (26-sep..27-oct). Última vela: O159 H162 L158 C161.
const history = Array.from({ length: 60 }, (_, i) => ({
    date: new Date(Date.UTC(2026, 7, 29 + i)).toISOString().slice(0, 10),
    open: 100 + i, high: 103 + i, low: 99 + i, close: 102 + i, volume: 1000 + i,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'AAPL', name: 'Fixture', exchange: 'NASDAQ', currency: 'USD',
    history, historyCurrency: 'USD', historySource: 'Fixture local', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};

// Pivotes de la última vela: P=(162+158+161)/3=160,33; span=4.
const pivots = { R2: 164.33333333333334, R1: 162.66666666666666, S1: 158.66666666666666, S2: 156.33333333333334 };
const lineFor = (price: number) => captured.priceLines.filter((line) => Math.abs(line.price - price) < 1e-9).at(-1);

function contrast(a: string, b: string) {
    // Acepta tanto '#rrggbb' como 'rgb(...)' / 'rgba(...)': el adaptador de
    // colores (chart-colors) entrega cadenas sRGB enteras y la guarda debe
    // medir el color RESUELTO, no dar NaN y dejar de verificar el umbral.
    const channels = (color: string): [number, number, number] => {
        const rgbMatch = /^rgba?\(\s*(\d{1,3})[,\s]+(\d{1,3})[,\s]+(\d{1,3})/.exec(color.trim());
        if (rgbMatch) return [Number(rgbMatch[1]), Number(rgbMatch[2]), Number(rgbMatch[3])];
        const hex = color.trim().replace(/^#/, '');
        if (!/^[0-9a-fA-F]{6}$/.test(hex)) throw new Error(`formato de color no soportado: ${color}`);
        return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];
    };
    const luminance = (color: string) => {
        const [r, g, b] = channels(color).map((v) => {
            const c = v / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

describe('CompanyTechnicalChart: gráfico de la ficha en escritorio (auditoría 8, hallazgo 4)', () => {
    beforeAll(() => {
        window.matchMedia = ((query: string) => ({ matches: true, media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
        // jsdom sin ResizeObserver real: el gráfico arranca en ancho (narrow=false).
        globalThis.ResizeObserver = class { constructor(_cb: ResizeObserverCallback) {} observe() {} unobserve() {} disconnect() {} } as typeof ResizeObserver;
    });
    beforeEach(() => {
        captured.chartOpts = null; captured.timeScaleCalls = []; captured.markerSets = []; captured.markerCreated = 0; captured.priceLines = []; captured.data = {};
    });

    it('ciñe el eje X al tramo con datos: 32 barras de 1M, sin hueco a la derecha', async () => {
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect((captured.data.Area as unknown[] | undefined)?.length).toBe(32));
        const timeScale = (captured.chartOpts?.timeScale ?? {}) as Record<string, unknown>;
        expect(timeScale.rightOffset).toBe(2);
        const clamp = captured.timeScaleCalls.filter((call) => call.method === 'setVisibleLogicalRange').at(-1);
        expect(clamp?.arg).toEqual({ from: -0.5, to: 31.5 });
    });

    it('mantiene los extremos legibles y suficiente contraste sobre el fondo y los niveles', async () => {
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(lineFor(241.5)).toBeDefined());
        // Calibracion del parser: pares conocidos en HEX y en RGB deben dar
        // el mismo veredicto (negro/blanco = 21:1) y un formato invalido
        // rompe la prueba en vez de medir NaN.
        expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
        expect(contrast('rgb(0, 0, 0)', 'rgb(255, 255, 255)')).toBeCloseTo(21, 5);
        expect(contrast('rgb(16, 16, 16)', '#101010')).toBeCloseTo(1, 5);
        expect(() => contrast('red', '#101010')).toThrow();
        const opts = captured.chartOpts!;
        const layout = opts.layout as { textColor: string; fontSize: number };
        expect(contrast(layout.textColor, '#101010')).toBeGreaterThanOrEqual(4.5);
        expect(layout.fontSize).toBeGreaterThanOrEqual(12);
        expect(opts.timeScale).toMatchObject({ fixLeftEdge: true, fixRightEdge: true, minBarSpacing: 0.001 });
        expect(opts.rightPriceScale).toMatchObject({ entireTextOnly: true });
        for (const line of captured.priceLines) {
            expect(contrast(line.axisLabelTextColor!, line.axisLabelColor ?? line.color)).toBeGreaterThanOrEqual(4.5);
        }
    });

    it('las burbujas van debajo de la línea y el toggle las quita del todo', async () => {
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(captured.markerSets.some((set) => set.which === 'line' && set.rows.length === 1)).toBe(true));
        const lineMarkers = captured.markerSets.filter((set) => set.which === 'line').at(-1)!;
        expect((lineMarkers.rows[0] as Record<string, unknown>).position).toBe('belowBar');
        const toggle = screen.getByRole('button', { name: 'Eventos en el gráfico' });
        expect(toggle.getAttribute('aria-pressed')).toBe('true');
        fireEvent.click(toggle);
        await waitFor(() => expect(captured.markerSets.filter((set) => set.which === 'line').at(-1)?.rows).toEqual([]));
        expect(toggle.getAttribute('aria-pressed')).toBe('false');
    });

    it('las etiquetas R1/R2/S1/S2 no se solapan: con el objetivo lejos, R2 y S1 pierden la etiqueta pero la línea del objetivo la conserva', async () => {
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(lineFor(241.5)).toBeDefined());
        // Rango visible 99..241,5: separación mínima 5,7 $. R1 (a 1,67 $ del
        // cierre 161) se rotula; R2 (a 1,67 $ de R1) y S1 (a 4 $ de R1) no;
        // S2 (a 6,34 $ de R1) sí. Las cuatro líneas se dibujan igual.
        expect(lineFor(pivots.R2)?.axisLabelVisible).toBe(false);
        expect(lineFor(pivots.R1)?.axisLabelVisible).toBe(true);
        expect(lineFor(pivots.S1)?.axisLabelVisible).toBe(false);
        expect(lineFor(pivots.S2)?.axisLabelVisible).toBe(true);
        expect(lineFor(241.5)?.axisLabelVisible).toBe(true);
        expect(captured.priceLines.filter((line) => [pivots.R2, pivots.R1, pivots.S1, pivots.S2].some((p) => Math.abs(line.price - p) < 1e-9)).length).toBeGreaterThan(0);
    });
});

describe('pickAxisLabels', () => {
    it('rotula todo sin separación mínima y nada con precios idénticos', async () => {
        const { pickAxisLabels } = await import('@/components/research/CompanyTechnicalChart');
        expect(pickAxisLabels([10, 20, 30], 20, 0)).toEqual([true, true, true]);
        expect(pickAxisLabels([10, 10, 20], 10, 0)).toEqual([true, false, true]);
        expect(pickAxisLabels([10, 11, 20], 10, 5)).toEqual([true, false, true]);
    });
});

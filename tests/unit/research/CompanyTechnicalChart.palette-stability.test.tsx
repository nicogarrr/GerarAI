// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';

import { toSrgb } from '@/lib/charts/chart-colors';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

vi.mock('@/lib/research/chart-events-fetch', () => ({
    fetchChartEvents: vi.fn(async () => ({
        events: [], averageCost: null, firstBuyDate: null, holdingNotice: null,
        eventsNotice: null, target: null, targetCurrency: null, fairValue: null,
    })),
}));

const counts = { setData: 0, setMarkers: 0, applyOptions: 0 };
let crosshairHandler: ((param: unknown) => void) | null = null;

function seriesStub() {
    return {
        setData: vi.fn(() => { counts.setData += 1; }),
        applyOptions: vi.fn(() => { counts.applyOptions += 1; }),
        createPriceLine: vi.fn(() => ({})),
        removePriceLine: vi.fn(),
        priceToCoordinate: vi.fn(() => 100),
    };
}

vi.mock('@/components/research/technical-chart-chunks', () => ({
    CHART_LOAD_LIMIT_MS: 5000,
    loadChartEngine: async () => ({
        ColorType: { Solid: 'solid' },
        LineStyle: { Dashed: 2 },
        AreaSeries: 'Area', CandlestickSeries: 'Candlestick', HistogramSeries: 'Histogram',
        createSeriesMarkers: () => ({ setMarkers: vi.fn(() => { counts.setMarkers += 1; }) }),
        createChart: () => ({
            addSeries: vi.fn(() => seriesStub()),
            panes: vi.fn(() => [{ setStretchFactor: vi.fn() }, { setStretchFactor: vi.fn() }]),
            subscribeClick: vi.fn(),
            subscribeCrosshairMove: vi.fn((handler: (param: unknown) => void) => { crosshairHandler = handler; }),
            applyOptions: vi.fn(() => { counts.applyOptions += 1; }),
            timeScale: vi.fn(() => ({ applyOptions: vi.fn(), fitContent: vi.fn(), setVisibleLogicalRange: vi.fn() })),
            setCrosshairPosition: vi.fn(),
            remove: vi.fn(),
        }),
    }),
}));

const history = Array.from({ length: 40 }, (_, i) => ({
    date: new Date(Date.UTC(2026, 9, 1 + i)).toISOString().slice(0, 10),
    open: 100 + i, high: 103 + i, low: 99 + i, close: 102 + i, volume: 1000 + i,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'AAPL', name: 'Fixture', exchange: 'NASDAQ', currency: 'USD',
    history, historyCurrency: 'USD', historySource: 'Fixture local', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};

describe('toSrgb', () => {
    it('convierte hex (fallback de montaje) a rgb, nunca a negro', () => {
        expect(toSrgb('#14b8a6')).toBe('rgb(20, 184, 166)');
        expect(toSrgb('#a1a1aa')).toBe('rgb(161, 161, 170)');
        expect(toSrgb('#2dd4bf80')).toBe('rgba(45, 212, 191, 0.502)');
        expect(toSrgb('rgb(45, 212, 191)')).toBe('rgb(45, 212, 191)');
        expect(toSrgb('rgba(45, 212, 191, 0.35)')).toBe('rgba(45, 212, 191, 0.35)');
        expect(toSrgb('transparent')).toBe('transparent');
    });
});

describe('estabilidad de paleta del grafico tecnico', () => {
    beforeAll(() => {
        if (typeof window.matchMedia !== 'function') {
            window.matchMedia = ((query: string) => ({ matches: false, media: query, onchange: null,
                addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {},
                removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
        }
    });
    beforeEach(() => {
        counts.setData = 0; counts.setMarkers = 0; counts.applyOptions = 0;
        crosshairHandler = null;
    });

    it('mover el cursor NO reenvia setData/setMarkers ni reaplica opciones si la paleta no cambia', async () => {
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await vi.waitFor(() => expect(counts.setData).toBeGreaterThan(0), { timeout: 5000 });
        await vi.waitFor(() => expect(crosshairHandler).not.toBeNull(), { timeout: 5000 });
        // Efectos iniciales asentados: referencia de contadores tras el arranque.
        await new Promise((resolve) => setTimeout(resolve, 50));
        const settled = { ...counts };
        for (let i = 0; i < 5; i += 1) {
            crosshairHandler!({ time: history[10].date });
        }
        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(counts.setData, 'setData reenviado al mover el cursor').toBe(settled.setData);
        expect(counts.setMarkers, 'setMarkers reenviado al mover el cursor').toBe(settled.setMarkers);
        expect(counts.applyOptions, 'applyOptions reenviado al mover el cursor').toBe(settled.applyOptions);
    });
});

import { render, screen, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';

// Auditoría ficha 17-dic-2026: las velas de Londres se normalizan de
// peniques (GBp) a libras (GBP) ÷100, pero objetivo, valor justo y coste
// medio llegaban en la unidad de su fuente: objetivo/valor justo en GBp
// se perdían (código distinto) y el coste medio, sin divisa en el
// contrato, se pintaba ×100 sobre la escala en libras. General para
// GBp/ZAc/ILa, no un parche por ticker.
type PriceLineOpts = { price: number; title: string };
const captured = vi.hoisted(() => ({
    priceLines: [] as PriceLineOpts[],
    events: null as null | Record<string, unknown>,
}));
vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: vi.fn() }));
vi.mock('@/lib/research/chart-events-fetch', () => ({
    fetchChartEvents: vi.fn(async () => captured.events),
}));
vi.mock('lightweight-charts', () => {
    const stub = (): unknown => new Proxy({}, { get: (_t, key) => (key === 'then' ? undefined : vi.fn(() => stub())) });
    const seriesStub = (): unknown => new Proxy({}, { get: (_t, key) => {
        if (key === 'then') return undefined;
        if (key === 'createPriceLine') return (opts: PriceLineOpts) => { captured.priceLines.push(opts); return stub(); };
        if (key === 'priceToCoordinate') return () => null;
        return vi.fn(() => stub());
    } });
    return {
        AreaSeries: 'Area', LineSeries: 'Line', CandlestickSeries: 'Candlestick', HistogramSeries: 'Histogram',
        LineStyle: { Dashed: 2 }, ColorType: { Solid: 'solid' },
        createSeriesMarkers: () => stub(),
        createChart: () => new Proxy({}, { get: (_t, key) => {
            if (key === 'addSeries') return () => seriesStub();
            if (key === 'panes') return () => [stub(), stub()];
            if (key === 'then') return undefined;
            return vi.fn(() => stub());
        } }),
    };
});

// 60 sesiones en peniques: cierre 702p → 761p (7,02 £ → 7,61 £).
const history = Array.from({ length: 60 }, (_, i) => ({
    date: new Date(Date.UTC(2026, 7, 29 + i)).toISOString().slice(0, 10),
    open: 700 + i, high: 703 + i, low: 699 + i, close: 702 + i, volume: 1000 + i,
}));
const snapshot: CompanyMarketSnapshot = {
    ticker: 'HSBA.L', name: 'Fixture Londres', exchange: 'LSE', currency: 'GBp',
    history, historyCurrency: 'GBp', historySource: 'Fixture local', status: 'available',
    quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null,
        previousClose: null, priceAsOf: null, priceKind: null },
};

describe('CompanyTechnicalChart: líneas de precio en subunidad (GBp→GBP)', () => {
    beforeAll(() => {
        if (typeof window.matchMedia !== 'function') {
            window.matchMedia = ((query: string) => ({ matches: false, media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
        }
    });
    beforeEach(() => { captured.priceLines = []; });

    it('coste medio, objetivo y valor justo en peniques se pintan en libras, no ×100 ni se pierden', async () => {
        captured.events = {
            events: [], averageCost: 650, averageCostCurrency: 'GBp', firstBuyDate: null,
            holdingNotice: null, eventsNotice: null,
            target: 900, targetCurrency: 'GBp',
            fairValue: { value: 850, currency: 'GBp', label: 'Valor justo', publishable: true, stale: false },
        };
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(captured.priceLines.length).toBeGreaterThanOrEqual(3));
        const prices = captured.priceLines.map((line) => line.price);
        expect(prices).toContain(6.5); // coste medio 650p
        expect(prices).toContain(9); // objetivo 900p
        expect(prices).toContain(8.5); // valor justo 850p
        expect(prices.some((price) => price >= 100)).toBe(false);
        // El chip del coste medio se rotula en libras con la cifra convertida.
        expect(screen.getByText(/Tu precio medio/)).toBeInTheDocument();
        expect(document.body.textContent).toMatch(/6,50\s*(£|GBP)/);
    });

    it('coste medio en otra divisa sin tipo de cambio: sin línea y con aviso, nunca ×100', async () => {
        captured.events = {
            events: [], averageCost: 650, averageCostCurrency: 'USD', firstBuyDate: null,
            holdingNotice: null, eventsNotice: null, target: null, targetCurrency: null, fairValue: null,
        };
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        expect(await screen.findByTestId('chart-holding-notice')).toHaveTextContent(/Coste medio no comparable/);
        expect(captured.priceLines.map((line) => line.price)).not.toContain(650);
        expect(screen.queryByText(/Tu precio medio/)).toBeNull();
    });
});

import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
// Observe only the instructions sent to the canvas engine. The test does not render price pixels.
const paint = vi.hoisted(() => ({
  volume: vi.fn(), pivots: vi.fn(), markers: vi.fn(), events: vi.fn(), history: vi.fn(),
}));
vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: paint.history }));
vi.mock('@/lib/research/chart-events-fetch', () => ({ fetchChartEvents: paint.events }));
vi.mock('lightweight-charts', () => {
  const noop = () => {};
  const seriesBase = { setData: noop, applyOptions: noop, createPriceLine: paint.pivots, removePriceLine: noop, priceToCoordinate: () => null, priceScale: () => ({ applyOptions: noop }) };
  const scale = { applyOptions: noop, fitContent: noop, setVisibleLogicalRange: noop };
  return {
    AreaSeries: 'area', CandlestickSeries: 'candles', HistogramSeries: 'histogram', ColorType: { Solid: 'solid' }, LineStyle: { Dashed: 2 },
    createSeriesMarkers: () => ({ setMarkers: paint.markers }),
    createChart: () => ({
      addSeries: (kind: string) => kind === 'histogram' ? { ...seriesBase, setData: paint.volume } : seriesBase,
      panes: () => [{ setStretchFactor: noop }, { setStretchFactor: noop }], subscribeClick: noop,
      subscribeCrosshairMove: noop, applyOptions: noop, timeScale: () => scale, remove: noop,
    }),
  };
});
const pivotTitles = (): string[] => paint.pivots.mock.calls.map(([line]) => line.title as string);

const history = Array.from({ length: 48 }, (_, i) => ({
  date: new Date(Date.UTC(2026, 9, i + 1)).toISOString().slice(0, 10),
  open: 100 + i, high: 103 + i, low: 99 + i, close: 102 + i, volume: 1000 + i,
}));
const snapshot: CompanyMarketSnapshot = {
  ticker: 'TEST', name: 'Fixture', exchange: 'NASDAQ', currency: 'USD', history, historyCurrency: 'USD', historySource: 'Fixture', status: 'available',
  quote: { price: null, change: null, changePercent: null, open: null, high: null, low: null, previousClose: null, priceAsOf: null, priceKind: null },
};
beforeEach(() => {
  window.matchMedia = (q: string): MediaQueryList => ({matches:false, media:q, onchange:null, addEventListener:()=>{}, removeEventListener:()=>{}, addListener:()=>{}, removeListener:()=>{}, dispatchEvent:()=>false});
  paint.volume.mockClear(); paint.pivots.mockClear(); paint.markers.mockClear(); paint.history.mockReset();
  paint.events.mockResolvedValue({
    events:[{ id:'e1', date:history.at(-2)!.date, kind:'results', title:'Synthetic results', source:'Fixture' }],
    averageCost:null, averageCostCurrency:null, firstBuyDate:null, holdingNotice:null, eventsNotice:null, target:null,targetCurrency:null,fairValue:null,
  });
});
afterEach(cleanup);
describe('simple suppresses engine layers while expert draws the same fixtures', () => {
  for(const mode of ['principiante','avanzado'] as const) it(mode, async () => {
    render(<ExperienceModeProvider mode={mode}><CompanyTechnicalChart snapshot={snapshot} defaultRange="1M" /></ExperienceModeProvider>);
    await screen.findByText('Synthetic results');
    await waitFor(() => expect(paint.volume).toHaveBeenCalled());
    expect(screen.getByTestId('technical-reading')).toBeInTheDocument();
    if(mode==='principiante') {
      expect(paint.volume.mock.calls.some(([bars])=>bars.length>0)).toBe(false);
      expect(paint.markers.mock.calls.some(([markers])=>markers.length>0)).toBe(false);
      expect(pivotTitles()).toEqual([]);
    } else {
      expect(paint.volume.mock.calls.some(([bars])=>bars.length>0)).toBe(true);
      expect(paint.markers.mock.calls.some(([markers])=>markers.length>0)).toBe(true);
      expect(pivotTitles()).toEqual(expect.arrayContaining(['R2', 'R1', 'S1', 'S2']));
    }
  });
});

it.each([['USD', true], ['GBP', false]] as const)(
  'Expert draws pivots only when local reading currency %s matches remote USD', async (historyCurrency, expectPivots) => {
    // One of the two valid daily bars falls outside 1M, so the chart needs
    // the remote USD series. The local series still supplies the reading
    // when its currency is GBP and must not provide USD canvas levels.
    const local = [history[0], history.at(-1)!];
    paint.history.mockResolvedValue({ bars: history, currency: 'USD', source: 'Synthetic remote', resolution: 'D' });
    render(<ExperienceModeProvider mode="avanzado"><CompanyTechnicalChart
      snapshot={{ ...snapshot, currency: null, history: local, historyCurrency }} defaultRange="1M"
    /></ExperienceModeProvider>);
    await waitFor(() => expect(paint.volume.mock.calls.some(([bars]) => bars.length > 0)).toBe(true));
    expect(paint.history).toHaveBeenCalledWith('TEST', '1M');
    if (expectPivots) expect(pivotTitles()).toEqual(expect.arrayContaining(['R2', 'R1', 'S1', 'S2']));
    else expect(pivotTitles()).toEqual([]);
  },
);

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import CompanyTechnicalChart from '@/components/research/CompanyTechnicalChart';
import type { CompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { LocaleProvider } from '@/lib/i18n/client';

// Encargo del dueño (3-nov-2026): fuera el panel «Distancia al objetivo» bajo el precio; el % va
// al lado de la etiqueta «Objetivo analistas» de la línea discontinua, en verde (potencial) o rojo.
// También se vigila que nada global pise el formato de cada serie (bug de #4472: «99,10 US$»).
type PriceLineOpts = { price: number; title: string; color: string; axisLabelColor?: string; axisLabelVisible?: boolean };
const captured = vi.hoisted(() => ({
    autoscale: [] as Array<(original:()=>unknown)=>unknown>,
    events: [] as Array<Record<string,unknown>>,
    firstBuyDate: null as string|null,
    chart: null as null | Record<string, unknown>,
    series: [] as Array<{ kind: string; opts: Record<string, unknown>; pane?: number }>,
    priceLines: [] as PriceLineOpts[],
    data: {} as Record<string, unknown[]>,
    target: 241.5 as number | null,
    pxPerUnit: 3 as number | null,
}));
const remoteHistory = vi.hoisted(()=>vi.fn());
vi.mock('@/lib/actions/company-chart.actions', () => ({ getCompanyChartHistory: remoteHistory }));
vi.mock('@/lib/research/chart-events-fetch', () => ({
    fetchChartEvents: vi.fn(async () => ({ events: captured.events, averageCost: null, firstBuyDate: captured.firstBuyDate, target: captured.target, targetCurrency: 'USD' })),
}));
vi.mock('lightweight-charts', () => {
    const stub = (): unknown => new Proxy({}, { get: (_t, key) => (key === 'then' ? undefined : vi.fn(() => stub())) });
    const seriesStub = (kind: string): unknown => new Proxy({}, { get: (_t, key) => {
        if (key === 'then') return undefined;
        if (key === 'applyOptions') return (opts:Record<string,unknown>)=>{if(opts.autoscaleInfoProvider)captured.autoscale.push(opts.autoscaleInfoProvider as never)};
        if (key === 'priceToCoordinate') return (value: number) =>
            captured.pxPerUnit == null || !captured.data[kind]?.length ? null : (250 - value) * captured.pxPerUnit;
        if (key === 'setData') return (rows: unknown[]) => { captured.data[kind] = rows; };
        if (key === 'createPriceLine') return (opts: PriceLineOpts) => { captured.priceLines.push(opts); return stub(); };
        return vi.fn(() => stub());
    } });
    return {
        AreaSeries: 'Area', LineSeries: 'Line', CandlestickSeries: 'Candlestick', HistogramSeries: 'Histogram', LineStyle: { Dashed: 2 }, ColorType: { Solid: 'solid' },
        createSeriesMarkers: () => stub(),
        createChart: (_el: unknown, opts: Record<string, unknown>) => {
            captured.chart = opts;
            return new Proxy({}, { get: (_t, key) => {
                if (key === 'addSeries') return (kind: string, o: Record<string, unknown>, pane?: number) => { captured.series.push({ kind, opts: o, pane }); return seriesStub(kind); };
                if (key === 'panes') return () => [stub(), stub()];
                if (key === 'then') return undefined;
                return vi.fn(() => stub());
            } });
        },
    };
});

// Último cierre del tramo 1M: 161 (102 + 59).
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

type Fmt = { type: string; formatter?: (v: number) => string };
const nb = (text: string) => text.replace(/\u00a0|\u202f/g, ' ');
const targetLine = () => captured.priceLines.filter((line) => line.price === captured.target).at(-1);

describe('CompanyTechnicalChart: línea del objetivo con su % y sin panel del indicador', () => {
    beforeAll(() => {
        // jsdom no trae matchMedia (lo consulta el gráfico tras montarse).
        if (typeof window.matchMedia !== 'function') {
            window.matchMedia = ((query: string) => ({ matches: false, media: query, onchange: null, addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {}, dispatchEvent: () => false })) as typeof window.matchMedia;
        }
    });
    beforeEach(() => { captured.series = []; captured.priceLines = []; captured.chart = null; captured.data = {}; });

    it('solo dos paneles (precio y volumen); ningún formato global pisa el de cada serie', async () => {
        captured.target = 241.5;
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        // Tres series desde el 5-nov-2026: Area (línea) + Candlestick (velas
        // cuando TODAS las barras traen OHLC) + volumen; solo una serie de
        // precio lleva datos en cada render.
        await waitFor(() => expect(captured.series.length).toBe(3));
        const localization = captured.chart?.localization as Record<string, unknown>;
        expect(localization.priceFormatter).toBeUndefined();
        const [price, , volume] = captured.series;
        expect(captured.series.map((s) => s.kind)).toEqual(['Area', 'Candlestick', 'Histogram']);
        expect(captured.series.some((s) => s.kind === 'Line')).toBe(false);
        expect(volume.pane).toBe(1);
        expect((volume.opts.priceFormat as Fmt).type).toBe('volume');
        const main = price.opts.priceFormat as Fmt;
        expect(main.type).toBe('custom');
        expect(nb(main.formatter!(40))).toMatch(/40,00\s?US\$/);
    });

    it('omite solo marcas secundarias que colisionan con un rótulo, y se adapta al zoom y a las velas', async () => {
        captured.target = 241.5;
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(targetLine()?.axisLabelVisible).toBe(true));
        const [area, candles, volume] = captured.series;
        type Scale = { tickmarksFormatter: (prices: number[]) => string[] };
        const ticks = (series: typeof area) => (series.opts.priceFormat as Scale).tickmarksFormatter([100, 160, 180, 240]);
        expect(ticks(area)).toEqual(['100', '', '180', '']);
        expect(volume.opts.priceFormat).not.toHaveProperty('tickmarksFormatter');
        fireEvent.click(screen.getByRole('button', { name: /^Velas$/ }));
        await waitFor(() => expect(captured.data.Candlestick?.length).toBeGreaterThan(0));
        expect(ticks(candles)).toEqual(['100', '', '180', '']);
        try {
            captured.pxPerUnit = 30;
            expect(ticks(candles).every(Boolean)).toBe(true);
            captured.pxPerUnit = null;
            expect(ticks(candles).every(Boolean)).toBe(true);
        } finally { captured.pxPerUnit = 3; }
    });

    it('empieza en línea y permite alternar a velas y volver sin duplicar precios', async () => {
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(captured.data.Area?.length).toBeGreaterThan(0));
        const line = screen.getByRole('button', { name: /^Línea$/ });
        const candles = screen.getByRole('button', { name: /^Velas$/ });
        expect(line.getAttribute('aria-pressed')).toBe('true');
        expect(captured.data.Candlestick).toEqual([]);
        fireEvent.click(candles);
        await waitFor(() => expect(captured.data.Candlestick?.length).toBeGreaterThan(0));
        expect(captured.data.Area).toEqual([]);
        expect(candles.getAttribute('aria-pressed')).toBe('true');
        fireEvent.click(line);
        await waitFor(() => expect(captured.data.Area?.length).toBeGreaterThan(0));
        expect(captured.data.Candlestick).toEqual([]);
    });

    it('sin OHLC completo mantiene línea y no ofrece velas falsas', async () => {
        render(<CompanyTechnicalChart snapshot={{ ...snapshot, history: history.map((row) => ({ ...row, open: null })) }} />);
        const candles = screen.getByRole('button', { name: /^Velas$/ });
        expect(candles.hasAttribute('disabled')).toBe(true);
        await waitFor(() => expect(captured.data.Area?.length).toBeGreaterThan(0));
        expect(captured.data.Candlestick).toEqual([]);
    });

    it('con potencial: «Objetivo analistas · +50,0 %» en verde, línea violeta y precio en el eje', async () => {
        captured.target = 241.5;
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(targetLine()).toBeDefined());
        const line = targetLine()!;
        expect(nb(line.title)).toBe('Objetivo analistas · +50,0 %');
        expect(line.color).toBe('rgb(167, 139, 250)'); // token target resuelto en el borde canvas
        expect(line.axisLabelColor).toBe('rgb(34, 197, 94)');
        expect(line.axisLabelVisible).toBe(true);
    });

    it('con el precio por encima del objetivo: % negativo en rojo', async () => {
        captured.target = 120.75;
        render(<CompanyTechnicalChart snapshot={snapshot} />);
        await waitFor(() => expect(targetLine()).toBeDefined());
        const line = targetLine()!;
        expect(nb(line.title)).toBe('Objetivo analistas · -25,0 %');
        expect(line.axisLabelColor).toBe('rgb(239, 68, 68)');
    });

    it('en inglés: «Analyst target · +50.0%»', async () => {
        captured.target = 241.5;
        render(<LocaleProvider locale="en"><CompanyTechnicalChart snapshot={snapshot} /></LocaleProvider>);
        await waitFor(() => expect(targetLine()).toBeDefined());
        expect(nb(targetLine()!.title)).toBe('Analyst target · +50.0%');
        expect(targetLine()!.axisLabelColor).toBe('rgb(34, 197, 94)');
    });
});

it('uses distance only when actual chart container is narrow',async()=>{
 const original=globalThis.ResizeObserver;
 let resize: ResizeObserverCallback = ()=>{};
 globalThis.ResizeObserver=class {constructor(cb: ResizeObserverCallback){resize=cb}observe(){}unobserve(){}disconnect(){}} as typeof ResizeObserver;
 try{
  captured.target=241.5;
  const {unmount}=render(<CompanyTechnicalChart snapshot={snapshot}/>);
  await waitFor(()=>expect(targetLine()).toBeDefined());
  await act(async()=>resize([{contentRect:{width:358}} as ResizeObserverEntry],{} as ResizeObserver));
  await waitFor(()=>expect(nb(targetLine()!.title)).toBe('+50,0 %'));
  expect(targetLine()!.price).toBe(241.5);expect(targetLine()!.axisLabelVisible).toBe(true);
  await act(async()=>resize([{contentRect:{width:900}} as ResizeObserverEntry],{} as ResizeObserver));
  await waitFor(()=>expect(nb(targetLine()!.title)).toBe('Objetivo analistas · +50,0 %'));
  unmount();
 }finally{globalThis.ResizeObserver=original}
});

it('loads remote hourly ranges and handles a failed remote range',async()=>{
 remoteHistory.mockResolvedValue({bars:history,currency:'USD',source:'fixture',status:'available'});
 render(<CompanyTechnicalChart snapshot={snapshot}/>);
 fireEvent.click(screen.getByRole('button',{name:'1D'}));
 await waitFor(()=>expect(remoteHistory).toHaveBeenCalled());
 expect(screen.getByRole('button',{name:'1D'})).toHaveAttribute('aria-pressed','true');
 remoteHistory.mockRejectedValue(new Error('fixture offline'));
 fireEvent.click(screen.getByRole('button',{name:'5D'}));
 await waitFor(()=>expect(remoteHistory).toHaveBeenCalledWith('AAPL','5D'));
 await act(async()=>{await Promise.resolve()});
});
it('handles empty chart and missing distance without fabricating a title',async()=>{
 const {targetPriceLine}=await import('@/components/research/CompanyTechnicalChart');
 expect(targetPriceLine(100,null,((key:string)=>key) as never,{formatNumber:String})).toMatchObject({price:100,narrowLabel:''});
 expect(targetPriceLine(100,0,((key:string)=>key) as never,{formatNumber:String}).axisLabelColor).toBeUndefined();
 // Con la serie local vacía se pide el rango remoto (#6187): primero se
 // anuncia la carga, no un lienzo vacío; el lienzo llega con el remoto.
 remoteHistory.mockResolvedValue({bars:history,currency:'USD',source:'fixture',status:'available'});
 render(<CompanyTechnicalChart snapshot={{...snapshot,history:[],currency:null}}/>);
 expect(screen.getByRole('status')).toHaveTextContent('Cargando rango');
 await waitFor(()=>expect(remoteHistory).toHaveBeenCalledWith('AAPL','1M'));
 expect(await screen.findByTestId('technical-price-canvas')).toBeInTheDocument();
});

it('el remoto de Máx NO se recorta: una serie larga llega entera',async()=>{
 const longBars=Array.from({length:600},(_,i)=>({date:new Date(Date.UTC(2024,3,1+i)).toISOString().slice(0,10),open:100+i,high:103+i,low:99+i,close:102+i,volume:1000+i}));
 remoteHistory.mockResolvedValue({bars:longBars,currency:'USD',source:'fixture',status:'available'});
 const view=render(<CompanyTechnicalChart snapshot={{...snapshot,history:[],currency:null}}/>);
 fireEvent.click(screen.getByRole('button',{name:'Máx'}));
 await waitFor(()=>expect(remoteHistory).toHaveBeenCalledWith('AAPL','Máx'));
 await waitFor(()=>expect(captured.data.Area?.length).toBe(600));
 view.unmount();
 await act(async()=>{await Promise.resolve()});
});

it('recorta el remoto de 1M a su ventana: 252 sesiones no se rotulan como «1M» (#6190)',async()=>{
 const yearBars=Array.from({length:252},(_,i)=>({date:new Date(Date.UTC(2025,11,1+i)).toISOString().slice(0,10),open:100+i,high:103+i,low:99+i,close:102+i,volume:1000+i}));
 remoteHistory.mockResolvedValue({bars:yearBars,currency:'USD',source:'fixture',status:'available'});
 render(<CompanyTechnicalChart snapshot={{...snapshot,history:[],currency:null}}/>);
 expect(await screen.findByTestId('technical-price-canvas')).toBeInTheDocument();
 await waitFor(()=>expect(remoteHistory).toHaveBeenCalledWith('AAPL','1M'));
 // La última sesión pintada es la del remoto: la espera no se satisface con
 // pinturas tardías de otros tests.
 await waitFor(()=>expect((captured.data.Area as Array<{time:string}>|undefined)?.at(-1)?.time).toBe(yearBars.at(-1)!.date));
 const rows=captured.data.Area as Array<{time:string}>;
 expect(rows.length).toBeLessThan(40);
 const spanMs=Date.parse(`${rows.at(-1)!.time}T00:00:00Z`)-Date.parse(`${rows[0].time}T00:00:00Z`);
 expect(spanMs).toBeLessThanOrEqual(31*24*3600*1000);
 expect(rows.at(-1)!.time).toBe(yearBars.at(-1)!.date);
});

it('solo amplía la escala para objetivos próximos y conserva los límites ausentes',async()=>{
 captured.autoscale=[];captured.priceLines=[];captured.target=241.5;
 render(<CompanyTechnicalChart snapshot={snapshot}/>);
 await waitFor(()=>expect(targetLine()?.price).toBe(241.5));
 const provider=captured.autoscale.at(-1)!;
 expect(provider(()=>null)).toBeNull();expect(provider(()=>({}))).toEqual({});
 const scaled=provider(()=>({priceRange:{minValue:150,maxValue:170}})) as {priceRange:{maxValue:number}};
 expect(scaled.priceRange.maxValue).toBe(170);
 const nearby=provider(()=>({priceRange:{minValue:200,maxValue:240}})) as {priceRange:{maxValue:number}};
 expect(nearby.priceRange.maxValue).toBe(241.5);
});
it('al cambiar de empresa no muestra el objetivo anterior si falla la lectura de la nueva', async () => {
    const { fetchChartEvents } = await import('@/lib/research/chart-events-fetch');
    captured.target = 241.5;
    const view = render(<CompanyTechnicalChart snapshot={snapshot} />);
    await screen.findByText(/Objetivo analistas/);
    vi.mocked(fetchChartEvents).mockRejectedValueOnce(new Error('offline'));
    view.rerender(<CompanyTechnicalChart snapshot={{ ...snapshot, ticker: 'MSFT' }} />);
    await waitFor(() => expect(fetchChartEvents).toHaveBeenLastCalledWith('MSFT', expect.any(String), expect.any(String)));
    expect(screen.queryByText(/Objetivo analistas/)).toBeNull();
});

it('retries a failed range and supports since-buy toggle on max history',async()=>{
 captured.firstBuyDate='2026-10-01';
 remoteHistory.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({bars:history,currency:'USD',source:'fixture'});
 const view=render(<CompanyTechnicalChart snapshot={snapshot}/>);
 try{
  fireEvent.click(screen.getByRole('button',{name:'5A'}));
  await waitFor(()=>expect(screen.getByRole('alert')).toBeInTheDocument());
  fireEvent.click(screen.getByRole('button',{name:'Reintentar'}));
  await waitFor(()=>expect(screen.queryByRole('alert')).toBeNull());
  const since=await screen.findByRole('button',{name:/Desde.*compra/i});
  fireEvent.click(since);
  await waitFor(()=>expect(remoteHistory).toHaveBeenCalledWith('AAPL','Máx'));
  await waitFor(()=>expect(since).toHaveAttribute('aria-pressed','true'));
  fireEvent.click(since);
 }finally{captured.firstBuyDate=null;view.unmount()}
});
it.each(['falling','flat'] as const)('renders %s price structure without assuming rising SMA',async(mode)=>{
 const custom=history.map((bar,index)=>({...bar,close:mode==='flat'?100:200-index,open:mode==='flat'?100:201-index,high:mode==='flat'?101:202-index,low:mode==='flat'?99:199-index,volume:index%2?null:1000}));
 render(<CompanyTechnicalChart snapshot={{...snapshot,currency:null,history:custom}}/>);
 expect(screen.getByTestId('technical-reading')).toBeInTheDocument();
});

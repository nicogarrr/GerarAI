import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';

// Rendimiento de «Resumen»: cambiar el periodo del gráfico (1S/1M/3M/…) solo
// cambia el panel del gráfico. Las métricas y el donut no dependen del
// periodo y no deben volver a pintarse (antes se repintaba todo «Resumen»
// en cada clic: 11–14 ms frente a 4–5 ms en el banco, 60 posiciones). El
// tearsheet vive en la pestaña Historial y no se monta en Resumen.
const h = vi.hoisted(() => ({ summary: vi.fn(), notice: vi.fn(), allocation: vi.fn(), tearsheet: vi.fn(), chart: vi.fn(), realAllocation: false }));
vi.mock('next/navigation', () => ({
    useSearchParams: () => new URLSearchParams(), usePathname: () => '/portfolio', useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock('next/dynamic', () => ({
    default: (_loader: unknown, opts?: { ssr?: boolean }) => {
        if (opts?.ssr === false) {
            const NavChartStub = (props: { data: unknown[] }) => { h.chart(props.data.length); return <div data-testid="nav-chart" data-points={props.data.length} />; };
            return NavChartStub;
        }
        return function LazyStub() { return null; };
    },
}));
vi.mock('@/components/portfolio/PortfolioDataNotice', async (importOriginal) => ({
    ...await importOriginal<typeof import('@/components/portfolio/PortfolioDataNotice')>(),
    default: () => { h.notice(); return null; },
}));
vi.mock('@/components/portfolio/PortfolioSummary', () => ({ default: () => { h.summary(); return <div>summary</div>; } }));
vi.mock('@/components/portfolio/PortfolioAllocation', async (importOriginal) => {
    const { default: RealAllocation } = await importOriginal<typeof import('@/components/portfolio/PortfolioAllocation')>();
    return { default: (props: React.ComponentProps<typeof RealAllocation>) => {
        h.allocation();
        return h.realAllocation ? <RealAllocation {...props} /> : null;
    } };
});
vi.mock('@/components/portfolio/PortfolioTearsheet', () => ({ default: () => { h.tearsheet(); return null; } }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/RefreshPortfolioButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/SavingsProjection', () => ({ default: () => null }));
import PortfolioTabs from '@/components/portfolio/PortfolioTabs';

const dates: string[] = [];
const nav: number[] = [];
for (let i = 0; i < 500; i++) {
    dates.push(new Date(Date.parse('2025-01-02') + i * 86400000).toISOString().slice(0, 10));
    nav.push(100 + i * 0.1);
}
const summary = { totalValue: 10000, totalCost: 8000, totalGain: 2000, totalGainPercent: 25, baseCurrency: 'EUR', cash: 0,
    holdings: [{ symbol: 'A', cost: 8000, value: 10000, gain: 2000, gainPercent: 25 }], quality: undefined } as any;
const scores = { quality: null, growth: null, value: null, dividend: null, cagr3y: null, history: { dates, nav } } as any;
const counts = () => [h.summary, h.notice, h.allocation, h.tearsheet].map((fn) => fn.mock.calls.length);

const stream = <T,>(value: T, error: string | null = null) => Promise.resolve({ value, error });
// Las lecturas tolerantes son promesas desenvueltas con use() en <Suspense>:
// hay que vaciar la cola de microtareas para asertar los paneles resueltos.
const base = { history: stream({ items: [], total: 0, hasMore: false, nextOffset: null, kind: 'all' as const, offset: 0, limit: 50 }), scores: stream(scores), tearsheet: stream(null), forecast: stream(null), dividends: stream(null), moves: stream(null), wealth: stream(null) };

describe('Resumen: cambiar el periodo del gráfico', () => {
    beforeEach(() => { vi.clearAllMocks(); h.realAllocation = false; });
    it('muestra un único patrimonio fechado antes de la navegación y recoge herramientas en Más', async () => {
        await act(async () => { render(<PortfolioTabs summary={{
            ...summary, equityValue: 9800, cash: 200, cashAsOf: '2026-09-25', positionsAsOf: '2026-12-15',
        }} {...base} userId="u" hubIndex={<nav aria-label="Herramientas"><a href="/portfolio/riesgo">Riesgo</a></nav>} />); });
        const net = screen.getByRole('heading', { name: 'Patrimonio neto de fechas distintas' });
        expect(screen.getAllByTestId('portfolio-cash-positions-as-of')).toHaveLength(1);
        expect(screen.getByTestId('portfolio-cash-positions-as-of')).toHaveTextContent(/25 sept?\.? 2026.*15 dic 2026/);
        expect(screen.getByTestId('portfolio-net-worth-lag')).toHaveTextContent(/81 días/);
        expect(net.compareDocumentPosition(screen.getByRole('tablist')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
        const more = screen.getByText('Más herramientas').closest('details');
        expect(more).not.toHaveAttribute('open');
        expect(within(more!).getByText('Riesgo')).toHaveAttribute('href', '/portfolio/riesgo');
        await act(async () => { fireEvent.mouseDown(screen.getByRole('tab', { name: 'Historial' })); });
        expect(screen.queryByTestId('portfolio-cash-positions-as-of')).not.toBeInTheDocument();
    });

    it.each([
        { value: -50, status: 'ok', positionsAsOf: '2026-12-15', cashAsOf: '2026-12-15', expected: true },
        { value: -50, status: 'ok', positionsAsOf: '2026-12-15', cashAsOf: undefined, expected: false },
        { value: -50, status: 'ok', positionsAsOf: '2026-12-15', cashAsOf: '2026-12-12', expected: false },
        { value: -50, status: 'ok', positionsAsOf: '2026-02-31', cashAsOf: '2026-02-31', expected: false },
        { value: -50, status: 'incomplete_fx', positionsAsOf: '2026-12-15', cashAsOf: '2026-12-15', expected: false },
        { value: 0, status: 'ok', positionsAsOf: '2026-12-15', cashAsOf: '2026-12-15', expected: false },
    ])('sin historial suficiente solo muestra el neto negativo con un corte común válido: %j', async ({ value, status, positionsAsOf, cashAsOf, expected }) => {
        const withoutHistory = stream({ ...scores, history: undefined });
        await act(async () => { render(<PortfolioTabs {...base} scores={withoutHistory} summary={{
            ...summary, status, totalValue: value, equityValue: 50, cash: value - 50, positionsAsOf, cashAsOf,
        }} userId="u" />); });
        expect(screen.getByText(/Aún no hay dos valoraciones verificables/)).toBeInTheDocument();
        const current = screen.queryByText(/^Valor actual:/);
        if (expected) expect(current).toHaveTextContent(/[-−]50,00\s*€/);
        else expect(current).not.toBeInTheDocument();
        if (!cashAsOf) expect(screen.getByRole('heading', { name: 'Patrimonio neto sin fecha común verificada' })).toBeInTheDocument();
        if (cashAsOf === '2026-12-12') expect(screen.getByRole('heading', { name: 'Patrimonio neto de fechas distintas' })).toBeInTheDocument();
        expect(screen.queryByTestId('nav-chart')).not.toBeInTheDocument();
    });

    it('sin historial no anuncia el subtotal con FX pendiente como valor actual', async () => {
        await act(async () => { render(<PortfolioTabs {...base} scores={stream({ ...scores, history: undefined })} summary={{
            ...summary, status: 'incomplete_fx', totalValue: 3124, equityValue: 1050, cash: 2074,
            positionsAsOf: '2026-12-18', cashAsOf: '2026-12-18', missingFx: [], valuationHold: [],
        }} userId="u" />); });
        expect(screen.getByRole('heading', { name: 'Subtotal valorado' })).toBeInTheDocument();
        expect(screen.getByTestId('portfolio-net-worth-breakdown')).not.toHaveTextContent('= patrimonio');
        expect(screen.getByText(/Aún no hay dos valoraciones verificables/)).toBeInTheDocument();
        expect(screen.queryByText(/^Valor actual:/)).not.toBeInTheDocument();
    });

    it.each(['ok', 'incomplete_fx'] as const)('asignación y margen respetan la cobertura del neto (%s)', async (status) => {
        h.realAllocation = true;
        await act(async () => { render(<PortfolioTabs {...base} scores={stream({ ...scores, history: undefined })} summary={{
            ...summary, status, totalValue: 600, equityValue: 1000, cash: -400, marginDebt: 400,
            grossExposureValue: 1000, holdings: [{ ...summary.holdings[0], symbol: 'TSTEU', value: 1000, quantity: 50 }],
            positionsAsOf: '2026-12-18', cashAsOf: '2026-12-18', missingFx: [], valuationHold: [],
        }} userId="u" />); });
        expect(document.getElementById('portfolio-allocation-legend')).toHaveTextContent(/TSTEU.*100,0\s?%/);
        const risk = screen.queryByTestId('allocation-net-risk');
        const netWeight = screen.queryByTestId('allocation-net-weight-TSTEU');
        if (status === 'ok') {
            expect(risk).toHaveTextContent(/Exposición bruta: 167\s?%/);
            expect(risk).toHaveTextContent(/caen 20\s?%/);
            expect(netWeight).toHaveTextContent(/166,7\s?%/);
        } else {
            expect(risk).not.toBeInTheDocument();
            expect(netWeight).not.toBeInTheDocument();
            expect(screen.getByText(/No se muestra el riesgo sobre el patrimonio neto/)).toBeInTheDocument();
        }
    });

    it('solo repinta el gráfico, no las métricas ni el donut', async () => {
        await act(async () => { render(<PortfolioTabs summary={summary} {...base} userId="u" />); });
        expect(counts()).toEqual([1, 2, 1, 0]);
        // LazyMount espera al siguiente frame cuando jsdom no tiene IntersectionObserver.
        const before = Number((await screen.findByTestId('nav-chart')).dataset.points);
        for (const name of ['1A', '3M']) {
            const button = within(screen.getByRole('group')).getByRole('button', { name });
            await act(async () => { fireEvent.click(button); });
            expect(button).toHaveAttribute('aria-pressed', 'true');
        }
        expect(Number(screen.getByTestId('nav-chart').dataset.points)).not.toBe(before);
        expect(within(screen.getByRole('group')).getByRole('button', { name: '3M' })).toHaveAttribute('aria-pressed', 'true');
        expect(counts()).toEqual([1, 2, 1, 0]);
    });

    it('un resumen nuevo (refresco de datos) sí repinta métricas y donut', async () => {
        let utils!: import('@testing-library/react').RenderResult;
        await act(async () => { utils = render(<PortfolioTabs summary={summary} {...base} userId="u" />); });
        await act(async () => { utils.rerender(<PortfolioTabs summary={{ ...summary, holdings: [...summary.holdings] }} {...base} userId="u" />); });
        // Avisos: warnings repinta con el resumen nuevo; details solo depende de
        // summary.quality (misma referencia) y no repinta: 2 + 1 = 3.
        expect(counts()).toEqual([2, 3, 2, 0]);
    });

    it('la pestaña Historial monta el tearsheet y el detalle de datos', async () => {
        await act(async () => { render(<PortfolioTabs summary={summary} {...base} userId="u" />); });
        expect(counts()).toEqual([1, 2, 1, 0]);
        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: 'Historial' }));
        });
        await act(async () => {});
        expect(counts()).toEqual([1, 2, 1, 1]);
    });
});

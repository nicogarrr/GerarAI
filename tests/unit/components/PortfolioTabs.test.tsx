import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ComponentProps, ComponentType } from 'react';
import { act, fireEvent, render, screen, within, type RenderResult } from '@testing-library/react';

type LazyComponent = ComponentType<Record<string, unknown>>;

const nav = vi.hoisted(() => ({ params: new URLSearchParams(), path: '/portfolio' }));
vi.mock('next/navigation', () => ({
    useSearchParams: () => nav.params, usePathname: () => nav.path, useRouter: () => ({ refresh: vi.fn() }),
}));
vi.mock('next/dynamic', () => ({
    // Respeta el loader: cada vista diferida renderiza su módulo (mockeado
    // abajo) una vez resuelta la promesa. El gráfico NAV (ssr: false) sigue
    // sustituido por un stub ligero con los props que asertan los tests.
    default: (loader: () => Promise<{ default: LazyComponent }>, opts?: { ssr?: boolean }) => {
        if (opts?.ssr === false) {
            const NavChartStub = (props: { data: unknown[]; currency: string }) =>
                <div data-testid="nav-chart" data-series={JSON.stringify(props.data)} data-points={props.data.length} data-currency={props.currency} />;
            NavChartStub.displayName = "NavChartStub";
            return NavChartStub;
        }
        let Comp: LazyComponent | null = null;
        void loader().then((mod) => { Comp = mod.default; });
        return function LazyStub(props: Record<string, unknown>) {
            return Comp ? <Comp {...props} /> : null;
        };
    },
}));
vi.mock('@/components/portfolio/PortfolioDataNotice', () => ({ default: ({ mode }: { mode?: string }) => <div>{`data-notice-${mode ?? 'full'}`}</div>, cashFreshness: () => ({ cashDate: null }) }));
vi.mock('@/components/portfolio/PortfolioSummary', () => ({ default: () => <div>summary</div> }));
vi.mock('@/components/portfolio/PortfolioHoldings', () => ({ default: () => <div>holdings-tab</div> }));
vi.mock('@/components/portfolio/AddTransactionButton', () => ({ default: () => <button>add-tx</button> }));
vi.mock('@/components/portfolio/PortfolioHistory', () => ({ default: () => <div>transactions-tab</div> }));
vi.mock('@/components/portfolio/PortfolioAllocation', () => ({ default: () => null }));
vi.mock('@/components/portfolio/PortfolioScores', () => ({ default: ({ loadError }: { loadError?: string | null }) => <div>{loadError ?? 'scores-tab'}</div> }));
vi.mock('@/components/portfolio/PortfolioTearsheet', () => ({ default: () => null }));
vi.mock('@/components/portfolio/RefreshPortfolioButton', () => ({ default: () => null }));
vi.mock('@/components/portfolio/PortfolioForecast', () => ({ default: () => <div>forecast-tab</div> }));
vi.mock('@/components/portfolio/PortfolioDividends', () => ({ default: () => <div>dividends-tab</div> }));
// SavingsProjection tira de plan.actions -> auth -> mongoose/nodemailer. Los
// loaders del mock de next/dynamic se disparan al evaluar el módulo
// (fire-and-forget): si ese grafo sigue importándose cuando el archivo
// termina, Vitest reporta EnvironmentTeardownError como error no manejado y
// la run falla aunque los tests pasen (visto en CI, #3992/#3995).
vi.mock('@/components/portfolio/SavingsProjection', () => ({ default: () => <div>savings-tab</div> }));
import PortfolioTabs from '@/components/portfolio/PortfolioTabs';

type TabsProps = ComponentProps<typeof PortfolioTabs>;

function summary(over: Record<string, unknown> = {}): TabsProps['summary'] {
    return { totalValue: 10000, totalCost: 8000, totalGain: 2000, totalGainPercent: 25, baseCurrency: 'EUR', cash: 0,
        holdings: [{ symbol: 'A', cost: 8000, value: 10000, gain: 2000, gainPercent: 25 }], quality: undefined, ...over } as TabsProps['summary'];
}
// Las lecturas tolerantes llegan como promesas ya lanzadas (la página ya no
// espera a todas): aquí se resuelven al instante y se vacía la cola de
// microtareas tras el render para asertar los paneles ya desenvueltos.
const stream = <T,>(value: T, error: string | null = null) => Promise.resolve({ value, error });
type ScoresValue = NonNullable<Awaited<TabsProps['scores']>>['value'];
const STREAM_KEYS = ['history', 'scores', 'tearsheet', 'forecast', 'dividends', 'partialMessage'];
async function renderTabs(over: Record<string, unknown> = {}) {
    const wrapped = Object.fromEntries(Object.entries(over).map(([key, value]) => [
        key,
        STREAM_KEYS.includes(key) ? (key === 'partialMessage' ? Promise.resolve(value) : stream(value)) : value,
    ]));
    // Render dentro de un act esperado: use() resuelve la promesa y React
    // reintenta el límite <Suspense> dentro del mismo act (fuera, jsdom se
    // queda con el fallback).
    let utils!: RenderResult;
    await act(async () => {
        utils = render(<PortfolioTabs summary={summary()} history={stream({ items: [], total: 0, hasMore: false, nextOffset: null, kind: 'all', offset: 0, limit: 50 } as never)} scores={stream({} as ScoresValue)}
            tearsheet={stream(null)} forecast={stream(null)} moves={stream(null)} dividends={stream(null)} userId="u" {...(wrapped as Partial<TabsProps>)} />);
    });
    await act(async () => {});
    return utils;
}
const selected = () => screen.getAllByRole('tab').find((t) => t.getAttribute('aria-selected') === 'true')!.textContent;
// Las vistas de pestaña no inicial cargan diferidas (next/dynamic): su mock se
// resuelve en microtareas. Hay que ceder al event loop antes de asertarlas.
const flushDynamic = () => act(async () => {});

beforeEach(() => { nav.params = new URLSearchParams(); nav.path = '/portfolio'; vi.restoreAllMocks(); });

describe('PortfolioTabs pestana desde la URL', () => {
    it.each([
        ['', 'Resumen'], ['posiciones', 'Posiciones'], ['movimientos', 'Movimientos'], ['dividendos', 'Dividendos'],
        ['prevision', 'Previsión'], ['estrategia', 'Factores'], ['factores', 'Factores'], ['historial', 'Historial'], ['inventada', 'Resumen'],
    ])('?tab=%s abre %s', async (tab, label) => {
        if (tab) nav.params = new URLSearchParams({ tab });
        await renderTabs();
        await flushDynamic();
        expect(selected()).toBe(label);
    });

    it('cambiar de pestana conserva los demas parametros en la URL', async () => {
        nav.params = new URLSearchParams('foo=bar&page=2');
        const spy = vi.spyOn(window.history, 'replaceState');
        await renderTabs();
        // El panel se monta al abrir la pestaña y desenvuelve su promesa con
        // use(): el clic va dentro de un act esperado para que React reintente
        // el <Suspense> en el mismo scope.
        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: 'Movimientos' }));
        });
        expect(spy).toHaveBeenCalledWith(null, '', '/portfolio?foo=bar&page=2&tab=movimientos');
        await flushDynamic();
        expect(screen.getByText('transactions-tab')).toBeInTheDocument();
    });

    it('la pestaña Factores escribe ?tab=factores (etiqueta y URL coinciden)', async () => {
        const spy = vi.spyOn(window.history, 'replaceState');
        await renderTabs();
        await act(async () => {
            fireEvent.mouseDown(screen.getByRole('tab', { name: 'Factores' }));
        });
        expect(spy).toHaveBeenCalledWith(null, '', '/portfolio?tab=factores');
        expect(selected()).toBe('Factores');
    });

    it('el resumen de mercado tardío no se intercala antes del historial de movimientos', async () => {
        nav.params = new URLSearchParams({ tab: 'movimientos' });
        let finish!: (result: Awaited<TabsProps['moves']>) => void;
        await renderTabs({ moves: new Promise(resolve => { finish = resolve; }) });
        await flushDynamic();
        const history = screen.getByText('transactions-tab');
        const skip = screen.getByRole('link', { name: 'Movimientos de mercado por sesión' });
        const target = document.querySelector(skip.getAttribute('href')!);
        expect(target).toHaveAttribute('tabindex', '-1');
        expect(history.compareDocumentPosition(target!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
        skip.focus();
        await act(async () => { finish({ value: null, error: 'Mercado no disponible' }); });
        expect(skip).toHaveFocus();
        expect(screen.getByText('transactions-tab')).toBe(history);
        expect(target).toHaveTextContent('Mercado no disponible');
    });

    it('un cambio posterior del parametro de URL sincroniza la pestana', async () => {
        const { rerender } = await renderTabs();
        expect(selected()).toBe('Resumen');
        nav.params = new URLSearchParams({ tab: 'posiciones' });
        rerender(<PortfolioTabs summary={summary()} history={stream({ items: [], total: 0, hasMore: false, nextOffset: null, kind: 'all', offset: 0, limit: 50 } as never)} scores={stream({} as ScoresValue)} tearsheet={stream(null)} forecast={stream(null)} moves={stream(null)} dividends={stream(null)} userId="u" />);
        await flushDynamic();
        expect(selected()).toBe('Posiciones');
    });
});

describe('PortfolioTabs titulo de cabecera', () => {
    it.each([
        ['', 'Resumen'], ['posiciones', 'Posiciones'], ['movimientos', 'Movimientos'],
        ['dividendos', 'Dividendos'], ['prevision', 'Previsión'], ['estrategia', 'Factores'], ['historial', 'Historial'],
    ])('?tab=%s titula la cabecera «%s»', async (tab, title) => {
        if (tab) nav.params = new URLSearchParams({ tab });
        await renderTabs();
        await flushDynamic();
        expect(screen.getByRole('heading', { level: 1, name: title })).toBeInTheDocument();
    });
});

describe('PortfolioTabs contenido', () => {
    it('no repite el aviso genérico de proveedor y retardo en la cabecera', async () => {
        await renderTabs();
        expect(screen.queryByText(/15 min de retardo|Yahoo Finance/i)).not.toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Resumen' })).toBeInTheDocument();
    });
    it('previsión y dividendos no cargados: aviso, no un panel vacio', async () => {
        nav.params = new URLSearchParams({ tab: 'prevision' });
        const { unmount } = await renderTabs();
        expect(screen.getByRole('status')).toHaveTextContent('No se pudo cargar la previsión');
        unmount();
        nav.params = new URLSearchParams({ tab: 'dividendos' });
        await renderTabs();
        expect(screen.getByRole('status')).toHaveTextContent('No se pudo cargar la proyección de dividendos');
    });

    it('con datos pinta los paneles', async () => {
        nav.params = new URLSearchParams({ tab: 'prevision' });
        const { unmount } = await renderTabs({ forecast: {} });
        expect(await screen.findByText('forecast-tab')).toBeInTheDocument();
        expect(await screen.findByText('savings-tab')).toBeInTheDocument();
        unmount();
        nav.params = new URLSearchParams({ tab: 'dividendos' });
        await renderTabs({ dividends: {} });
        expect(await screen.findByText('dividends-tab')).toBeInTheDocument();
    });

    it('Factores comunica el fallo de la lectura aunque se haya resuelto con indicadores nulos', async () => {
        nav.params = new URLSearchParams({ tab: 'factores' });
        const scores: ScoresValue = { quality: null, growth: null, value: null, dividend: null, cagr3y: null, loadError: true };
        await renderTabs({ scores });
        expect(await screen.findByText('No se pudieron cargar los indicadores. Reintenta en unos segundos.')).toBeInTheDocument();
    });

    it('mensaje de cartera parcial solo si lo hay', async () => {
        const { unmount } = await renderTabs({ partialMessage: 'faltan precios' });
        expect(screen.getByText(/Cartera parcialmente disponible: faltan precios/)).toBeInTheDocument();
        unmount();
        await renderTabs();
        expect(screen.queryByText(/Cartera parcialmente disponible/)).not.toBeInTheDocument();
    });

    it('cartera vacia: invita a registrar la primera compra y no muestra rentabilidad', async () => {
        await renderTabs({ summary: summary({ holdings: [], totalGain: 0, totalValue: 0 }) });
        expect(screen.getByText(/Aún no tienes posiciones/)).toBeInTheDocument();
        expect(screen.queryByText(/Rentabilidad no disponible/)).not.toBeInTheDocument();
    });

    it('cartera vacia: un solo «Añadir inversión», el de la cabecera', async () => {
        await renderTabs({ summary: summary({ holdings: [], totalGain: 0, totalValue: 0 }) });
        expect(screen.getAllByText('add-tx')).toHaveLength(1);
    });

    it('cartera vacia en la vista Posiciones: el único CTA manual es el de la cabecera, no el estado vacío', async () => {
        nav.params = new URLSearchParams({ tab: 'posiciones' });
        await renderTabs({ summary: summary({ holdings: [], totalGain: 0, totalValue: 0 }) });
        await flushDynamic();
        expect(screen.getAllByText('add-tx')).toHaveLength(1);
        expect(within(screen.getByRole('tabpanel')).queryByText('add-tx')).toBeNull();
    });

    it('sin base de coste valida: no presenta el valor neto como beneficio', async () => {
        await renderTabs({ summary: summary({ holdings: [{ symbol: 'A', cost: 0, value: 10000, gain: 10000, gainPercent: 0 }] }) });
        expect(screen.queryByText(/Rentabilidad no disponible/)).not.toBeInTheDocument();
        expect(document.body.textContent).not.toContain('N/D');
        expect(screen.queryByText(/\+25,00/)).not.toBeInTheDocument();
    });

    it.each([
        { totalGain: 2000, totalGainPercent: 25, percentage: /\+25,00\s?%/ },
        { totalGain: -500, totalGainPercent: -5, percentage: /[-−]5,00\s?%/ },
    ])('rentabilidad $totalGainPercent%: solo en De un vistazo, dentro de Resumen', async ({ totalGain, totalGainPercent, percentage }) => {
        await renderTabs({ summary: summary({ totalGain, totalGainPercent }) });
        const panel = within(screen.getByRole('tabpanel', { name: 'Resumen' }));
        const glance = within(panel.getByRole('region', { name: 'De un vistazo' }));
        expect(screen.getAllByText(percentage)).toEqual([glance.getByText(percentage)]);
        expect(panel.queryByText(/G\/P desde compra/)).not.toBeInTheDocument();
        await act(async () => { fireEvent.mouseDown(screen.getByRole('tab', { name: 'Historial' })); });
        expect(screen.getByRole('tabpanel', { name: 'Historial' })).toBeVisible();
        expect(screen.queryByText(percentage)).not.toBeInTheDocument();
    });

    it('sin serie historica: no dibuja grafico, lo explica y ancla el valor actual', async () => {
        await renderTabs();
        expect(screen.getByText(/Aún no hay dos valoraciones verificables enlazadas/)).toBeInTheDocument();
        expect(screen.getByText(/Valor actual:/)).toBeInTheDocument();
        expect(screen.queryByTestId('nav-chart')).not.toBeInTheDocument();
        expect(document.body.textContent).not.toContain('N/D');
    });

    it('sin serie historica: el estado vacío enlaza a Historial (reconstrucción)', async () => {
        await renderTabs();
        expect(screen.getByRole('link', { name: 'Ver historial y reconstrucción' })).toHaveAttribute('href', '/portfolio?tab=historial');
    });

    it('con serie: dibuja el grafico y el periodo cambia el numero de puntos', async () => {
        const dates = Array.from({ length: 400 }, (_, i) => new Date(Date.UTC(2025, 8, 1) + i * 86400000).toISOString().slice(0, 10));
        const nav_ = dates.map((_, i) => 1000 + i);
        await renderTabs({ scores: { history: { dates, nav: nav_ } } });
        // El gráfico se monta en el próximo frame (LazyMount): espera inicial.
        await screen.findByTestId('nav-chart');
        const points = () => Number(screen.getByTestId('nav-chart').getAttribute('data-points'));
        const month = points();
        expect(month).toBeGreaterThan(0);
        fireEvent.click(screen.getByRole('button', { name: 'Todo' }));
        expect(points()).toBeGreaterThan(month);
        expect(screen.getByTestId('nav-chart')).toHaveAttribute('data-currency', 'EUR');
    });

    it('la ayuda del gráfico con serie explica flujos y valor en lugar de anunciar que faltan datos', async () => {
        await renderTabs({
            summary: summary({ totalGain: null, totalCost: null }),
            scores: { history: { dates: ['2026-01-01', '2026-01-02'], nav: [100, 110] } },
        });
        await screen.findByTestId('nav-chart');
        const title = screen.getByRole('heading', { name: /^Valor de la cartera/ });
        fireEvent.click(within(title).getByRole('button'));
        const help = await screen.findByRole('dialog', { name: /Valor de la cartera/ });
        expect(help).toHaveTextContent(/aportaciones y retiradas/);
        expect(help).toHaveTextContent(/No mide la rentabilidad/);
        expect(help).not.toHaveTextContent(/Aún no hay dos valoraciones/);
    });

    it('serie con fechas pero sin nav no dibuja', async () => {
        await renderTabs({ scores: { history: { dates: ['2026-01-01'], nav: [] } } });
        expect(screen.queryByTestId('nav-chart')).not.toBeInTheDocument();
    });
});


describe('Cartera: jerarquía y periodos honestos', () => {
    it('ordena las pestañas por uso, sin perder ninguna', async () => {
        await renderTabs();
        expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['Resumen', 'Historial', 'Posiciones', 'Movimientos', 'Dividendos', 'Previsión', 'Factores', 'Patrimonio']);
    });
    it.each([undefined, { dates: ['2026-01-01'], nav: [100] }, { dates: ['2026-01-01', '2026-01-02'], nav: [null, null] }])('sin dos valoraciones no ofrece rangos ni gráfico', async history => {
        await renderTabs({ scores: { history } });
        expect(screen.queryByRole('group', { name: 'Periodo del gráfico de valor' })).not.toBeInTheDocument();
        expect(screen.queryByTestId('nav-chart')).not.toBeInTheDocument();
        expect(screen.queryByText('G/P desde compra:')).not.toBeInTheDocument();
    });
    it('distingue el mismo día de dos años y declara el corte de una serie incompleta', async () => {
        await renderTabs({ scores: { history: {
            dates: ['2025-01-02', '2026-01-02'], nav: [100, 120],
            start_date: '2025-01-02', truncated_before: true,
        } } });
        const chart = await screen.findByTestId('nav-chart');
        const series = JSON.parse(chart.dataset.series!);
        // Fechas ISO con año (mismo día, dos años, sin confundir) y el
        // hueco de un año corta la línea con un null: no se interpola.
        expect(series.map((point: { date: string; value: number | null }) => [point.date, point.value])).toEqual([
            ['2025-01-02', 100],
            ['2025-01-03', null],
            ['2026-01-02', 120],
        ]);
        expect(screen.getByText(/Serie continua desde/)).toHaveTextContent(/2025/);
        expect(screen.queryByTestId('twr-rebuild-reset')).not.toBeInTheDocument();
    });
    it('una ventana sin dos puntos no se ofrece y G/P no cambia de significado', async () => {
        await renderTabs({ scores: { history: { dates: ['2025-01-01', '2026-01-02'], nav: [100, 120] } } });
        // Solo Todo pinta dos puntos: no hay selector que ofrecer (antes
        // salían seis botones desactivados y un Todo idéntico a nada).
        expect(screen.queryByRole('group', { name: 'Periodo del gráfico de valor' })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: '1M' })).not.toBeInTheDocument();
        // 2 fotos + el null que corta el hueco de un año en la línea.
        expect(await screen.findByTestId('nav-chart')).toHaveAttribute('data-points', '3');
        expect(screen.getAllByText(/\+25,00\s?%/)).toHaveLength(1);
    });
    it('con 4 fotos de 10 días no ofrece 1M idéntico a Todo: solo rangos reales', async () => {
        await renderTabs({ scores: { history: {
            dates: ['2026-12-07', '2026-12-10', '2026-12-14', '2026-12-17'], nav: [100, 101, 102, 103],
        } } });
        const group = screen.getByRole('group', { name: 'Periodo del gráfico de valor' });
        expect(within(group).getAllByRole('button').map(button => button.textContent)).toEqual(['1S', 'Todo']);
        // El 1M inicial no es un rango real: se pinta Todo (las 4 fotos),
        // marcado como activo, no una ventana de un mes fingida.
        expect(within(group).getByRole('button', { name: 'Todo' })).toHaveAttribute('aria-pressed', 'true');
        expect(await screen.findByTestId('nav-chart')).toHaveAttribute('data-points', '4');
        fireEvent.click(within(group).getByRole('button', { name: '1S' }));
        expect(screen.getByTestId('nav-chart')).toHaveAttribute('data-points', '2');
    });
});


describe('Cartera: corte de la reconstrucción del TWR', () => {
    it('marca «Reconstrucción: serie reiniciada» cuando la serie empieza en la base nueva', async () => {
        await renderTabs({ scores: { history: { dates: ['2026-10-04', '2026-10-05'], nav: [100, 101], rebuild_reset_date: '2026-10-03' } } });
        expect(screen.getByTestId('twr-rebuild-reset')).toHaveTextContent(/Reconstrucción: serie reiniciada el/);
    });
    it('sin corte no hay aviso', async () => {
        await renderTabs({ scores: { history: { dates: ['2026-10-04', '2026-10-05'], nav: [100, 101], rebuild_reset_date: null } } });
        expect(screen.queryByTestId('twr-rebuild-reset')).not.toBeInTheDocument();
    });
});

describe('PortfolioTabs: cabecera con coste pendiente de revisión', () => {
    it('sin ninguna posición valorada no muestra «G/P desde compra» y dice el motivo', async () => {
        // El coste en revisión llega enmascarado a 0 desde el backend.
        await renderTabs({ summary: summary({ holdings: [{ symbol: 'A', cost: 0, value: 10000, gain: 0, gainPercent: 0, fxMissing: true, costReviewMessage: 'Divisa del coste sin verificar' }] }) });
        expect(screen.getByText(/Coste por verificar/)).toBeInTheDocument();
        expect(screen.queryByText(/Rentabilidad pendiente de revisión/)).not.toBeInTheDocument();
        expect(screen.queryByText(/G\/P desde compra/)).toBeNull();
    });
    it('con posiciones valoradas muestra la G/P parcial, igual que Inicio (A21)', async () => {
        await renderTabs({ summary: summary({ holdings: [
            { symbol: 'A', cost: 8000, value: 10000, gain: 2000, gainPercent: 25 },
            { symbol: 'B', cost: 0, value: 5000, gain: 0, gainPercent: 0, fxMissing: true, costReviewMessage: 'Divisa del coste sin verificar' },
        ] }) });
        expect(screen.queryByText(/G\/P desde compra/)).not.toBeInTheDocument();
        expect(screen.getAllByText(/no incluye las demás/).length).toBeGreaterThan(0);
    });
});

describe('Cartera móvil: pestañas sin solape', () => {
    it('las 8 pestañas no se comprimen: etiqueta completa y tira desplazable', async () => {
        await renderTabs();
        const list = screen.getByRole('tablist', { name: 'Secciones de la cartera' });
        const tabs = within(list).getAllByRole('tab');
        expect(tabs).toHaveLength(8);
        for (const tab of tabs) {
            expect(tab.className).toContain('shrink-0');
            expect(tab.className).toContain('flex-none');
            expect(tab.className).toContain('whitespace-nowrap');
            expect(tab.className).toContain('min-h-12');
        }
        // Sin envoltorio region enfocable que no desplazaba nada.
        expect(screen.queryByRole('region', { name: 'Secciones de la cartera' })).not.toBeInTheDocument();
    });
});

describe('Cartera: valoración fuera de Historial', () => {
    it('el detalle de la valoración actual va en Resumen; Historial solo lleva la serie', async () => {
        await renderTabs();
        const resumen = within(screen.getByRole('tabpanel', { name: 'Resumen' }));
        expect(resumen.getByText('data-notice-details')).toBeInTheDocument();
        await act(async () => { fireEvent.mouseDown(screen.getByRole('tab', { name: 'Historial' })); });
        const historial = within(screen.getByRole('tabpanel', { name: 'Historial' }));
        expect(historial.queryByText('data-notice-details')).not.toBeInTheDocument();
        expect(screen.queryByText('data-notice-details')).not.toBeInTheDocument();
    });
});

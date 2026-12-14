'use client';

import { useT, useFormat } from '@/lib/i18n/client';
import { memo, use, useState, useMemo, Suspense, type ReactNode } from 'react';
import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import { useActiveTabVisible } from './use-active-tab-visible';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import dynamic from 'next/dynamic';
import PortfolioDataNotice from '@/components/portfolio/PortfolioDataNotice';
import PortfolioSummary from '@/components/portfolio/PortfolioSummary';
import PortfolioAtAGlance from '@/components/portfolio/PortfolioAtAGlance';
import { isBlankPortfolio } from '@/lib/portfolio-blank';
import { portfolioGainDisplay } from '@/lib/portfolio-insight';
import { windowNav } from '@/lib/portfolio-nav';
import AddTransactionButton from '@/components/portfolio/AddTransactionButton';
import CashBalanceDialog from '@/components/portfolio/CashBalanceDialog';
import LazyMount from '@/components/ui/lazy-mount';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import PortfolioAllocation from '@/components/portfolio/PortfolioAllocation';
const NavChartLoading = () => {
    const ti = useT();
    return (
        <div className="h-full w-full animate-pulse rounded-lg border border-gray-800 bg-gray-900/40" aria-label={ti('portfolio.tabs.loadingChart')} role="status" />
    );
};
const PortfolioNavChart = dynamic(() => import('./PortfolioNavChart'), {
    ssr: false,
    loading: NavChartLoading,
});
import PortfolioTearsheet from '@/components/portfolio/PortfolioTearsheet';
import RefreshPortfolioButton from '@/components/portfolio/RefreshPortfolioButton';
import PortfolioReportButton from '@/components/portfolio/PortfolioReportButton';
// Las vistas de cada pestaña secundaria solo se montan al abrirla (los
// TabsContent de Radix no renderizan el panel inactivo), pero con imports
// estáticos su JS viajaba igual en el bundle inicial de /portfolio
// (~28 KB gz entre posiciones, movimientos y previsión). Con dynamic cada
// vista se descarga la primera vez que se abre su pestaña; «Resumen» se queda
// eager (pestaña inicial y LCP). Si la URL entra con ?tab=posiciones (u otra),
// el SSR precarga su chunk, como debe.
const TabFallback = () => {
    const ti = useT();
    return (
    <div role="status" aria-label={ti('portfolio.tabs.loadingSection')} className="mt-0 flex min-h-[200px] items-center justify-center rounded-xl border border-gray-800 bg-gray-900/40">
        <span className="block h-4 w-1/3 animate-pulse rounded bg-gray-700/60" aria-hidden="true" />
    </div>
    );
};

/**
 * Esqueleto de un panel de cartera con plazo: pasado el plazo sin datos, el
 * panel declara el error con reintento en vez de quedarse en «Cargando…»
 * Antes: «Distribución» atascada, paneles en esqueleto sin fin.
 */
function TimedTabFallback({ skeleton }: { skeleton: ReactNode }) {
    const ti = useT();
    return (
        <TimedFallback
            description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
            retryLabel={ti('common.actions.retry')}
            skeleton={skeleton}
            title={ti('ui.system.timedOutTitle')}
        />
    );
}

const PortfolioHoldings = dynamic(() => import('@/components/portfolio/PortfolioHoldings'), { loading: TabFallback });
const PortfolioTransactions = dynamic(() => import('@/components/portfolio/PortfolioTransactions'), { loading: TabFallback });
const PortfolioScores = dynamic(() => import('@/components/portfolio/PortfolioScores'), { loading: TabFallback });
const SavingsProjection = dynamic(() => import('@/components/portfolio/SavingsProjection'), { loading: TabFallback });
const PortfolioForecast = dynamic(() => import('@/components/portfolio/PortfolioForecast'), { loading: TabFallback });
const PortfolioDividends = dynamic(() => import('@/components/portfolio/PortfolioDividends'), { loading: TabFallback });
const PortfolioMoves = dynamic(() => import('@/components/portfolio/PortfolioMoves'), { loading: TabFallback });
const PortfolioWealth = dynamic(() => import('@/components/portfolio/PortfolioWealth'), { loading: TabFallback });
const ManualNetWorthPanel = dynamic(() => import('@/components/portfolio/ManualNetWorthPanel'), { loading: TabFallback });

import { Wallet, LayoutDashboard, Briefcase, TrendingUp, TrendingDown, History, Brain, Coins, LineChart, Landmark } from 'lucide-react';
import type { PortfolioForecast as PortfolioForecastType, PortfolioMovesDigest, PortfolioPerformanceHistory, PortfolioSummary as PortfolioSummaryType, PortfolioTearsheet as PortfolioTearsheetType, PortfolioDividendProjection, PortfolioWealth as PortfolioWealthType } from '@/lib/actions/portfolio.actions';
import type { PortfolioTransaction } from '@/lib/actions/portfolio.actions';
import type { TransactionFilters } from '@/lib/portfolio/transaction-filters';


export type PortfolioScoresValue = { quality: number | null; growth: number | null; value: number | null; dividend: number | null; cagr3y: number | null; history?: PortfolioPerformanceHistory };
export type PortfolioTransactionPageValue = { items: PortfolioTransaction[]; total: number; offset: number; filters?: TransactionFilters };

// Lecturas tolerantes: llegan como promesas ya lanzadas en el servidor, cada
// una con su error resuelto a mensaje (la página no rechaza nunca). El
// resumen pinta con la lectura esencial (summary) y cada panel desenvuelve la
// suya con use() dentro de su <Suspense>: un módulo lento retrasa solo su
// panel, no la página (medido en prod 17-nov-2026: TTFB 0,3 s pero primer
// contenido a los 9,6 s cuando todo se esperaba a la vez).
export type PortfolioStream<T> = Promise<{ value: T; error: string | null }>;

type Props = {
    summary: PortfolioSummaryType;
    transactions: PortfolioStream<PortfolioTransactionPageValue>;
    scores: PortfolioStream<PortfolioScoresValue>;
    tearsheet: PortfolioStream<PortfolioTearsheetType | null>;
    forecast: PortfolioStream<PortfolioForecastType | null>;
    dividends: PortfolioStream<PortfolioDividendProjection | null>;
    moves: PortfolioStream<PortfolioMovesDigest | null>;
    wealth?: PortfolioStream<PortfolioWealthType | null>;
    userId: string;
    partialMessage?: Promise<string | null>;
};

// Desenvuelve una lectura tolerante dentro de un <Suspense> (mismo patrón que
// el cierre datado de watchlist): render recibe el resultado ya resuelto.
function Stream<T>({ promise, render }: { promise: Promise<T>; render: (value: T) => ReactNode }) {
    return <>{render(use(promise))}</>;
}

// El tearsheet va memoizado: cambiar el periodo del gráfico repinta solo el
// gráfico, y use() devuelve siempre el mismo objeto ya resuelto, así que el
// memo se salta el repintado igual que el useMemo anterior (contrato cubierto
// por tests/unit/components/PortfolioTabs.render.test.tsx).
const TearsheetStreamPanel = memo(function TearsheetStreamPanel({ result, userId }: { result: { value: PortfolioTearsheetType | null; error: string | null }; userId: string }) {
    return <PortfolioTearsheet tearsheet={result.value} loadError={result.error} userId={userId} />;
});

const NAV_PERIODS = ['1S', '1M', '3M', '6M', 'YTD', '1A', 'Todo'] as const;
type NavPeriodData = Record<string, { date: string; value: number }[]>;

function useNavPeriods(history: PortfolioPerformanceHistory | undefined): NavPeriodData {
    return useMemo(() => Object.fromEntries(
        NAV_PERIODS.map(period => [
            period,
            windowNav(history?.dates ?? [], history?.nav ?? [], period)
                .filter(point => Number.isFinite(point.value) && Number.isFinite(Date.parse(point.date))),
        ]),
    ), [history]);
}

// Reserva exacta de la botonera de periodos: los 7 botones reales, inertes e
// invisibles, para que la franja ocupe lo mismo con y sin datos (a 390px la
// botonera ocupa dos filas; reservar una sola franja desplazaba el gráfico).
const NavPeriodButtonsFallback = () => {
    const ti = useT();
    return (
        <div className="invisible flex w-full flex-wrap gap-1 sm:w-auto" aria-hidden="true">
            {NAV_PERIODS.map((period) => (
                <button key={period} type="button" tabIndex={-1} disabled
                    className="min-h-[44px] min-w-11 flex-1 px-1 py-2 text-xs rounded sm:flex-none sm:px-2 sm:py-1 text-gray-500">
                    {period === 'Todo' ? ti('portfolio.tabs.periodAll') : period}
                </button>
            ))}
        </div>
    );
};

// Botonera de periodos del gráfico NAV: espera solo a la lectura de factores.
// Mientras llega, el fallback reserva la misma franja para que su aparición
// no desplace el gráfico.
function NavPeriodButtons({ promise, chartPeriod, setChartPeriod }: { promise: Props['scores']; chartPeriod: string; setChartPeriod: (period: string) => void }) {
    const ti = useT();
    const { value: scores } = use(promise);
    const periodData = useNavPeriods(scores.history);
    const effectivePeriod = periodData[chartPeriod].length >= 2 ? chartPeriod : 'Todo';
    if (periodData.Todo.length < 2) return null;
    return (
        <div className="flex w-full flex-wrap gap-1 sm:w-auto" role="group" aria-label={ti('portfolio.tabs.chartPeriodAria')}>
            {NAV_PERIODS.map((period) => (
                <button
                    key={period}
                    onClick={() => setChartPeriod(period)}
                    disabled={periodData[period].length < 2}
                    aria-pressed={effectivePeriod === period}
                    className={`min-h-[44px] min-w-11 flex-1 px-1 py-2 text-xs rounded transition-colors disabled:opacity-40 disabled:cursor-not-allowed sm:flex-none sm:px-2 sm:py-1 ${effectivePeriod === period
                            ? 'bg-gray-700 text-white'
                            : 'text-gray-500 hover:text-gray-300 hover:bg-gray-800'
                        }`}
                >
                    {period === 'Todo' ? ti('portfolio.tabs.periodAll') : period}
                </button>
            ))}
        </div>
    );
}

// Cuerpo del gráfico NAV + aviso de reconstrucción TWR: la caja h-[200px] se
// reserva entera en el fallback, así el pintado en dos tiempos no mueve nada.
function NavChartBody({ promise, chartPeriod, totalGain, baseCurrency }: { promise: Props['scores']; chartPeriod: string; totalGain: number | null; baseCurrency: string }) {
    const ti = useT();
    const f = useFormat();
    const { value: scores } = use(promise);
    const periodData = useNavPeriods(scores.history);
    const effectivePeriod = periodData[chartPeriod].length >= 2 ? chartPeriod : 'Todo';
    const points = periodData[effectivePeriod];
    const spansYears = points[0]?.date.slice(0, 4) !== points.at(-1)?.date.slice(0, 4);
    // Solo se formatea la ventana visible. Las fotos son días de calendario,
    // no instantes; una etiqueta día/mes no identifica dos años distintos.
    const chartData = points.map(({ date, value }) => ({
        date: f.formatMarketDate(date, { day: '2-digit', month: 'short', year: spansYears ? 'numeric' : undefined }),
        value,
    }));
    return (<>
        <div className="h-[200px]">
            {chartData.length < 2 ? (
                <div className="flex h-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-gray-800 p-4 text-center text-sm text-gray-500">
                    <p>{ti('portfolio.tabs.noChart')}</p>
                    {/* Acción: la serie se reconstruye con valoraciones; las
                        posiciones dicen cuáles tienen datos y cuáles no. */}
                    <Link prefetch={false} href="/portfolio?tab=posiciones" className="inline-flex min-h-[44px] items-center text-sm font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">
                        {ti('portfolio.tabs.noChartAction')}
                    </Link>
                </div>
            ) : (
            // Justo bajo el pliegue a 390px (top 864px medido): recharts no
            // se descarga hasta que el gráfico asoma al viewport.
            <LazyMount className="h-full" fallback={<NavChartLoading />}>
                <PortfolioNavChart data={chartData} positive={totalGain !== null && totalGain >= 0} currency={baseCurrency} />
            </LazyMount>
            )}
        </div>
        {chartData.length >= 2 && scores.history?.truncated_before && points[0].date === scores.history.start_date ? (
            <p className="mt-2 text-xs text-amber-300">
                {ti('portfolio.navChart.truncated', { date: f.formatMarketDate(points[0].date) })}
            </p>
        ) : null}
        {chartData.length >= 2 && scores.history?.rebuild_reset_date ? (
            <p className="mt-2 text-xs text-amber-300/90" data-testid="twr-rebuild-reset">
                {ti('portfolio.tabs.rebuildReset', { date: f.formatDate(scores.history.rebuild_reset_date, { day: '2-digit', month: 'short', year: 'numeric' }) })}
            </p>
        ) : null}
    </>);
}

// F137: la pestaña vive en la URL (?tab=). Antes el estado nacía fijo en
// 'resumen' y el parámetro se ignoraba tras la hidratación: un enlace a
// /portfolio?tab=movimientos aterrizaba siempre en resumen. Un valor
// desconocido cae a resumen sin romper la página.
const VALID_TABS = ['resumen', 'historial', 'prevision', 'dividendos', 'posiciones', 'movimientos', 'estrategia', 'patrimonio'] as const;
type PortfolioTab = (typeof VALID_TABS)[number];

const TAB_TITLE_KEYS = {
    resumen: 'portfolio.tabs.tabSummary',
    historial: 'portfolio.tabs.tabHistory',
    posiciones: 'portfolio.tabs.tabPositions',
    movimientos: 'portfolio.tabs.tabTransactions',
    dividendos: 'portfolio.tabs.tabDividends',
    prevision: 'portfolio.tabs.tabForecast',
    estrategia: 'portfolio.tabs.tabFactors',
    patrimonio: 'portfolio.tabs.tabWealth',
} as const;

// Alias legibles: la pestaña visible se llama "Factores" pero el valor
// interno es "estrategia"; un enlace a ?tab=factores no debe caer a resumen.
const TAB_ALIASES: Record<string, PortfolioTab> = { factores: 'estrategia' };

function normalizeTab(value: string | null): PortfolioTab {
    if (value && value in TAB_ALIASES) return TAB_ALIASES[value];
    return (VALID_TABS as readonly string[]).includes(value ?? '') ? (value as PortfolioTab) : 'resumen';
}

export default function PortfolioTabs({ summary, transactions, scores, tearsheet, forecast, dividends, moves, wealth = Promise.resolve({ value: null, error: null }), userId, partialMessage }: Props) {
    const ti = useT();
    const f = useFormat();
    const searchParams = useSearchParams();
    const pathname = usePathname();
    const tabParam = searchParams.get('tab');
    const [activeTab, setActiveTab] = useState<PortfolioTab>(() => normalizeTab(tabParam));

    const tabViewportRef = useActiveTabVisible(activeTab);

    // Navegación cliente posterior a la hidratación (atrás/adelante,
    // enlaces con ?tab=): sincroniza el estado con la URL. Se ajusta durante
    // el render al cambiar el parámetro (patrón de React para estado derivado
    // de props) en vez de con un efecto que pinta primero la pestaña vieja.
    const [syncedTabParam, setSyncedTabParam] = useState(tabParam);
    if (tabParam !== syncedTabParam) {
        setSyncedTabParam(tabParam);
        setActiveTab(normalizeTab(tabParam));
    }

    const handleTabChange = (value: string) => {
        const next = normalizeTab(value);
        setActiveTab(next);
        // Preserva los demás query params: replace sobre `${pathname}?tab=`
        // los borraba todos (revisión #456).
        const params = new URLSearchParams(searchParams.toString());
        params.set('tab', next);
        // replaceState nativo en vez de router.replace: el cambio de pestaña
        // es client-side y router.replace esperaba a la navegación RSC, así
        // que la URL enseñaba la pestaña anterior ~1-2 s (reproducido 21-oct):
        // copiar el enlace o recargar en ese rato compartía la pestaña vieja.
        window.history.replaceState(null, '', `${pathname}?${params.toString()}`);
    };
    const [chartPeriod, setChartPeriod] = useState('1M');

    // Cambiar el periodo del gráfico solo cambia el panel del gráfico. Las
    // métricas, el donut de distribución y el tearsheet no dependen del
    // periodo: con sus elementos memoizados React se los salta en vez de
    // volver a pintar todo «Resumen» en cada clic de 1S/1M/3M/…
    const summaryMetrics = useMemo(() => (
        <div className="mb-6">
            <PortfolioSummary summary={summary} />
            <PortfolioDataNotice quality={summary.quality} mode="warnings" />
        </div>
    ), [summary]);
    const allocationPanel = useMemo(() => (
        <PortfolioAllocation
            holdings={summary.holdings}
            cash={summary.cash}
            baseCurrency={summary.baseCurrency}
        />
    ), [summary.holdings, summary.cash, summary.baseCurrency]);
    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-[1600px] flex-col overflow-x-clip">
                {/* Header */}
                <div className="flex flex-col gap-4 mb-6 lg:flex-row lg:items-center lg:justify-between">
                    <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
                        <div className="flex min-w-0 items-center gap-3 sm:flex-1">
                            <div className="h-10 w-10 shrink-0 rounded-xl bg-gradient-to-br from-teal-500 to-blue-600 flex items-center justify-center">
                                <Wallet aria-hidden="true" className="h-5 w-5 text-white" />
                            </div>
                            <div className="min-w-0 flex-1">
                                <h1 className="text-xl font-bold text-gray-100 sm:text-2xl">{ti(TAB_TITLE_KEYS[activeTab])}</h1>

                            </div>
                        </div>
                        {/* Acción principal de la página: antes solo existía dentro de la
                            pestaña «Posiciones», y con la cartera vacía el «Resumen» era un
                            callejón sin salida. */}
                        <div className="flex shrink-0 flex-wrap items-center gap-2">
                            <AddTransactionButton userId={userId} />
                            <CashBalanceDialog baseCurrency={summary.baseCurrency} />
                            <PortfolioReportButton />
                            <RefreshPortfolioButton userId={userId} />
                        </div>
                    </div>
                </div>

                {partialMessage ? (
                    <Suspense fallback={null}>
                        <Stream promise={partialMessage} render={(message) => message ? (
                            <div className="mb-4 rounded-lg border border-amber-900/60 bg-amber-950/20 p-3 text-sm text-amber-200" role="status">
                                {ti('portfolio.tabs.partialNotice', { message })}
                            </div>
                        ) : null} />
                    </Suspense>
                ) : null}

                {/* Resumen fijo encima de las pestañas:
                    valor, rentabilidad, mayor peso y riesgo, visible en
                    todas las pestañas. El detalle sigue en Resumen. */}
                <PortfolioAtAGlance summary={summary} tearsheet={tearsheet} />

                {/* Tabs Navigation */}
                <Tabs value={activeTab} onValueChange={handleTabChange} className="w-full">
                {/* Con teclado no hay barra de scroll: la region enfocable deja las
                    pestañas alcanzables con las flechas (WCAG 2.1.1). */}
                <div ref={tabViewportRef} role="region" aria-label={ti('portfolio.tabs.region')} tabIndex={0} className="scroll-affordance-x -mx-4 overflow-x-auto px-4 pb-1 sm:mx-0 sm:px-0">
                    <TabsList className="mb-6 flex w-max max-w-none flex-nowrap gap-1">
                    <TabsTrigger
                        value="resumen"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <LayoutDashboard aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabSummary')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="historial"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <LineChart aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabHistory')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="posiciones"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <Briefcase aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabPositions')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="movimientos"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <History aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabTransactions')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="dividendos"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <Coins aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabDividends')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="prevision"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <TrendingUp aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabForecast')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="estrategia"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <Brain aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabFactors')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="patrimonio"
                        className="flex items-center gap-2 whitespace-nowrap px-4 py-2.5 text-sm sm:py-2"
                    >
                        <Landmark aria-hidden="true" className="h-4 w-4" />
                        {ti('portfolio.tabs.tabWealth')}
                    </TabsTrigger>
                </TabsList>
                </div>

                {/* Tab: Resumen */}
                <TabsContent value="resumen" className="mt-0">
                    {/* Métricas en fila */}
                    {summaryMetrics}

                    {/* Grid: gráfico de rendimiento + distribución */}
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                        {/* Panel Izquierdo: Gráfico de Rendimiento */}
                        <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-6">
                            <div className="flex flex-col gap-3 mb-4 sm:flex-row sm:items-center sm:justify-between">
                                <h2 className="text-gray-400 text-sm font-medium">{ti('portfolio.tabs.chartTitle')}</h2>
                                <Suspense fallback={<TimedTabFallback skeleton={<NavPeriodButtonsFallback />} />}>
                                    <NavPeriodButtons promise={scores} chartPeriod={chartPeriod} setChartPeriod={setChartPeriod} />
                                </Suspense>
                            </div>

                            <div className="mb-4">
                                {/* Cartera en blanco: sin «0,00 €» (las tarjetas de arriba dicen N/D); solo el estado vacío. */}
                                {isBlankPortfolio(summary) ? null : (
                                    <p className="text-3xl font-bold text-white">
                                        {f.formatMoney(summary.totalValue, summary.baseCurrency)}
                                    </p>
                                )}
                                {summary.holdings.length === 0 ? (
                                    <div className="mt-2 space-y-3">
                                        <p className="text-sm text-gray-400">
                                            {ti('portfolio.tabs.emptyPortfolio')}
                                        </p>
                                        {/* Sin segundo «Añadir inversión» aquí:
                                            el de la cabecera ya está siempre
                                            visible. */}
                                    </div>
                                ) : !portfolioGainDisplay(summary).displayable ? (
                                    // Sin ninguna posición valorada: N/D con el motivo
                                    // (revisión si la hay). Con posiciones valoradas se
                                    // muestra la G/P parcial, igual que en Inicio (A21:
                                    // portfolioGainDisplay, una sola regla).
                                    summary.holdings.some((holding) => Boolean(holding.costReviewMessage)) ? (
                                        <p className="text-sm text-amber-300">
                                            {ti('portfolio.tabs.costReview')}
                                        </p>
                                    ) : (
                                        <p className="text-sm text-gray-500">
                                            {ti('portfolio.tabs.noCostBasis')}
                                        </p>
                                    )
                                ) : (
                                <p className={`text-sm flex flex-wrap items-center gap-1 ${summary.totalGain !== null && summary.totalGain >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                                    {summary.totalGain !== null && summary.totalGain >= 0 ? <TrendingUp aria-hidden="true" className="h-4 w-4" /> : <TrendingDown aria-hidden="true" className="h-4 w-4" />}
                                    <span className="whitespace-nowrap">{ti('portfolio.tabs.gainSinceBuy')}</span>
                                    {f.formatPercent(summary.totalGainPercent, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                    <span className="text-gray-500">
                                        ({f.formatMoney(summary.totalGain, summary.baseCurrency, { signDisplay: 'auto' })})
                                    </span>
                                    {portfolioGainDisplay(summary).partial ? (
                                        <span className="text-xs text-gray-400">{ti('home.portfolio.partial')}</span>
                                    ) : null}
                                </p>
                                )}
                            </div>

                            {/* Gráfico de área + aviso de reconstrucción */}
                            <Suspense fallback={<TimedTabFallback skeleton={<div className="h-[200px]"><NavChartLoading /></div>} />}>
                                <NavChartBody promise={scores} chartPeriod={chartPeriod} totalGain={summary.totalGain} baseCurrency={summary.baseCurrency} />
                            </Suspense>
                        </div>

                        {/* Panel Derecho: Pie Chart Completo */}
                        {allocationPanel}
                    </div>

                </TabsContent>

                {/* Tab: Historial: estadísticas de rentabilidad (Sharpe,
                    drawdown, acierto) y detalle de datos (fechas, caja,
                    valoraciones guardadas). Fuera de la primera pantalla:
                    Resumen queda solo con valor, P/G, peso y riesgo. */}
                <TabsContent value="historial" className="mt-0">
                    <PortfolioDataNotice quality={summary.quality} mode="details" />
                    <div className="mt-6">
                        <Suspense fallback={<TimedTabFallback skeleton={<TabFallback />} />}>
                            <Stream promise={tearsheet} render={(result) => <TearsheetStreamPanel result={result} userId={userId} />} />
                        </Suspense>
                    </div>
                </TabsContent>

                {/* Tab: Posiciones */}
                {/* Tab: Prevision */}
                <TabsContent value="prevision" className="mt-0">
                    <SavingsProjection />
                    <h2 className="mb-3 text-lg font-semibold text-gray-100">{ti('portfolio.tabs.forecastTitle')}</h2>
                    <Suspense fallback={<TimedTabFallback skeleton={<TabFallback />} />}>
                        <Stream promise={forecast} render={(result) => result.value ? (
                            <>
                                {/* Aviso de cobertura en el titular (A12-vivo): en
                                    producción la previsión solo cubría el 8,9 % de
                                    la cartera (solo UBER) y el resto no entraba
                                    en el cálculo, pero la pestaña mostraba
                                    «Valoración de la cartera actual» con cifras
                                    grandes como si fuera toda la cartera. Por
                                    debajo de la mitad, aviso en rojo con el %
                                    cubierto; el detalle de excluidas ya vive en
                                    PortfolioForecast. */}
                                {result.value.portfolio && result.value.portfolio.covered_weight !== null && result.value.portfolio.covered_weight < 50 ? (
                                    <p className="mb-3 rounded-lg border border-red-900/70 bg-red-950/30 p-3 text-sm text-red-200" role="status">
                                        {ti('portfolio.tabs.forecastLowCoverage', { pct: f.formatPercent(result.value.portfolio.covered_weight, { digits: 1 }) })}
                                    </p>
                                ) : null}
                                <PortfolioForecast forecast={result.value} ti={ti} f={f} />
                            </>
                        ) : (
                            <p className="rounded-lg border border-amber-900/70 bg-amber-950/20 p-3 text-sm text-amber-200" role="status">
                                {ti('portfolio.tabs.forecastError')}
                            </p>
                        )} />
                    </Suspense>
                </TabsContent>

                <TabsContent value="dividendos" className="mt-0">
                    <Suspense fallback={<TimedTabFallback skeleton={<TabFallback />} />}>
                        <Stream promise={dividends} render={(result) => result.value ? (
                            <PortfolioDividends projection={result.value} userId={userId} ti={ti} f={f} />
                        ) : (
                            <p className="rounded-lg border border-amber-900/70 bg-amber-950/20 p-3 text-sm text-amber-200" role="status">
                                {ti('portfolio.tabs.dividendsError')}
                            </p>
                        )} />
                    </Suspense>
                </TabsContent>

                <TabsContent value="posiciones" className="mt-0">
                    <PortfolioHoldings holdings={summary.holdings} userId={userId} cash={summary.cash} baseCurrency={summary.baseCurrency} fxRates={summary.fxRates} />
                </TabsContent>

                {/* Tab: Movimientos */}
                <TabsContent value="movimientos" className="mt-0">
                    <div className="max-w-4xl">
                        {/* La lectura del mercado no debe desplazar los filtros ni las operaciones.
                            Con teclado se puede saltar al resumen sin recorrer hasta 50 filas. */}
                        <a className="skip-link" href="#portfolio-market-moves">{ti('portfolio.moves.title')}</a>
                        <Suspense fallback={<TimedTabFallback skeleton={<TabFallback />} />}>
                            <Stream promise={transactions} render={(result) => (
                                <PortfolioTransactions transactions={result.value.items} userId={userId}
                                    page={{ total: result.value.total, offset: result.value.offset, filters: result.value.filters }}
                                    error={result.error} />
                            )} />
                        </Suspense>
                        <div id="portfolio-market-moves" tabIndex={-1} className="mt-6 scroll-mt-24">
                            <Suspense fallback={<TimedTabFallback skeleton={<TabFallback />} />}>
                                <Stream promise={moves} render={(result) => (
                                    <PortfolioMoves digest={result.value} error={result.error} />
                                )} />
                            </Suspense>
                        </div>
                    </div>
                </TabsContent>

                {/* Tab: factores calculados */}
                <TabsContent value="estrategia" className="mt-0">
                    <Suspense fallback={<TimedTabFallback skeleton={<TabFallback />} />}>
                        <Stream promise={scores} render={(result) => <PortfolioScores scores={result.value} />} />
                    </Suspense>
                </TabsContent>

                <TabsContent value="patrimonio" className="mt-0">
                    <Suspense fallback={<TimedTabFallback skeleton={<TabFallback />} />}>
                        <Stream promise={wealth} render={(result) => result.value ? (
                            <PortfolioWealth initial={result.value} />
                        ) : (
                            <p className="rounded-lg border border-amber-900/70 bg-amber-950/20 p-3 text-sm text-amber-200" role="status">
                                {ti('portfolio.wealth.loadError')}
                            </p>
                        )} />
                    </Suspense>
                    {/* Patrimonio manual (deuda/inmuebles/cripto): declarado y
                        sin verificar, fuera del valor de la cartera. Va en
                        Patrimonio, no en Resumen, y se pinta aunque falle la
                        lectura consolidada de brókers. */}
                    <ManualNetWorthPanel baseCurrency={summary.baseCurrency} />
                </TabsContent>

            </Tabs>

        </main>
    );
}


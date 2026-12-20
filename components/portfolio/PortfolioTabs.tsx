'use client';

import { useT, useFormat } from '@/lib/i18n/client';
import { memo, use, useCallback, useEffect, useRef, useState, useMemo, Suspense, type ReactNode } from 'react';
import Link from 'next/link';
import { usePathname, useSearchParams } from 'next/navigation';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import dynamic from 'next/dynamic';
import PortfolioDataNotice, { cashFreshness } from '@/components/portfolio/PortfolioDataNotice';
import { PlanFinanceLink } from '@/components/plan/PlanPortfolioCrossLinks';
import PortfolioSummary from '@/components/portfolio/PortfolioSummary';
import PortfolioAtAGlance, { PortfolioNetWorth } from '@/components/portfolio/PortfolioAtAGlance';
import PortfolioDailyDecision from '@/components/portfolio/PortfolioDailyDecision';
import { InfoTip } from '@/components/ui/info-tip';
import { portfolioAsOfWithQuality } from '@/lib/portfolio/cartera-canonical';
import { availableNavPeriods, breakNavGaps, downsampleNav, effectiveNavPeriod, extendNavToValuation, isNavCalendarDate, NAV_PERIODS, navFlowJumps, navGaps, navUnseparatedJumps, preserveNavPoints, windowNav, type NavValuation } from '@/lib/portfolio-nav';
import AddTransactionButton from '@/components/portfolio/AddTransactionButton';
import CashBalanceDialog from '@/components/portfolio/CashBalanceDialog';
import LazyMount from '@/components/ui/lazy-mount';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { DegradedState, TimedFallback } from '@/components/ui/degraded-state';
import PortfolioAllocation from '@/components/portfolio/PortfolioAllocation';
/**
 * Esqueleto de un panel de cartera con plazo: pasado el plazo sin datos, el
 * panel declara el error con reintento en vez de quedarse en «Cargando…»
 * Antes: «Distribución» atascada, paneles en esqueleto sin fin.
 */
function TimedTabFallback({ skeleton, timeoutMs }: { skeleton: ReactNode; timeoutMs?: number }) {
    const ti = useT();
    return (
        <TimedFallback
            timeoutMs={timeoutMs}
            description={ti('ui.system.timedOutBody', { seconds: timeoutMs ? timeoutMs / 1000 : DEGRADED_TIMEOUT_SECONDS })}
            retryLabel={ti('common.actions.retry')}
            skeleton={skeleton}
            title={ti('ui.system.timedOutTitle')}
        />
    );
}

export const NavChartLoading = () => {
    const ti = useT();
    return (
        <div className="flex h-full w-full items-center justify-center gap-2 rounded-lg border border-gray-700/60 bg-surface-1 text-sm font-medium text-gray-300" role="status" aria-busy="true">
            <Loader2 aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin text-teal-400" />
            {ti('portfolio.tabs.loadingChart')}
        </div>
    );
};
// Plazo propio del gráfico: 8 s. El plazo global (15 s) dejaba «Cargando
// gráfico» en pantalla tras dos comprobaciones de auditoría móvil; pasado
// este plazo se declara el fallo con reintento, no un esqueleto eterno.
const CHART_TIMEOUT_MS = 8_000;
const PortfolioNavChart = dynamic(() => import('./PortfolioNavChart'), {
    ssr: false,
    // El chunk de recharts también tiene plazo: si su descarga se cuelga,
    // el esqueleto se sustituye por el estado degradado con reintento.
    // Solo se monta tras LazyMount (visible o a 400 px), así que el plazo
    // no corre mientras el gráfico sigue bajo el pliegue sin pedir.
    loading: () => (
        <TimedTabFallback timeoutMs={CHART_TIMEOUT_MS} skeleton={<NavChartLoading />} />
    ),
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
/**
 * Esqueleto visible de una sección de cartera: antes era una caja de 200 px
 * casi vacía (solo una barra pulsante tenue y la etiqueta en aria-label), que
 * en pantalla se leía como una tarjeta en blanco. Ahora declara la carga con
 * texto legible y ocupa lo justo; el plazo y el error los pone TabFallback /
 * TimedTabFallback, nunca un esqueleto eterno.
 */
export const TabSkeleton = () => {
    const ti = useT();
    return (
    <div role="status" aria-busy="true" className="mt-0 flex min-h-32 flex-col items-center justify-center gap-3 rounded-xl border border-gray-700/60 bg-surface-1 p-4">
        <span className="flex items-center gap-2 text-sm font-medium text-gray-300">
            <Loader2 aria-hidden="true" className="h-4 w-4 shrink-0 animate-spin text-teal-400" />
            {ti('portfolio.tabs.loadingSection')}
        </span>
        <span className="block h-3 w-1/3 max-w-48 animate-pulse rounded bg-gray-700" aria-hidden="true" />
    </div>
    );
};

/**
 * Carga de las vistas diferidas (next/dynamic): el mismo plazo y el mismo
 * estado degradado con reintento que los paneles <Suspense>. Antes el
 * `loading` ignoraba el error del chunk y no tenía plazo: si la descarga se
 * colgaba o fallaba, la pestaña quedaba en una tarjeta vacía para siempre.
 */
export const TabFallback = ({ error, retry }: { error?: Error | null; retry?: () => void } = {}) => {
    const ti = useT();
    if (error) {
        return (
            <DegradedState
                description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
                onRetry={retry}
                retryLabel={ti('common.actions.retry')}
                title={ti('ui.system.timedOutTitle')}
            />
        );
    }
    return <TimedTabFallback skeleton={<TabSkeleton />} />;
};


const loadPortfolioHoldings = () => import('@/components/portfolio/PortfolioHoldings');
const loadPortfolioHistory = () => import('@/components/portfolio/PortfolioHistory');
const loadPortfolioScores = () => import('@/components/portfolio/PortfolioScores');
const loadSavingsProjection = () => import('@/components/portfolio/SavingsProjection');
const loadPortfolioForecast = () => import('@/components/portfolio/PortfolioForecast');
const loadPortfolioDividends = () => import('@/components/portfolio/PortfolioDividends');
const loadPortfolioMoves = () => import('@/components/portfolio/PortfolioMoves');
const loadPortfolioWealth = () => import('@/components/portfolio/PortfolioWealth');
const loadManualNetWorthPanel = () => import('@/components/portfolio/ManualNetWorthPanel');

const PortfolioHoldings = dynamic(loadPortfolioHoldings, { loading: TabFallback });
const PortfolioHistory = dynamic(loadPortfolioHistory, { loading: TabFallback });
const PortfolioScores = dynamic(loadPortfolioScores, { loading: TabFallback });
const SavingsProjection = dynamic(loadSavingsProjection, { loading: TabFallback });
const PortfolioForecast = dynamic(loadPortfolioForecast, { loading: TabFallback });
const PortfolioDividends = dynamic(loadPortfolioDividends, { loading: TabFallback });
const PortfolioMoves = dynamic(loadPortfolioMoves, { loading: TabFallback });
const PortfolioWealth = dynamic(loadPortfolioWealth, { loading: TabFallback });
const ManualNetWorthPanel = dynamic(loadManualNetWorthPanel, { loading: TabFallback });

function preloadTabChunk(tab: PortfolioTab) {
    switch (tab) {
        case 'posiciones': void loadPortfolioHoldings(); break;
        case 'movimientos': void loadPortfolioHistory(); void loadPortfolioMoves(); break;
        case 'factores': void loadPortfolioScores(); break;
        case 'prevision': void loadSavingsProjection(); void loadPortfolioForecast(); break;
        case 'dividendos': void loadPortfolioDividends(); break;
        case 'patrimonio': void loadPortfolioWealth(); void loadManualNetWorthPanel(); break;
        default: break;
    }
}

import { Wallet, LayoutDashboard, Briefcase, TrendingUp, History, Brain, Coins, LineChart, Landmark, Loader2 } from 'lucide-react';
import type { PortfolioForecast as PortfolioForecastType, PortfolioMovesDigest, PortfolioPerformanceHistory, PortfolioScores as PortfolioScoresData, PortfolioSummary as PortfolioSummaryType, PortfolioTearsheet as PortfolioTearsheetType, PortfolioDividendProjection, PortfolioWealth as PortfolioWealthType } from '@/lib/actions/portfolio.actions';
import type { PortfolioHistoryPage } from '@/lib/actions/portfolio-history.actions';


const EMPTY_TEARSHEET_STREAM: PortfolioStream<PortfolioTearsheetType | null> = Promise.resolve({ value: null, error: null });

export type PortfolioScoresValue = PortfolioScoresData;
export type PortfolioHistoryPageValue = PortfolioHistoryPage;

// Lecturas tolerantes: llegan como promesas ya lanzadas en el servidor, cada
// una con su error resuelto a mensaje (la página no rechaza nunca). El
// resumen pinta con la lectura esencial (summary) y cada panel desenvuelve la
// suya con use() dentro de su <Suspense>: un módulo lento retrasa solo su
// panel, no la página (medido en prod 17-nov-2026: TTFB 0,3 s pero primer
// contenido a los 9,6 s cuando todo se esperaba a la vez).
export type PortfolioStream<T> = Promise<{ value: T; error: string | null }>;

type PortfolioStreams = {
    history?: PortfolioStream<PortfolioHistoryPageValue>;
    scores?: PortfolioStream<PortfolioScoresValue>;
    tearsheet?: PortfolioStream<PortfolioTearsheetType | null>;
    forecast?: PortfolioStream<PortfolioForecastType | null>;
    dividends?: PortfolioStream<PortfolioDividendProjection | null>;
    moves?: PortfolioStream<PortfolioMovesDigest | null>;
    wealth?: PortfolioStream<PortfolioWealthType | null>;
};

type Props = {
    summary: PortfolioSummaryType;
    history?: PortfolioStream<PortfolioHistoryPageValue>;
    scores?: PortfolioStream<PortfolioScoresValue>;
    tearsheet?: PortfolioStream<PortfolioTearsheetType | null>;
    forecast?: PortfolioStream<PortfolioForecastType | null>;
    dividends?: PortfolioStream<PortfolioDividendProjection | null>;
    moves?: PortfolioStream<PortfolioMovesDigest | null>;
    wealth?: PortfolioStream<PortfolioWealthType | null>;
    xrayPanel?: ReactNode;
    userId: string;
    partialMessage?: Promise<string | null>;
    /** Índice compacto del hub Cartera (HubChildren): sus hijos del lateral,
     *  enlazados desde la propia página y no solo desde el menú. */
    hubIndex?: ReactNode;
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

type NavPeriodData = Record<string, { date: string; value: number }[]>;

function useNavPeriods(history: PortfolioPerformanceHistory | undefined, valuation: NavValuation): NavPeriodData {
    // La serie se prolonga hasta la valoración del resumen ANTES de cortar
    // por periodo: las ventanas se anclan a la fecha de valoración (no a la
    // última foto) y el último punto es la cifra de Inicio/Cartera.
    const { date, value, complete } = valuation;
    return useMemo(() => {
        const extended = extendNavToValuation(history?.dates ?? [], history?.nav ?? [], { date, value, complete });
        return Object.fromEntries(
            NAV_PERIODS.map(period => [
                period,
                windowNav(extended.dates, extended.nav, period)
                    .filter(point => Number.isFinite(point.value) && Number.isFinite(Date.parse(point.date))),
            ]),
        );
    }, [history, date, value, complete]);
}

function navValuationOf(summary: PortfolioSummaryType): NavValuation {
    // El punto de valoración se fecha con el componente MÁS RECIENTE del
    // total (posiciones/caja), nunca con valuedAt: ese es el instante de
    // cálculo y fechaba hoy un total con caja de hace días, prolongando
    // el gráfico hasta una sesión que ninguna foto verificó. La mezcla
    // de fechas la declara el titular; el gráfico solo ancla la cifra.
    const freshness = summary.quality ? cashFreshness(summary.quality) : null;
    const componentDates = [
        summary.positionsAsOf,
        summary.cashAsOf,
        freshness?.positionsNewest,
        freshness?.cashNewest,
    ].filter((date): date is string => isNavCalendarDate(date));
    return {
        date: componentDates.sort().at(-1) ?? null,
        value: summary.totalValue,
        complete: summary.status === 'ok' && componentDates.length > 0,
    };
}

// Texto junto al gráfico vacío, independiente de la serie NAV. Un neto
// negativo solo es «actual» si el titular confirma una única fecha válida.
function currentValueWithoutNavHistory(summary: PortfolioSummaryType): number | null {
    const current = summary.totalValue;
    if (summary.status === 'incomplete_fx' || summary.status === 'incomplete_valuation' || !Number.isFinite(current) || current === 0) return null;
    if (current > 0) return current;
    if (summary.status !== 'ok') return null;
    const freshness = summary.quality ? cashFreshness(summary.quality) : null;
    const asOf = portfolioAsOfWithQuality(summary, freshness);
    return asOf.kind === 'single' && isNavCalendarDate(asOf.date) ? current : null;
}

// Reserva de la botonera de periodos: los 7 botones posibles, inertes e
// invisibles, para que la franja ocupe lo mismo con y sin datos (a 390px la
// botonera completa ocupa dos filas; reservar una sola franja desplazaba el
// gráfico). Con la serie ya leída solo se pintan los rangos reales.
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
function NavPeriodButtons({ promise, chartPeriod, setChartPeriod, valuation }: { promise: PortfolioStream<PortfolioScoresValue>; chartPeriod: string; setChartPeriod: (period: string) => void; valuation: NavValuation }) {
    const ti = useT();
    const { value: scores } = use(promise);
    const periodData = useNavPeriods(scores.history, valuation);
    // Solo rangos reales de la serie: con 4 fotos de 10 días, 1M y Todo
    // pintaban lo mismo y el selector ofrecía botones idénticos (y otros
    // desactivados sin dos puntos). Si solo hay un rango real, no hay
    // nada que elegir y el selector no se pinta; la nota de rango bajo
    // el gráfico ya declara las fechas reales.
    const availablePeriods = availableNavPeriods(periodData);
    const effectivePeriod = effectiveNavPeriod(periodData, chartPeriod);
    if (availablePeriods.length < 2) return null;
    return (
        <div className="flex w-full flex-wrap gap-1 sm:w-auto" role="group" aria-label={ti('portfolio.tabs.chartPeriodAria')}>
            {availablePeriods.map((period) => (
                <button
                    key={period}
                    onClick={() => setChartPeriod(period)}
                    aria-pressed={effectivePeriod === period}
                    className={`min-h-[44px] min-w-11 flex-1 px-1 py-2 text-xs rounded transition-colors sm:flex-none sm:px-2 sm:py-1 ${effectivePeriod === period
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
function NavChartBody({ promise, chartPeriod, baseCurrency, currentValue, valuation }: { promise: PortfolioStream<PortfolioScoresValue>; chartPeriod: string; baseCurrency: string; currentValue: number | null; valuation: NavValuation }) {
    const ti = useT();
    const f = useFormat();
    const { value: scores, error: scoresError } = use(promise);
    const periodData = useNavPeriods(scores.history, valuation);
    // El periodo pintado es uno de los ofrecidos: si el elegido no es un
    // rango real (sin dos puntos o idéntico a otro más largo), se pinta
    // Todo, la misma serie que el duplicado, nunca una ventana fingida.
    const effectivePeriod = effectiveNavPeriod(periodData, chartPeriod);
    const points = periodData[effectivePeriod] ?? [];
    const gaps = navGaps(points);
    // Saltos del total por aportación/retirada en la ventana visible: se
    // declaran con fecha e importe para que no se lean como rentabilidad
    // (el TWR los excluye; la línea del total, no).
    const flowByDate = useMemo(
        () => Object.fromEntries(
            (scores.history?.dates ?? []).map((date, index) => [date, scores.history?.flows?.[index] ?? Number.NaN]),
        ),
        [scores.history?.dates, scores.history?.flows],
    );
    const flowJumps = navFlowJumps(points, flowByDate);
    // Saltos materiales tras un hueco o hasta la valoración actual: ese
    // punto no trae flujo, así que el cambio mezcla mercado y posibles
    // aportaciones/retiradas sin separar. Sin esta nota la línea saltaba
    // de golpe y solo la nota de hueco (si lo había) lo acompañaba.
    const unseparatedJumps = navUnseparatedJumps(points, flowByDate);
    const valuationShown = valuation.complete && valuation.date != null && points.at(-1)?.date === valuation.date && points.at(-1)?.value === valuation.value;
    // La fecha viaja ISO hasta el gráfico, que es quien formatea ejes,
    // tabla y resumen accesible. Aquí se le pasaba ya formateada
    // («17 dic») y el gráfico la volvía a formatear como fecha de
    // mercado: la tabla y el resumen salían con fechas N/D.
    // Acotada para pintar (extremos y forma intactos): la serie completa
    // de «Todo» hacía el gráfico móvil lentísimo de renderizar.
    // Los puntos que las notas de abajo explican se conservan aunque el
    // acotado los dejara fuera: nota, gráfico, sombreado y tabla cuentan
    // las mismas fechas.
    const explainedDates = [
        ...gaps.flatMap((gap) => [gap.from, gap.to]),
        ...flowJumps.flatMap((jump) => [jump.previousDate, jump.date]),
        ...unseparatedJumps.flatMap((jump) => [jump.from, jump.to]),
    ];
    const chartData = breakNavGaps(preserveNavPoints(downsampleNav(points), points, explainedDates), points).map(({ date, value }) => ({
        date,
        ts: Date.parse(`${date}T00:00:00Z`),
        value,
    }));
    const realChartPoints = chartData.filter((point) => point.value != null);
    return (<>
        <div className="h-[200px]">
            {realChartPoints.length < 2 ? (
                <div className="flex h-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-gray-800 p-4 text-center text-sm text-gray-500">
                    {/* Fallo de lectura ≠ historial insuficiente: si la API
                        no respondió se dice, no se finge que no hay serie. */}
                    <p>{scoresError ? ti('portfolio.tabs.chartLoadError') : ti('portfolio.tabs.noChartShort')}</p>
                    {/* Texto del resumen; no añade puntos al historial. */}
                    {currentValue !== null ? (
                        <p className="text-base font-semibold tabular-nums text-gray-200">
                            {ti('portfolio.tabs.noChartCurrent', { value: f.formatMoney(currentValue, baseCurrency) })}
                        </p>
                    ) : null}
                    {/* Acción: en Historial vive la reconstrucción de la serie
                        (TwrRebuildSection); Posiciones no arregla el gráfico. */}
                    <Link prefetch={false} href="/portfolio?tab=historial" className="inline-flex min-h-[44px] items-center text-sm font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">
                        {ti('portfolio.tabs.noChartAction')}
                    </Link>
                </div>
            ) : (
            // Justo bajo el pliegue a 390px (top 864px medido): recharts no
            // se descarga hasta que el gráfico asoma al viewport.
            <LazyMount className="h-full" rootMargin="400px" fallback={<TimedTabFallback timeoutMs={CHART_TIMEOUT_MS} skeleton={<NavChartLoading />} />}>
                <PortfolioNavChart data={chartData} currency={baseCurrency} />
            </LazyMount>
            )}
        </div>
        {realChartPoints.length >= 2 && points.length >= 2 ? (
            <p className="mt-2 text-sm text-gray-400" data-testid="nav-chart-cutoff">
                {ti(valuationShown ? 'portfolio.tabs.chartRangeValuation' : 'portfolio.tabs.chartRange', { start: f.formatMarketDate(points[0].date), end: f.formatMarketDate(points.at(-1)!.date) })}
                {!valuationShown && valuation.date && valuation.date > points.at(-1)!.date
                    ? ` ${ti('portfolio.tabs.chartCutoffMismatch', { valuedAt: f.formatMarketDate(valuation.date) })}`
                    : ''}
                {!valuationShown && valuation.date && valuation.date < points.at(-1)!.date
                    ? ` ${ti('portfolio.tabs.chartValuationBeforeSnapshot', { valuedAt: f.formatMarketDate(valuation.date) })}`
                    : ''}
            </p>
        ) : null}
        {/* Una sola caja para las explicaciones de la serie: hueco, flujo y
            salto sin separar apilaban tres marcos idénticos bajo el gráfico. */}
        {realChartPoints.length >= 2 && (gaps.length || flowJumps.length || unseparatedJumps.length) ? (
            <div role="note" className="mt-2 space-y-1 rounded-lg border border-gray-700/60 bg-gray-900/60 p-3 text-sm font-medium text-gray-200">
                {gaps.length ? (
                    <p data-testid="nav-chart-gap">
                        {gaps.map((gap) => ti('portfolio.tabs.chartGap', {
                            from: f.formatMarketDate(gap.from),
                            to: f.formatMarketDate(gap.to),
                            days: gap.days,
                        })).join(' ')}
                    </p>
                ) : null}
                {flowJumps.length ? (
                    <p data-testid="nav-chart-flow-jump">
                        {flowJumps.map((jump) => ti(jump.flow > 0 ? 'portfolio.tabs.chartFlowContribution' : 'portfolio.tabs.chartFlowWithdrawal', {
                            date: f.formatMarketDate(jump.date),
                            amount: f.formatMoney(Math.abs(jump.flow), baseCurrency),
                        })).join(' ')}
                    </p>
                ) : null}
                {unseparatedJumps.length ? (
                    <p data-testid="nav-chart-unseparated-jump">
                        {unseparatedJumps.map((jump) => ti('portfolio.tabs.chartUnseparatedJump', {
                            from: f.formatMarketDate(jump.from),
                            to: f.formatMarketDate(jump.to),
                            amount: f.formatMoney(Math.abs(jump.change), baseCurrency),
                            direction: ti(jump.change >= 0 ? 'portfolio.tabs.chartJumpUp' : 'portfolio.tabs.chartJumpDown'),
                        })).join(' ')}
                    </p>
                ) : null}
            </div>
        ) : null}
        {realChartPoints.length >= 2 && scores.history?.truncated_before && points[0].date === scores.history.start_date ? (
            <p className="mt-2 text-sm text-gray-400">
                {ti('portfolio.navChart.truncated', { date: f.formatMarketDate(points[0].date) })}
            </p>
        ) : null}
        {realChartPoints.length >= 2 && scores.history?.rebuild_reset_date ? (
            <p className="mt-2 text-sm text-gray-400" data-testid="twr-rebuild-reset">
                {ti('portfolio.tabs.rebuildReset', { date: f.formatDate(scores.history.rebuild_reset_date, { day: '2-digit', month: 'short', year: 'numeric' }) })}
            </p>
        ) : null}
    </>);
}

// F137: la pestaña vive en la URL (?tab=). Antes el estado nacía fijo en
// 'resumen' y el parámetro se ignoraba tras la hidratación: un enlace a
// /portfolio?tab=movimientos aterrizaba siempre en resumen. Un valor
// desconocido cae a resumen sin romper la página.
const VALID_TABS = ['resumen', 'historial', 'prevision', 'dividendos', 'posiciones', 'movimientos', 'factores', 'patrimonio'] as const;
type PortfolioTab = (typeof VALID_TABS)[number];

const TAB_TITLE_KEYS = {
    resumen: 'portfolio.tabs.tabSummary',
    historial: 'portfolio.tabs.tabHistory',
    posiciones: 'portfolio.tabs.tabPositions',
    movimientos: 'portfolio.tabs.tabTransactions',
    dividendos: 'portfolio.tabs.tabDividends',
    prevision: 'portfolio.tabs.tabForecast',
    factores: 'portfolio.tabs.tabFactors',
    patrimonio: 'portfolio.tabs.tabWealth',
} as const;

// La pestaña se llama «Factores» y la URL dice lo mismo (?tab=factores):
// antes el valor interno era "estrategia" y la URL no coincidía con la
// etiqueta. Los enlaces viejos a ?tab=estrategia siguen aterrizando aquí.
const TAB_ALIASES: Record<string, PortfolioTab> = { estrategia: 'factores' };

// Etiqueta completa siempre, objetivo táctil de 48 px y foco con anillo
// interior. En móvil la tira envuelve (globals.css): las 8 pestañas se ven
// sin desplazar en horizontal.
const TAB_TRIGGER_CLASS = 'flex min-h-12 shrink-0 flex-none items-center gap-2 whitespace-nowrap px-4 py-2.5 text-base focus-visible:ring-inset sm:px-4 sm:py-2 sm:text-sm';

function normalizeTab(value: string | null): PortfolioTab {
    // hasOwn, no `in`: ?tab=toString/constructor heredaba del prototipo y
    // devolvía una función como pestaña activa (título y Tabs rotos).
    if (value && Object.hasOwn(TAB_ALIASES, value)) return TAB_ALIASES[value];
    return (VALID_TABS as readonly string[]).includes(value ?? '') ? (value as PortfolioTab) : 'resumen';
}

export default function PortfolioTabs({ summary, history, scores, tearsheet, forecast, dividends, moves, wealth, xrayPanel, userId, partialMessage, hubIndex }: Props) {
    const ti = useT();
    const f = useFormat();
    const searchParams = useSearchParams();
    const pathname = usePathname();
    const tabParam = searchParams.get('tab');
    const [activeTab, setActiveTab] = useState<PortfolioTab>(() => normalizeTab(tabParam));

    // Navegación cliente posterior a la hidratación (atrás/adelante,
    // enlaces con ?tab=): sincroniza el estado con la URL. Se ajusta durante
    // el render al cambiar el parámetro (patrón de React para estado derivado
    // de props) en vez de con un efecto que pinta primero la pestaña vieja.
    const [syncedTabParam, setSyncedTabParam] = useState(tabParam);
    if (tabParam !== syncedTabParam) {
        setSyncedTabParam(tabParam);
        setActiveTab(normalizeTab(tabParam));
    }

    const historyQuery = useMemo(() => {
        const params = new URLSearchParams();
        for (const key of ['kind', 'type', 'historyOffset', 'transactionOffset']) {
            const value = searchParams.get(key);
            if (value) params.set(key, value);
        }
        return params.toString();
    }, [searchParams]);

    // Caché en memoria de lecturas por pestaña cargadas bajo demanda vía
    // GET /api/portfolio/tab. Se invalida cuando cambia summary.valuedAt
    // (p. ej. tras mutación / router.refresh()) o los filtros de historial.
    const cacheEpoch = summary.valuedAt ?? '';
    const [cachedEpoch, setCachedEpoch] = useState(cacheEpoch);
    const [cachedHistoryQuery, setCachedHistoryQuery] = useState(historyQuery);
    const [clientStreams, setClientStreams] = useState<PortfolioStreams>({});
    if (cacheEpoch !== cachedEpoch) {
        setCachedEpoch(cacheEpoch);
        setCachedHistoryQuery(historyQuery);
        setClientStreams({});
    } else if (historyQuery !== cachedHistoryQuery) {
        setCachedHistoryQuery(historyQuery);
        if (clientStreams.history || clientStreams.moves) {
            setClientStreams((prev) => ({ ...prev, history: undefined, moves: undefined }));
        }
    }

    const activeScores = scores ?? clientStreams.scores;
    const activeTearsheet = tearsheet ?? clientStreams.tearsheet;
    const activeHistory = history ?? clientStreams.history;
    const activeMoves = moves ?? clientStreams.moves;
    const activeForecast = forecast ?? clientStreams.forecast;
    const activeDividends = dividends ?? clientStreams.dividends;
    const activeWealth = wealth ?? clientStreams.wealth;

    const inFlightTabsRef = useRef<Set<string>>(new Set());
    useEffect(() => {
        inFlightTabsRef.current.clear();
    }, [cacheEpoch]);
    useEffect(() => {
        inFlightTabsRef.current.delete('movimientos');
    }, [historyQuery]);

    const ensureTabData = useCallback((tab: PortfolioTab) => {
        const requestKey = tab === 'movimientos' ? `movimientos:${historyQuery}` : tab;
        if (inFlightTabsRef.current.has(requestKey)) return;
        const missingScores = (tab === 'resumen' || tab === 'factores') && !scores && !clientStreams.scores;
        const missingTearsheet = (tab === 'resumen' || tab === 'historial') && !tearsheet && !clientStreams.tearsheet;
        const missingHistory = tab === 'movimientos' && !history && !clientStreams.history;
        const missingMoves = tab === 'movimientos' && !moves && !clientStreams.moves;
        const missingForecast = tab === 'prevision' && !forecast && !clientStreams.forecast;
        const missingDividends = tab === 'dividendos' && !dividends && !clientStreams.dividends;
        const missingWealth = tab === 'patrimonio' && !wealth && !clientStreams.wealth;
        if (
            !missingScores &&
            !missingTearsheet &&
            !missingHistory &&
            !missingMoves &&
            !missingForecast &&
            !missingDividends &&
            !missingWealth
        ) {
            return;
        }
        inFlightTabsRef.current.add(requestKey);
        const query = new URLSearchParams(tab === 'movimientos' ? historyQuery : '');
        query.set('tab', tab);
        const request = fetch(`/api/portfolio/tab?${query.toString()}`, { cache: 'no-store' })
            .then(async (res) => {
                if (!res.ok) throw new Error(`HTTP ${res.status}`);
                const body = (await res.json()) as { streams?: Record<string, { value: unknown; error: string | null }> };
                return body.streams ?? {};
            })
            .catch(() => null);

        setClientStreams((prev) => {
            const next: PortfolioStreams = { ...prev };
            if (missingScores) {
                next.scores = request.then((s) =>
                    (s?.scores as { value: PortfolioScoresValue; error: string | null } | undefined)
                    ?? { value: { quality: null, growth: null, value: null, dividend: null, cagr3y: null }, error: ti('portfolio.page.loadScoresFailed') },
                );
            }
            if (missingTearsheet) {
                next.tearsheet = request.then((s) =>
                    (s?.tearsheet as { value: PortfolioTearsheetType | null; error: string | null } | undefined)
                    ?? { value: null, error: ti('portfolio.page.loadTearsheetFailed') },
                );
            }
            if (missingHistory) {
                next.history = request.then((s) =>
                    (s?.history as { value: PortfolioHistoryPageValue; error: string | null } | undefined)
                    ?? { value: { items: [], total: 0, hasMore: false, nextOffset: null, kind: 'all', offset: 0, limit: 50 } as PortfolioHistoryPageValue, error: ti('portfolio.page.loadTransactionsFailed') },
                );
            }
            if (missingMoves) {
                next.moves = request.then((s) =>
                    (s?.moves as { value: PortfolioMovesDigest | null; error: string | null } | undefined)
                    ?? { value: null, error: ti('portfolio.page.loadMovesFailed') },
                );
            }
            if (missingForecast) {
                next.forecast = request.then((s) =>
                    (s?.forecast as { value: PortfolioForecastType | null; error: string | null } | undefined)
                    ?? { value: null, error: ti('portfolio.page.loadForecastFailed') },
                );
            }
            if (missingDividends) {
                next.dividends = request.then((s) =>
                    (s?.dividends as { value: PortfolioDividendProjection | null; error: string | null } | undefined)
                    ?? { value: null, error: ti('portfolio.page.loadDividendsFailed') },
                );
            }
            if (missingWealth) {
                next.wealth = request.then((s) =>
                    (s?.wealth as { value: PortfolioWealthType | null; error: string | null } | undefined)
                    ?? { value: null, error: ti('portfolio.wealth.loadError') },
                );
            }
            return next;
        });
    }, [clientStreams, dividends, forecast, history, historyQuery, moves, scores, tearsheet, ti, wealth]);

    useEffect(() => {
        ensureTabData(activeTab);
    }, [activeTab, ensureTabData]);

    const handleTabChange = (value: string) => {
        const next = normalizeTab(value);
        preloadTabChunk(next);
        setActiveTab(next);
        ensureTabData(next);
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
    const navValuation = useMemo(() => navValuationOf(summary), [summary]);

    // Cambiar el periodo del gráfico solo cambia el panel del gráfico. Las
    // métricas, el donut de distribución y el tearsheet no dependen del
    // periodo: con sus elementos memoizados React se los salta en vez de
    // volver a pintar todo «Resumen» en cada clic de 1S/1M/3M/…
    const summaryMetrics = useMemo(() => (
        // Alcance + coste: secundario en movil, tras grafico/distribucion
        // (order-9); el coste en revision deja de ocupar el primer plano.
        <div className="mb-6 max-sm:order-9">
            <PortfolioSummary summary={summary} hideTotals />
        </div>
    ), [summary]);
    const dailyDecision = useMemo(() => (
        <>
            <PortfolioDailyDecision summary={summary} className="max-sm:order-3" />
            <PortfolioDataNotice quality={summary.quality} mode="warnings" className="max-sm:order-6" />
        </>
    ), [summary]);
    // Detalle de valoración memoizado igual que dailyDecision: cambiar el
    // periodo del gráfico no debe repintar ninguno de los dos avisos.
    const dataNoticeDetails = useMemo(() => (
        <PortfolioDataNotice quality={summary.quality} mode="details" />
    ), [summary.quality]);
    const allocationPanel = useMemo(() => (
        <PortfolioAllocation
            holdings={summary.holdings}
            cash={summary.cash}
            baseCurrency={summary.baseCurrency}
            netValue={summary.totalValue}
            equityValue={summary.equityValue}
            grossExposureValue={summary.grossExposureValue}
            marginDebt={summary.marginDebt}
            valuationComplete={summary.status !== 'incomplete_fx' && summary.status !== 'incomplete_valuation'}
        />
    ), [summary.holdings, summary.cash, summary.baseCurrency, summary.totalValue, summary.equityValue, summary.grossExposureValue, summary.marginDebt, summary.status]);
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
                        {/* En móvil, el CTA aprovecha el espacio libre. Caja, PDF y
                            actualizar conservan su área táctil sin dejar un icono solo en otra fila. */}
                        <div className="grid grid-cols-[minmax(0,1fr)_auto_auto_auto] items-center gap-2 max-sm:[&>button]:px-2 max-sm:[&>button:first-child]:wrap-anywhere sm:flex sm:shrink-0 sm:flex-wrap">
                            <AddTransactionButton userId={userId} />
                            <CashBalanceDialog baseCurrency={summary.baseCurrency} />
                            <PortfolioReportButton />
                            <RefreshPortfolioButton userId={userId} />
                        </div>
                    </div>
                </div>

                {activeTab === 'resumen' ? (
                    <div className="mb-4"><PortfolioNetWorth summary={summary} /></div>
                ) : null}

                {hubIndex ? (
                    <>
                        <details className="mb-4 rounded-lg border border-gray-700/60 bg-surface-1 sm:hidden">
                            <summary className="min-h-11 cursor-pointer px-3 py-2.5 text-sm font-medium text-gray-100">
                                {ti('portfolio.tabs.moreTools')}
                            </summary>
                            <div className="px-3 pb-3">{hubIndex}</div>
                        </details>
                        <div className="mb-6 hidden sm:block">{hubIndex}</div>
                    </>
                ) : null}

                {partialMessage ? (
                    <Suspense fallback={null}>
                        <Stream promise={partialMessage} render={(message) => message ? (
                            <div className="mb-4 rounded-lg border border-gray-800 bg-surface-1 p-3 text-sm text-gray-300" role="status">
                                {ti('portfolio.tabs.partialNotice', { message })}
                            </div>
                        ) : null} />
                    </Suspense>
                ) : null}

                {/* Tabs Navigation */}
                <Tabs value={activeTab} onValueChange={handleTabChange} className="w-full">
                {/* TabsList: en móvil envuelve en varias filas (sin scroll horizontal, las 8 pestañas a la vista); en pantallas anchas, fila única con la activa visible y flechas de Radix con teclado. */}
                <TabsList aria-label={ti('portfolio.tabs.region')} className="mb-4 overscroll-x-contain scroll-px-3">
                    <TabsTrigger
                        value="resumen"
                        className={TAB_TRIGGER_CLASS}
                    >
                        <LayoutDashboard aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabSummary')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="historial"
                        onPointerEnter={() => preloadTabChunk('historial')}
                        onFocus={() => preloadTabChunk('historial')}
                        className={TAB_TRIGGER_CLASS}
                    >
                        <LineChart aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabHistory')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="posiciones"
                        onPointerEnter={() => preloadTabChunk('posiciones')}
                        onFocus={() => preloadTabChunk('posiciones')}
                        className={TAB_TRIGGER_CLASS}
                    >
                        <Briefcase aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabPositions')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="movimientos"
                        onPointerEnter={() => preloadTabChunk('movimientos')}
                        onFocus={() => preloadTabChunk('movimientos')}
                        className={TAB_TRIGGER_CLASS}
                    >
                        <History aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabTransactions')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="dividendos"
                        onPointerEnter={() => preloadTabChunk('dividendos')}
                        onFocus={() => preloadTabChunk('dividendos')}
                        className={TAB_TRIGGER_CLASS}
                    >
                        <Coins aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabDividends')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="prevision"
                        onPointerEnter={() => preloadTabChunk('prevision')}
                        onFocus={() => preloadTabChunk('prevision')}
                        className={TAB_TRIGGER_CLASS}
                    >
                        <TrendingUp aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabForecast')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="factores"
                        onPointerEnter={() => preloadTabChunk('factores')}
                        onFocus={() => preloadTabChunk('factores')}
                        className={TAB_TRIGGER_CLASS}
                    >
                        <Brain aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabFactors')}
                    </TabsTrigger>
                    <TabsTrigger
                        value="patrimonio"
                        onPointerEnter={() => preloadTabChunk('patrimonio')}
                        onFocus={() => preloadTabChunk('patrimonio')}
                        className={TAB_TRIGGER_CLASS}
                    >
                        <Landmark aria-hidden="true" className="hidden h-4 w-4 sm:block" />
                        {ti('portfolio.tabs.tabWealth')}
                    </TabsTrigger>
                </TabsList>

                {/* Tab: Resumen */}
                {/* Jerarquia movil (<sm) por order, sin tocar el orden de
                    escritorio: vistazo (1), alerta de concentracion (2),
                    dia (3), grafico + distribucion (4) y despues lo
                    secundario: explicacion por nivel (5), frescura (6),
                    detalle de valoracion (7), rayos X (8) y alcance/coste
                    (9). Los envoltorios son max-sm:contents para que sus
                    hijos sean los items flex solo en movil. */}
                <TabsContent value="resumen" className="mt-0 flex min-w-0 flex-col [&>*]:min-w-0">
                    {/* Densidad por nivel: el resumen en llano («En
                        llano» + siguiente paso + guía por nivel) vive
                        una sola vez, en PortfolioBeginnerRamp dentro de
                        PortfolioAtAGlance. Aquí había un segundo bloque
                        «En llano»/«Siguiente paso» (PlainSummary) a dos
                        tarjetas de distancia: mismo texto para Simple e
                        Intermedio, ruido en la primera pantalla. */}
                    <div className="max-sm:contents">
                        <PortfolioAtAGlance summary={summary} tearsheet={activeTearsheet ?? EMPTY_TEARSHEET_STREAM} hideNetWorth mobileHierarchy />
                    </div>
                    <div className="max-sm:contents">{dailyDecision}</div>
                    {/* Detalle de la valoración actual (fechas y caja por
                        divisa): vive en Resumen, junto a la valoración.
                        En Historial solo va la serie (tearsheet de
                        rentabilidad y reconstrucción); los movimientos
                        tienen su pestaña. */}
                    <div className="max-sm:order-7">{dataNoticeDetails}</div>
                    <div className="max-sm:order-8">{xrayPanel}</div>
                    {/* Métricas en fila */}
                    {summaryMetrics}

                    {/* Grid: valor de la cartera + distribución */}
                    <div className="grid grid-cols-1 items-start gap-4 max-sm:order-4 lg:grid-cols-2">
                        {/* Panel Izquierdo: Valor de la cartera */}
                        <div className="surface-card bg-surface-1 border border-gray-700/60 rounded-xl p-4 sm:p-6">
                            <div className="flex flex-col gap-3 mb-4 sm:flex-row sm:items-center sm:justify-between">
                                <h2 className="flex items-center gap-1 text-gray-400 text-sm font-medium">{ti('portfolio.tabs.chartTitle')}<InfoTip label={ti('portfolio.tabs.chartTitle')}><p>{ti('portfolio.navChart.help')}</p></InfoTip></h2>
                                {activeScores ? (
                                    <Suspense fallback={<TimedTabFallback timeoutMs={CHART_TIMEOUT_MS} skeleton={<NavPeriodButtonsFallback />} />}>
                                        <NavPeriodButtons promise={activeScores} chartPeriod={chartPeriod} setChartPeriod={setChartPeriod} valuation={navValuation} />
                                    </Suspense>
                                ) : (
                                    <TimedTabFallback timeoutMs={CHART_TIMEOUT_MS} skeleton={<NavPeriodButtonsFallback />} />
                                )}
                            </div>

                            {/* Sin repetir valor total ni ganancia: ya van en el
                                resumen fijo y en las tarjetas de coste/ganancia.
                                Aquí solo quedan los estados que el gráfico no
                                puede contar (cartera vacía, coste en revisión). */}
                            {summary.holdings.length === 0 ? (
                                <div className="mb-4 mt-2">
                                    <p className="text-sm text-gray-400">{ti('portfolio.tabs.emptyPortfolio')}</p>
                                </div>
                            ) : null}

                            {/* Gráfico de área + aviso de reconstrucción */}
                            {activeScores ? (
                                <Suspense fallback={<TimedTabFallback timeoutMs={CHART_TIMEOUT_MS} skeleton={<div className="h-[200px]"><NavChartLoading /></div>} />}>
                                    <NavChartBody promise={activeScores} chartPeriod={chartPeriod} baseCurrency={summary.baseCurrency} currentValue={currentValueWithoutNavHistory(summary)} valuation={navValuation} />
                                </Suspense>
                            ) : (
                                <TimedTabFallback timeoutMs={CHART_TIMEOUT_MS} skeleton={<div className="h-[200px]"><NavChartLoading /></div>} />
                            )}
                        </div>

                        {/* Panel Derecho: Pie Chart Completo */}
                        {allocationPanel}
                    </div>

                </TabsContent>

                {/* Tab: Historial: solo la serie — estadísticas de
                    rentabilidad (Sharpe, drawdown, acierto) derivadas de
                    las valoraciones guardadas y su reconstrucción. La
                    valoración actual y su detalle (fechas, caja) van en
                    Resumen; los movimientos, en Movimientos. */}
                <TabsContent value="historial" className="mt-0">
                    <div>
                        {activeTearsheet ? (
                            <Suspense fallback={<TimedTabFallback skeleton={<TabSkeleton />} />}>
                                <Stream promise={activeTearsheet} render={(result) => <TearsheetStreamPanel result={result} userId={userId} />} />
                            </Suspense>
                        ) : <TimedTabFallback skeleton={<TabSkeleton />} />}
                    </div>
                </TabsContent>

                {/* Tab: Posiciones */}
                {/* Tab: Prevision */}
                <TabsContent value="prevision" className="mt-0">
                    <SavingsProjection />
                    <h2 className="mb-3 text-lg font-semibold text-gray-100">{ti('portfolio.tabs.forecastTitle')}</h2>
                    {activeForecast ? (
                        <Suspense fallback={<TimedTabFallback skeleton={<TabSkeleton />} />}>
                            <Stream promise={activeForecast} render={(result) => result.value ? (
                                <>
                                    {/* Cobertura declarada una sola vez, en la
                                        descripción del panel de previsión (con las
                                        excluidas y su motivo debajo): sin banner
                                        rojo/amarillo repetido encima. */}
                                    <PortfolioForecast forecast={result.value} ti={ti} f={f} />
                                </>
                            ) : (
                                <p className="rounded-lg border border-gray-700/70 bg-gray-800/20 p-3 text-sm text-gray-300" role="status">
                                    {ti('portfolio.tabs.forecastError')}
                                </p>
                            )} />
                        </Suspense>
                    ) : <TimedTabFallback skeleton={<TabSkeleton />} />}
                </TabsContent>

                <TabsContent value="dividendos" className="mt-0">
                    {activeDividends ? (
                        <Suspense fallback={<TimedTabFallback skeleton={<TabSkeleton />} />}>
                            <Stream promise={activeDividends} render={(result) => result.value ? (
                                <PortfolioDividends projection={result.value} userId={userId} ti={ti} f={f} />
                            ) : (
                                <p className="rounded-lg border border-gray-700/70 bg-gray-800/20 p-3 text-sm text-gray-300" role="status">
                                    {ti('portfolio.tabs.dividendsError')}
                                </p>
                            )} />
                        </Suspense>
                    ) : <TimedTabFallback skeleton={<TabSkeleton />} />}
                </TabsContent>

                <TabsContent value="posiciones" className="mt-0">
                    <PortfolioHoldings holdings={summary.holdings} userId={userId} cash={summary.cash} baseCurrency={summary.baseCurrency} fxRates={summary.fxRates}
                        cashAsOf={summary.cashAsOf ?? (summary.quality ? cashFreshness(summary.quality).cashDate ?? null : null)}
                        positionsAsOf={summary.positionsAsOf ?? (summary.quality ? cashFreshness(summary.quality).positionsDate ?? null : null)} />
                </TabsContent>

                {/* Tab: Movimientos */}
                <TabsContent value="movimientos" className="mt-0">
                    <div className="max-w-4xl">
                        <p className="mb-3"><PlanFinanceLink /></p>
                        {/* La lectura del mercado no debe desplazar los filtros ni las operaciones.
                            Con teclado se puede saltar al resumen sin recorrer hasta 50 filas. */}
                        <a className="skip-link" href="#portfolio-market-moves">{ti('portfolio.moves.title')}</a>
                        {activeHistory ? (
                            <Suspense fallback={<TimedTabFallback skeleton={<TabSkeleton />} />}>
                                <Stream promise={activeHistory} render={(result) => (
                                    <PortfolioHistory page={result.value} userId={userId} error={result.error} />
                                )} />
                            </Suspense>
                        ) : <TimedTabFallback skeleton={<TabSkeleton />} />}
                        <div id="portfolio-market-moves" tabIndex={-1} className="mt-6 scroll-mt-24">
                            {activeMoves ? (
                                <Suspense fallback={<TimedTabFallback skeleton={<TabSkeleton />} />}>
                                    <Stream promise={activeMoves} render={(result) => (
                                        <PortfolioMoves digest={result.value} error={result.error} />
                                    )} />
                                </Suspense>
                            ) : <TimedTabFallback skeleton={<TabSkeleton />} />}
                        </div>
                    </div>
                </TabsContent>

                {/* Tab: factores calculados */}
                <TabsContent value="factores" className="mt-0">
                    {activeScores ? (
                        <Suspense fallback={<TimedTabFallback skeleton={<TabSkeleton />} />}>
                            <Stream promise={activeScores} render={(result) => <PortfolioScores scores={result.value} loadError={result.error ?? (result.value.loadError ? ti('portfolio.scoresExtra.loadError') : null)} />} />
                        </Suspense>
                    ) : <TimedTabFallback skeleton={<TabSkeleton />} />}
                </TabsContent>

                <TabsContent value="patrimonio" className="mt-0">
                    {activeWealth ? (
                        <Suspense fallback={<TimedTabFallback skeleton={<TabSkeleton />} />}>
                            <Stream promise={activeWealth} render={(result) => result.value ? (
                                <PortfolioWealth initial={result.value} />
                            ) : (
                                <p className="rounded-lg border border-gray-700/70 bg-gray-800/20 p-3 text-sm text-gray-300" role="status">
                                    {ti('portfolio.wealth.loadError')}
                                </p>
                            )} />
                        </Suspense>
                    ) : <TimedTabFallback skeleton={<TabSkeleton />} />}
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


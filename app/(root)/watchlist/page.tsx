import { createSsrTimer } from '@/lib/home/ssr-timing';
import { ABSENCE_TOKEN, majorityMissing } from '@/lib/absence';
import ValuationSummaryGrid from '@/components/research/LazyValuationSummaryGrid';
import { watchlistSummaryQuotes } from '@/lib/watchlist/summary-quotes';
import { InfoTip } from '@/components/ui/info-tip';
import { AdvancedDetail, BeginnerNote, PlainSummary } from '@/components/ui/experience-mode';
import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { TrackedAnalysisStatus } from '@/components/common/TrackedAnalysisStatus';
import type { TrackedAnalysisStatus as AnalysisStatus } from '@/lib/tracked-analysis-status';
import { changeDirection, changeToneClass, formatPriceChange, todayLocal } from '@/lib/format';
import type { Metadata } from 'next';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getWatchlistState, getWatchlistThesisCoverage, getWatchlistEntryData, getWatchlistMonitor, type WatchlistEntryData, type WatchlistMonitorItem } from '@/lib/actions/watchlist.actions';
import { getResearchCompaniesBasics, getResearchCompanyBasics, type ResearchCompanyBasics } from '@/lib/actions/market-workspace.actions';
import { getProfile } from '@/lib/actions/finnhub.actions';
import { isTickerNotFound } from '@/lib/watchlist/lookup-status';
import { type ValueRank, valueRankEvidenceParams, valueRankKey } from '@/lib/watchlist/value-rank';
import { selectDatedClose } from '@/lib/market/quote-freshness';
import CanonicalCutoffLine from '@/components/common/CanonicalCutoffLine';
import { priceSessionDate } from '@/lib/market/canonical-cutoff';
import type { Locale } from '@/lib/i18n/locale';
import { fetchDatedChanges, type DatedChange } from '@/lib/market/dated-change';
import { BarChart3, ChevronRight, Eye, LayoutList, Newspaper, TrendingUp, TrendingDown } from 'lucide-react';
import Link from 'next/link';
import { Suspense, type ReactNode } from 'react';
import { WatchlistMembership, WatchlistEntry, WatchlistCount } from '@/components/watchlist/WatchlistMembership';
import WatchlistRemoveButton from '@/components/watchlist/WatchlistRemoveButton';
import WatchlistBuyAction from '@/components/watchlist/WatchlistBuyAction';
import WatchlistAddButton from '@/components/watchlist/WatchlistAddButton';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import WatchlistRefreshButton from '@/components/watchlist/WatchlistRefreshButton';
import WatchlistColumnsPicker from '@/components/watchlist/WatchlistColumnsPicker';
import SavedViewsBar from '@/components/share/SavedViewsBar';
import ExportCsvButton from '@/components/ui/ExportCsvButton';
import { toCsvTable } from '@/lib/export/download-csv';
import DcaLevelBadge from '@/components/watchlist/DcaLevelBadge';
import PortfolioWeightBadge from '@/components/watchlist/PortfolioWeightBadge';
import { canonicalValueRank, contextualTags, extremeRatioSide, fairValueReading, valuationBreakdown, valueRankCoverage, type ValuationMonitorLike } from '@/lib/watchlist/list-overview';
import { boundedSafetyMargin } from '@/lib/research/valuation-summary';
import { formatPriceProvenance, priceSourceLabel } from '@/lib/market/price-provenance';
import { partitionWatchlistByData, sortWatchlistRows } from '@/lib/watchlist/sort-rows';
import { peNdNote } from '@/lib/watchlist/pe-nd-reason';
import { WATCHLIST_ROW_BUDGET_MS, WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS, watchlistMonitorBudgetMs, withinBudget } from '@/lib/watchlist/read-budget';
import { marketCapGapReason, type MarketCapGapReason } from '@/lib/watchlist/market-cap-gap';
import { emptyWatchlistEntry } from '@/lib/watchlist/entry-fallback';
import New13fSection from '@/components/watchlist/New13fSection';
import { getWatchlistNew13f } from '@/lib/actions/watchlist-new-13f.actions';
import DcaSignalsPanel from '@/components/watchlist/DcaSignalsPanel';
import { getDcaSignals } from '@/lib/actions/dca-signals.actions';
import { getPortfolioFxContext } from '@/lib/actions/portfolio.actions';
import type { DcaSignalItem } from '@/lib/dca/types';
import ExtendedHoursLine from '@/components/common/ExtendedHoursLine';
import AnalystTargetLine from '@/components/common/AnalystTargetLine';
import QuickAlertButton from '@/components/research/QuickAlertButton';
import { has52WeekRangeHistory, periodReturnPct, rangeDistances, rangeInPriceUnit } from '@/lib/watchlist/performance';
import { Badge } from '@/components/ui/badge';
import { Explained } from '@/components/ui/explained';
import { Card, CardContent } from "@/components/ui/card";
import {
    Table,
    TableBody,
    TableCaption,
    TableCell,
    TableHead,
    TableHeader,
    TableRow,
} from "@/components/ui/table";

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return { title: t('watchlist.page.overview.listTitle'), description: t('watchlist.page.metaDescription') };
}

// Los 16 campos de cotización/métricas son los de WatchlistEntryData (la
// acción que los resuelve): la fila los hereda y solo añade lo de vista.
interface WatchlistStock extends WatchlistEntryData {
    analysis?: AnalysisStatus | null;
    monitor: WatchlistMonitorItem | null;
    monitorSkipped?: boolean;
    /** true = la cadena de cotización agotó su presupuesto (3 s): las celdas
        sin dato lo dicen como espera, nunca como fallo de la fuente. */
    timedOut: boolean;
    addedAt: Date;
}

type DatedMap = Record<string, DatedChange>;

/** La fila, su orden y la valoración usan una misma sesión y una sola fuente. */
function applyDated<T extends WatchlistEntryData>(entry: T, dated: DatedMap): T {
    if (entry.priceKind === 'live') return entry;
    const d = selectDatedClose(dated[entry.symbol.trim().toUpperCase()], entry);
    if (!d) return entry;
    return {
        ...entry, price: d.price, currency: d.currency || null, change: d.change, changePercent: d.changePercent,
        previousClose: d.previousClose, priceKind: 'close', priceAsOf: d.date, priceSource: d.source, priceTimestamp: null,
    };
}

/** Repinta la fila entera con el cierre datado cuando llega la promesa compartida. */
async function DatedRow<T extends WatchlistEntryData>({ stock, promise, render }: { stock: T; promise: Promise<DatedMap>; render: (stock: T) => ReactNode }) {
    const dated = await boundedSlot(promise) ?? {};
    return <>{render(applyDated(stock, dated))}</>;
}

/** La única fecha de corte canónica de la lista, con los conteos de la
 * página visible: llega por streaming con las mismas promesas que las
 * filas (entradas + cierres datados, misma selección applyDated), sin
 * bloquear el documento. Antes solo cada fila declaraba su cierre y la
 * lista mezclada se leía como foto de un mismo día. */
async function CutoffStream({ stocksPromise, datedPromise, locale }: {
    stocksPromise: Promise<WatchlistStock[]>;
    datedPromise: Promise<DatedMap>;
    locale: Locale;
}) {
    const [stocks, dated] = await Promise.all([boundedSlot(stocksPromise), boundedSlot(datedPromise)]);
    if (!stocks) return <CanonicalCutoffLine locale={locale} className="mt-1" />;
    return (
        <CanonicalCutoffLine
            locale={locale}
            className="mt-1"
            values={stocks.map((stock) => priceSessionDate(applyDated(stock, dated ?? {})))}
        />
    );
}

/** Badge «No encontrado» por streaming: el documento NO espera al perfil del
    proveedor (Finnhub getProfile, que en frío agota su presupuesto de 3 s
    después de los basics). Medido en prod (rendimiento móvil, 2026-11-14):
    LCP 10 s con la primera empresa a 7,5 s. Mismo patrón que DatedRow. */
async function NotFoundBadgeStream({ promise, render }: { promise: Promise<boolean>; render: (notFound: boolean) => ReactNode }) {
    // Acotado como el resto de slots: si basics/perfil se cuelgan, el badge
    // resuelve a «sin badge» en vez de dejar el Suspense abierto sin fin.
    const notFound = await boundedSlot(promise) ?? false;
    return <>{render(notFound)}</>;
}

type DcaSignalsResult = Awaited<ReturnType<typeof getDcaSignals>>;

/** Panel DCA por streaming (autorizado por Nico, 2026-11-14): getDcaSignals
    medido a 7,9 s en prod bloqueaba el documento entero (`await` antes del
    return). Ahora el panel aparece cuando llega la promesa. Lógica, datos y
    componentes DCA intactos: solo cambia DÓNDE se espera la promesa. */
async function DcaPanelStream({ promise, ti, locale }: { promise: Promise<DcaSignalsResult>; ti: Parameters<typeof DcaSignalsPanel>[0]['ti']; locale: Parameters<typeof DcaSignalsPanel>[0]['locale'] }) {
    const dca = await boundedSlot(promise);
    if (!dca) return <DcaSignalsPanel data={null} unavailable ti={ti} locale={locale} />;
    return <DcaSignalsPanel data={dca.data} unavailable={dca.unavailable} ti={ti} locale={locale} />;
}

/** Badge DCA de la fila por streaming: sin señal el badge compacto no pinta
    nada, así que la fila no lo necesita para el primer pintado. La selección
    por símbolo es la MISMA de antes (Map: si viniera un duplicado, gana el
    último) — solo cambia DÓNDE se espera la promesa, nunca qué dato se elige. */
async function DcaBadgeStream({ promise, symbol }: { promise: Promise<DcaSignalsResult>; symbol: string }) {
    const dca = await boundedSlot(promise);
    if (!dca) return null;
    const dcaBySymbol = new Map<string, DcaSignalItem>((dca.data?.items ?? []).map((item) => [item.symbol.toUpperCase(), item]));
    return <DcaLevelBadge item={dcaBySymbol.get(symbol)} signalMonths={dca.data?.signal_months ?? null} compact />;
}

/** La ficha ya es navegable con el símbolo. No mostrar cifras, acciones
    ni «sin datos» hasta conocer la bolsa y la divisa del listado real. */
async function BasicsRowStream({ promise, render }: {
    promise: Promise<ResearchCompanyBasics | null>;
    render: (basics: ResearchCompanyBasics | null) => ReactNode;
}) {
    // Sin basics a tiempo la fila sale parcial (símbolo y enlace), no en
    // «Cargando…» permanente.
    return <>{render(await boundedSlot(promise))}</>;
}

type SettledEntry = { ok: true; value: WatchlistEntryData | null } | { ok: false };

/**
 * Presupuesto único de los slots por streaming (filas, objetivo, métricas
 * del monitor, cobertura, grid, DCA, 13F): pasado este plazo el slot pinta
 * su parcial/error con reintento en vez de quedarse en «Cargando…» sin fin.
 * La lectura cortada sigue en vuelo y calienta la caché para el reintento.
 */
const ENTRY_DATA_BUDGET_MS = WATCHLIST_ROW_BUDGET_MS;

/** Promesa de slot acotada: valor, o null si tarda más del presupuesto o falla. */
async function boundedSlot<T>(promise: Promise<T>, budgetMs: number = ENTRY_DATA_BUDGET_MS): Promise<T | null> {
    return withinBudget(promise.catch(() => null), budgetMs).then((r) => r.value);
}

/** Fila con sus datos de entrada (cotización viva, cap, PER) por streaming:
    el documento pinta la fila con los basics del master y estos datos llegan
    cuando resuelve la cadena (3 s de presupuesto por símbolo en frío; primera
    empresa a 7,5 s y LCP 10 s medidos en prod, 2026-11-14). El estado final
    no cambia: mismo render, mismo «sin datos» explícito mientras no hay dato. */
async function EntryRowStream({ promise, render }: { promise: Promise<SettledEntry>; render: (settled: SettledEntry) => ReactNode }) {
    // Parcial al vencer el presupuesto (fila con basics/cierre datado vía
    // DatedRow): sin esto la fila entera —objetivo de analistas incluido—
    // quedaba en esqueleto mientras basics+entrada encadenaban esperas.
    const settled = await boundedSlot(promise) ?? { ok: true as const, value: null };
    return <>{render(settled)}</>;
}

/** Piezas de página que necesitan las entradas resueltas (grid de
    valoraciones, leyenda de cap N/D): llegan por streaming, como las filas. */
async function StocksStream({ promise, fallback, render }: { promise: Promise<WatchlistStock[]>; fallback: WatchlistStock[]; render: (stocks: WatchlistStock[]) => ReactNode }) {
    // Parcial con las filas ya pintadas si las entradas no llegan a tiempo.
    const stocks = await boundedSlot(promise);
    return <>{render(stocks ?? fallback)}</>;
}

// Una única lectura de FX por página. Ni los nombres ni el orden de las
// filas dependen de la conversión del objetivo de analistas.
async function AnalystTargetStream({ promise, stock }: {
    promise: ReturnType<typeof getPortfolioFxContext>;
    stock: WatchlistStock;
}) {
    // El FX es solo para convertir el objetivo a la divisa de la fila: si
    // tarda, la línea sale sin conversión (objetivo en su divisa, etiquetado)
    // en vez de quedarse en «…» sin fin tras esta promesa (móvil 14-dic).
    // El propio objetivo ya tiene su timeout de UI con reintento.
    // Presupuesto corto: la línea (y su petición en cliente) no espera al FX;
    // si no llega, el objetivo sale en su divisa etiquetada, sin conversión.
    const fx = await withinBudget(promise.catch(() => null), 300).then((r) => r.value);
    const locale = await getLocale();
    return <AnalystTargetLine discreetEmpty symbol={stock.symbol} quoteSymbol={stock.quoteSymbol} currency={stock.currency} referencePrice={stock.price} referencePriceProvenance={formatPriceProvenance({ source: stock.priceSource, timestamp: stock.priceKind === 'live' ? stock.priceTimestamp : null, date: stock.priceKind === 'close' ? stock.priceAsOf?.slice(0, 10) : null }, locale === 'en' ? 'en' : 'es')} fxRates={fx?.fxRates} baseCurrency={fx?.baseCurrency} />;
}

async function ThesisCoverageStream({ promise, formatNumber, t }: {
    promise: ReturnType<typeof getWatchlistThesisCoverage>;
    formatNumber: Awaited<ReturnType<typeof getFormat>>['formatNumber'];
    t: Awaited<ReturnType<typeof getT>>;
}) {
    // La cobertura tiene presupuesto propio (7 s, read-budget), no el de
    // fila (3 s): cortarla a los 3 s declaraba «no disponible» una
    // respuesta que llegaba a los 4-7 s con el backend cargado. El slot
    // es streaming y no bloquea la tabla; margen de entrega como el
    // monitor.
    const result = await boundedSlot(promise, WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS + 500);
    // El timeout resuelve a null; la acción declara un error de lectura
    // mediante unavailable. Ambos deben poder recuperarse en la misma vista.
    if (!result?.coverage || result.unavailable) {
        return <span role="status">
            {t('watchlist.page.slotUnavailable')}{' '}
            <ResearchRetryButton
                label={t('watchlist.page.slotRetry')}
                className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200"
            />
        </span>;
    }
    const { coverage } = result;
    // Pausar un valor lo excluye del denominador activo, no del total.
    if (!coverage.evaluated) return coverage.paused > 0 ? t('watchlist.page.thesisCoveragePaused') : null;
    return <>
        {t('watchlist.page.thesisCoverage', {
            covered: coverage.covered, evaluated: coverage.evaluated,
            pct: formatNumber(coverage.coverage_pct, { maximumFractionDigits: 1 }),
        })}
        {t('watchlist.page.thesisCoverageTotal', { total: coverage.followed })}
        {coverage.generating > 0 ? t('watchlist.page.thesisCoverageGenerating', { count: coverage.generating }) : null}
    </>;
}

type MonitorData = Awaited<ReturnType<typeof getWatchlistMonitor>>;

async function readMonitorSlot(promise: Promise<MonitorData>, symbolCount: number = 0): Promise<MonitorData> {
    // Presupuesto de la lectura según el tamaño de la lista más margen de
    // entrega (read-budget): el fijo de 7,5 s cortaba listas de más de
    // una oleada de lotes (56 empresas = 5 lotes) con la segunda oleada
    // aún sin empezar y pintaba «Valoración no disponible» en la primera
    // carga, aunque la lectura en vuelo llegaba poco después.
    return await boundedSlot(promise, watchlistMonitorBudgetMs(symbolCount) + 500)
        ?? { items: {}, earningsStatus: 'unavailable', unavailable: true, stale: false, staleAsOf: null, missing: [] };
}

async function MonitorStockStream({ promise, symbolCount, render }: { promise: Promise<MonitorData>; symbolCount?: number; render: (data: MonitorData) => ReactNode }) {
    return <>{render(await readMonitorSlot(promise, symbolCount))}</>;
}

async function DatedValuationGrid({ stocks, promise, render }: { stocks: WatchlistStock[]; promise: Promise<DatedMap>; render: (stocks: WatchlistStock[]) => ReactNode }) {
    // Único slot que quedaba sin acotar: fetchDatedChanges puede tardar
    // ~17 s con su reintento y el grid se quedaba en «Cargando…». Parcial
    // con las filas sin datar; la lectura sigue y calienta caché.
    const dated = await boundedSlot(promise) ?? {};
    // Las tarjetas se componen con las MISMAS filas datadas que la tabla
    // (applyDated entero: precio y divisa). Antes solo se parcheaba el
    // precio si era null y el override de valor justo ya venía calculado
    // con el precio sin datar: margen de tarjeta y de fila podían diferir.
    return <>{render(stocks.map((stock) => applyDated(stock, dated)))}</>;
}

// 24 filas por página: con 12, una lista de 56 eran 5 páginas en
// escritorio y la valoración de la mitad de la lista quedaba tras
// paginar (re-test 20-dic-2026). El monitor ya lee la lista entera en
// lotes de 12 y analistas trocea en grupos de 12, así que el coste
// extra es cotizar 12 filas más por carga, en streaming y con los
// mismos presupuestos por fila; en móvil la página es más larga,
// pero cada tarjeta estrecha ya va recortada a lo esencial.
const PAGE_SIZE = 24;
// Gracia de presentación, no un timeout de datos. Evita un segundo
// esqueleto en caché caliente; en frío cada símbolo continúa en vuelo.
const BASICS_PAINT_BUDGET_MS = 100;

export default async function WatchlistPage({
    searchParams,
}: {
    searchParams: Promise<{ page?: string; sort?: string; dir?: string; cols?: string }>;
}) {
    // Solo observabilidad (lib/home/ssr-timing.ts): atribuye el TTFB de la página.
    const ssr = createSsrTimer();
    // Señales DCA (watchlist + cartera) en paralelo con el resto de la página.
    const dcaPromise = getDcaSignals();
    // userId para el alta de «Registrar compra» (misma sesión cacheada por
    // petición que usan las acciones de esta página).
    const { id: userId } = await ssr.measure('auth', () => requireAuthenticatedUser());
    const new13fPromise = getWatchlistNew13f();
    // Idioma elegido en Ajustes: textos y formatos (fechas, números) por locale.
    const [t, locale] = await ssr.measure('i18n', () => Promise.all([getT(), getLocale()]));
    const { formatMarketCap, formatMarketDate, formatNumber, formatPercent, formatPrice, formatUserDateTime, na: spokenNA } = await ssr.measure('format', () => getFormat());
    const NA = ABSENCE_TOKEN;
    const [{ items: watchlistItems, unavailable, stale: stateStale }, query] = await Promise.all([ssr.measure('state', () => getWatchlistState()), searchParams]);
    // Solo las filas consumen el contexto FX de objetivos y la cobertura
    // de tesis. La vista vacía (también si falló la lectura de la lista)
    // conserva sus estados y paneles globales sin pedir esas dos lecturas.
    const fxPromise = watchlistItems.length > 0
        ? ssr.measure('fx', () => getPortfolioFxContext(userId))
        : Promise.resolve({ fxRates: [], baseCurrency: null });
    const coveragePromise = watchlistItems.length > 0
        ? ssr.measure('coverage', () => getWatchlistThesisCoverage())
        : Promise.resolve({ coverage: null, unavailable: false });
    // Exportación de la lista SEGUIDA completa (todas las filas, no la página
    // visible): solo lectura sobre el estado ya cargado, sin lecturas nuevas.
    // Solo la columna symbol, tal cual está guardada y con su cualificador
    // de mercado si lo tiene (SAN.MC, BRK.B): es el identificador que una
    // reimportación necesita; la fecha de alta no se exporta (la copia en
    // caché puede no ser la fecha real y un valor inválido rompería la
    // página). Escape RFC 4180 y anti fórmula vienen de toCsvTable.
    const watchlistCsv = toCsvTable(
        ['symbol'],
        watchlistItems.map((item) => [item.symbol]),
    );
    const requestedPage = /^\d+$/.test(query.page ?? '') ? Number(query.page) : 1;
    const totalPages = Math.max(1, Math.ceil(watchlistItems.length / PAGE_SIZE));
    const page = Math.min(totalPages, Math.max(1, Number.isSafeInteger(requestedPage) ? requestedPage : 1));

    // Orden por columna via URL (?sort=…&dir=…): estado persistente y
    // compartible sin JS, cabeceras con aria-sort. Los N/D van SIEMPRE al
    // final, en cualquier dirección: un dato ausente nunca «gana» la
    // ordenación (QA 2026-10-19: no había forma de ordenar la watchlist).
    const SORT_KEYS = ['added', 'symbol', 'price', 'fairValue', 'change', 'ret1m', 'ret1y', 'range52w', 'marketCap', 'pe', 'earnings'] as const;
    type SortKey = (typeof SORT_KEYS)[number];
    const sort: SortKey = (SORT_KEYS as readonly string[]).includes(query.sort ?? '') ? (query.sort as SortKey) : 'added';
    const dir: 'asc' | 'desc' = query.dir === 'asc' ? 'asc' : 'desc';
    const SORT_LABELS: Record<SortKey, string> = {
        added: t('watchlist.page.sort.added'), symbol: t('watchlist.page.sort.symbol'), price: t('watchlist.page.sort.price'), fairValue: t('watchlist.page.sort.fairValue'), change: t('watchlist.page.sort.change'),
        ret1m: t('watchlist.page.sort.ret1m'), ret1y: t('watchlist.page.sort.ret1y'), range52w: t('watchlist.page.sort.range52w'),
        marketCap: t('watchlist.page.sort.marketCap'), pe: t('watchlist.page.sort.pe'), earnings: t('watchlist.page.sort.earnings'),
    };
    // Ordenar por métrica exige cotizar TODA la lista, no solo la página
    // visible: es una acción explícita del usuario y el coste se asume aquí.
    const metricSort = sort !== 'added' && sort !== 'symbol';
    const monitorSort = ['fairValue', 'ret1m', 'ret1y', 'range52w', 'earnings'].includes(sort);
    // Monitor de la lista entera lanzado ya: sirve al resumen y a las
    // celdas por streaming. NO decide el orden: antes la partición del
    // orden por defecto esperaba el monitor 800 ms y, si no llegaba,
    // particionaba por estado de análisis; la misma lista salía en dos
    // órdenes distintos entre recargas según la caché estuviera caliente
    // (primera página distinta sin cambiar ningún dato). El orden solo
    // depende de datos ya resueltos al pintar (estado de análisis, que
    // viaja con la lista): determinista entre recargas, y el monitor
    // repinta celdas y resumen sin mover filas.
    const wholeListMonitorPromise = getWatchlistMonitor(watchlistItems.map((item) => item.symbol));
    const itemHasValuation = (item: (typeof watchlistItems)[number]): boolean =>
        // Tesis/análisis completado cuenta como dato; sin análisis o con
        // datos insuficientes, al grupo final (móvil 14-dic: primeras
        // filas «sin datos» con valoradas detrás).
        item.analysis?.status === 'succeeded' && item.analysis?.thesis_status !== 'insufficient_data';
    const orderedItems = sort === 'symbol'
        // Desempate por código: localeCompare empata variantes (BRK.B /
        // BRK-B, mayúsculas) y el orden entre recargas no puede depender
        // de la estabilidad del sort ni del orden de llegada.
        ? [...watchlistItems].sort((a, b) => {
            const cmp = a.symbol.localeCompare(b.symbol) || (a.symbol < b.symbol ? -1 : a.symbol > b.symbol ? 1 : 0);
            return dir === 'asc' ? cmp : -cmp;
        })
        : sort === 'added'
            ? partitionWatchlistByData(watchlistItems, itemHasValuation)
            : watchlistItems;
    // La cobertura (con/sin valoración) se declara UNA vez, en el resumen
    // de valoración; aquí no se repite el conteo bajo la paginación.
    const fetchItems = metricSort ? orderedItems : orderedItems.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
    const pageItems = fetchItems;
    const pageSymbols = fetchItems.map((item) => item.symbol);

    // Cotizar solo la página visible, no toda la lista. Los cierres datados,
    // el monitor denso (52 sem, próximos resultados, tesis) y la lectura por
    // símbolo son independientes: se lanzan a la vez. Antes iban en cadena
    // (cierres, luego monitor, luego símbolos) y el TTFB sumaba los tres tramos.
    // Con orden por métrica se espera por completo antes de ordenar; sin él la
    // fila se pinta sin cierre y el cierre datado la repinta vía <Suspense>
    // (la ruta /api/market/changes no bloquea el documento).
    const datedChangesPromise = fetchDatedChanges(pageSymbols);
    // Monitor: UNA lectura de la lista entera sirve filas, resumen,
    // puesto y tarjetas (ver monitorPromise abajo).
    // UNA lectura del monitor para cabecera, filas, puesto y tarjetas.
    // Antes, con lista larga, las filas leían la página y la cabecera la
    // lista entera en dos peticiones que podían divergir (una fallaba y
    // la otra no: cabecera 0/55 con filas valoradas, o al revés).
    const monitorPromise = wholeListMonitorPromise;
    const overviewMonitorPromise = wholeListMonitorPromise;
    // La línea pre/post-mercado (decorativa) NO se espera en el render:
    // la pide el cliente tras el primer pintado (components/watchlist/
    // ExtendedHoursLine). Antes cada carga en frío pagaba el tope de 700 ms
    // por símbolo aunque el dato sea secundario.
    // Presupuesto por símbolo: en una instancia fría la cadena de cotización
    // (Finnhub con cuota free compartida -> respaldo Yahoo con 5 s de timeout
    // por símbolo) medida en prod estiraba el documento a 7-9 s. Pasado el
    // presupuesto la fila usa el CIERRE DATADO de fetchDatedChanges (misma
    // fuente que Movers y Mercado, etiquetado «Cierre <fecha>», F358), nunca
    // un «sin datos» fabricado ni una espera ilimitada. Las lecturas siguen
    // en vuelo y calientan las cachés para la siguiente carga.
    // El master (nombre, bolsa, divisa) en UNA petición agregada al backend,
    // fuera del presupuesto: antes era un GET /api/companies/{ticker} por
    // símbolo y carga (20+ round trips; oleada de 16 medida en prod a ~0,9 s,
    // 2026-10-30). Si el backend aún no sirve el agregado (despliegue
    // escalonado front/back) se mantiene la oleada por símbolo.
    const batchedBasics = ssr.measure('basics', () => getResearchCompaniesBasics(pageSymbols));
    const basicsPromises = pageItems.map(async (item) => {
        const symbol = item.symbol.trim().toUpperCase();
        const batch = await batchedBasics;
        return batch ? batch[symbol] ?? null : getResearchCompanyBasics(symbol);
    });
    const entryPromises = pageItems.map(async (item, index) => {
        // El backend puede empezar por símbolo, pero la acción no lanza la
        // cotización hasta verificar el listado. Se conserva el presupuesto:
        // la espera del lote no cuenta, el respaldo individual sí.
        const entry = getWatchlistEntryData(item.symbol, basicsPromises[index]).then(
            (value) => ({ ok: true as const, value }),
            () => ({ ok: false as const }),
        );
        await batchedBasics;
        let timer: ReturnType<typeof setTimeout> | undefined;
        try {
            return await Promise.race([
                entry,
                new Promise<{ ok: true; value: null }>((resolve) => {
                    timer = setTimeout(() => resolve({ ok: true, value: null }), ENTRY_DATA_BUDGET_MS);
                }),
            ]);
        } finally {
            // Sin clearTimeout el temporizador mantiene la instancia despierta.
            if (timer) clearTimeout(timer);
        }
    });
    // «No encontrado»: solo para filas fuera del master, con el mismo criterio
    // que la ficha (perfil del proveedor sin nombre propio). La promesa NO se
    // espera: el badge llega por streaming (NotFoundBadgeStream) porque en
    // frío esta lectura agotaba su presupuesto de 3 s tras los basics y
    // estiraba el documento (LCP 10 s medido en prod, 2026-11-14).
    const notFoundPromises = basicsPromises.map((basicsPromise, index) =>
        basicsPromise
            .then((basics) => {
                if (basics) return false;
                const symbol = pageItems[index].symbol.trim().toUpperCase();
                let timer: ReturnType<typeof setTimeout> | undefined;
                return Promise.race([
                    getProfile(symbol).then((profile) => isTickerNotFound(basics, profile, symbol)),
                    new Promise<boolean>((resolve) => {
                        timer = setTimeout(() => resolve(false), ENTRY_DATA_BUDGET_MS);
                    }),
                ]).finally(() => {
                    if (timer) clearTimeout(timer);
                });
            })
            .catch(() => false),
    );
    const notFoundBySymbol = new Map<string, Promise<boolean>>(
        pageItems.map((item, index) => [item.symbol.trim().toUpperCase(), notFoundPromises[index]]),
    );
    // Por alta o símbolo el orden ya se conoce. Con orden por métrica
    // hacen falta todos los datos antes de ordenar y paginar.
    const allBasics = Promise.all(basicsPromises);
    // Only sorts using the monitor wait for it. Other sorts use the already
    // ordered rows and stream the monitor's cells without moving those rows.
    // Prices and company basics retain their own shorter budgets.
    const [datedChanges, monitorData, initialBasics] = await ssr.measure('dated-monitor-basics', () => Promise.all([
        metricSort ? boundedSlot(datedChangesPromise).then((dated) => dated ?? {}) : Promise.resolve({} as DatedMap),
        monitorSort ? readMonitorSlot(monitorPromise, watchlistItems.length) : Promise.resolve({ items: {}, earningsStatus: 'pending', unavailable: false, stale: false, staleAsOf: null, missing: [] } as MonitorData),
        metricSort ? withinBudget(allBasics, 4000).then(result => result.value) : withinBudget(allBasics, BASICS_PAINT_BUDGET_MS).then(result => result.value),
    ]));
    const basicsList = initialBasics ?? [];
    // Con orden por métrica del monitor y el monitor vencido no hay valores
    // con los que ordenar: la lista va en su orden habitual, se declara junto
    // a la tabla y ninguna cabecera/indicador afirma un orden ficticio (IAW-03).
    const monitorSortUnavailable = monitorSort && monitorData.unavailable;

    // Construye la fila con la entrada ya resuelta. Precio y divisa del
    // LISTADO REAL (master), nunca del ticker desnudo: Finnhub free lo
    // resuelve en la línea US (ADR en USD u otro emisor) y contradecía la
    // ficha research (F253/F254). value null = presupuesto agotado: entrada
    // vacía con priceKind null para que el cierre datado (etiquetado) ocupe
    // la celda, pero CON nombre y divisa del master (un cierre en € no sale
    // en $). !ok = fallo de red/proveedor: todo a null para NA + «sin datos».
    const buildStock = (item: (typeof pageItems)[number], basics: ResearchCompanyBasics | null, settled: SettledEntry, dated: DatedMap): WatchlistStock => {
        if (!settled.ok) {
            return {
                ...emptyWatchlistEntry(item.symbol, null, null),
                analysis: item.analysis,
                monitor: null,
                monitorSkipped: true,
                timedOut: false,
                addedAt: item.addedAt
            };
        }
        const timedOut = settled.value === null;
        const entry: WatchlistEntryData = settled.value ?? emptyWatchlistEntry(item.symbol.trim().toUpperCase(), basics, null);
        const data = applyDated(entry, dated);
        return {
            ...data,
            analysis: item.analysis,
            monitor: monitorData.items[item.symbol.trim().toUpperCase()] ?? null,
            timedOut,
            addedAt: item.addedAt
        };
    };
    // Pintado inicial: la fila sale con los basics del master (nombre, bolsa,
    // divisa) y el monitor; la cotización viva llega por streaming.
    const initialStock = (item: (typeof pageItems)[number], basics: ResearchCompanyBasics | null): WatchlistStock => ({
        ...emptyWatchlistEntry(item.symbol.trim().toUpperCase(), basics, null),
        analysis: item.analysis,
        monitor: monitorData.items[item.symbol.trim().toUpperCase()] ?? null,
        timedOut: false,
        addedAt: item.addedAt,
    });
    // Las entradas resueltas las usan el grid de valoraciones y la leyenda de
    // cap por streaming (sin orden por métrica). Con orden por métrica se
    // espera por completo antes de ordenar, como antes.
    const entriesStocksPromise: Promise<WatchlistStock[]> = Promise.all(
        entryPromises.map(async (promise, index) => buildStock(
            pageItems[index],
            await withinBudget(basicsPromises[index].catch(() => null), ENTRY_DATA_BUDGET_MS).then((result) => result.value),
            await boundedSlot(promise) ?? { ok: true as const, value: null },
            {},
        )),
    );
    const watchlistStocks: WatchlistStock[] = metricSort
        ? await ssr.measure('entries', () => Promise.all(entryPromises.map((promise, index) => promise.then((settled) => buildStock(pageItems[index], basicsList[index] ?? null, settled, datedChanges)))))
        : pageItems.map((item, index) => initialStock(item, basicsList[index] ?? null));

    const metricValue = (stock: WatchlistStock): number | string | null => {
        switch (sort) {
            case 'price': return stock.price !== null && Number.isFinite(stock.price) && stock.price > 0 ? stock.price : null;
            // Margen de seguridad (valor justo frente a precio): ordenar
            // por él agrupa lo barato arriba; sin margen comparable, al final.
            case 'fairValue': return fairValueReading(stock.monitor, stock.price, stock.currency).margin;
            case 'change': return stock.changePercent !== null && Number.isFinite(stock.changePercent) && stock.changePercent >= -100 ? stock.changePercent : null;
            // Misma guarda que la celda (periodReturnPct): un -150 %
            // imposible se pinta N/D y debe ordenar como N/D, no como
            // la caída más extrema de la lista.
            case 'ret1m': return periodReturnPct(stock.monitor?.change_1m_pct);
            case 'ret1y': return periodReturnPct(stock.monitor?.change_1y_pct);
            // Ordena por posición en el rango: 0 = mínimo, 100 = máximo. Los
            // N/D quedan al final en ambas direcciones (sortWatchlistRows).
            case 'range52w': {
                if (!has52WeekRangeHistory(stock.monitor)) return null;
                const range = rangeInPriceUnit(stock.monitor?.low_52w, stock.monitor?.high_52w, stock.monitor?.currency, stock.currency);
                return rangeDistances(stock.price, range.low, range.high).positionPct;
            }
            case 'marketCap': return stock.marketCap !== null && Number.isFinite(stock.marketCap) && stock.marketCap > 0 ? stock.marketCap : null;
            case 'pe': return stock.peRatio !== null && stock.peRatio !== undefined && Number.isFinite(stock.peRatio) && stock.peRatio > 0 ? stock.peRatio : null;
            case 'earnings': return stock.monitor?.next_earnings_date ?? null;
            default: return null;
        }
    };
    // Contrato de orden (decisión de diseño, 2026-11-14): sin orden por
    // métrica la
    // página pinta en el orden de la watchlist desde el primer byte y cada
    // fila se repinta en el sitio al llegar su cotización. Una fila sin
    // precio YA NO se hunde al final (antes sortWatchlistRows lo hacía porque
    // la página esperaba todas las entradas): reordenar tras el pintado
    // movería filas bajo el dedo en móvil. Con orden por métrica no hay
    // cambio: se espera todo, se ordena y los N/D quedan al final.
    const sortedStocks = sortWatchlistRows(watchlistStocks, sort, dir, metricValue);
    const displayStocks = metricSort ? sortedStocks.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE) : sortedStocks;
    // Solo el orden por métrica tiene datos resueltos al componer la tabla.
    // Por alta o símbolo, los null iniciales son provisionales: ocultar la
    // columna aquí la eliminaría también de las filas que llegan después.
    // Con datos resueltos sí omitimos las columnas mayoritariamente vacías,
    // salvo la que el usuario haya elegido para ordenar.
    const hideMarketCap = metricSort && sort !== 'marketCap' && majorityMissing(displayStocks.map((st) => st.marketCap));
    const hidePe = metricSort && sort !== 'pe' && majorityMissing(displayStocks.map((st) => st.peRatio));

    // Capitalización sin dato: el motivo viaja en el title de su celda
    // discreta, sin leyenda al pie ni asteriscos en serie.
    const MARKET_CAP_GAP_TEXT: Record<MarketCapGapReason, string> = {
        timedOut: t('watchlist.page.capGap.timedOut'),
        readFailed: t('watchlist.page.capGap.readFailed'),
        notApplicable: t('watchlist.page.capGap.notApplicable'),
        unverifiable: t('watchlist.page.capGap.unverifiable'),
    };
    // IAW-14: los enlaces de ordenar/paginar no llevan cols a propósito: un
    // cols en el href nace obsoleto (la persona puede cambiar columnas en
    // cliente justo después). La elección la conserva el picker al
    // rehidratarse (localStorage, o cookie si el storage no está disponible).
    const sortHref = (key: SortKey) => {
        if (key === 'added') return '/watchlist';
        const nextDir = sort === key ? (dir === 'asc' ? 'desc' : 'asc') : key === 'symbol' ? 'asc' : 'desc';
        return `/watchlist?sort=${key}&dir=${nextDir}`;
    };
    const pageHref = (target: number) => {
        const params = new URLSearchParams();
        if (sort !== 'added') { params.set('sort', sort); params.set('dir', dir); }
        if (target > 1) params.set('page', String(target));
        const qs = params.toString();
        return qs ? `/watchlist?${qs}` : '/watchlist';
    };
    const ariaSortFor = (key: SortKey): 'ascending' | 'descending' | undefined =>
        sort === key && !monitorSortUnavailable ? (dir === 'asc' ? 'ascending' : 'descending') : undefined;
    const sortIndicator = (key: SortKey) =>
        sort === key && !monitorSortUnavailable ? <span aria-hidden="true" className="text-teal-400">{dir === 'asc' ? '▲' : '▼'}</span> : null;
    // Solo cuentan tickers con valor justo ÚNICO (tesis publicada de K o motor,
    // misma cifra que inicio y screener) y puesto frente al resto de empresas
    // valoradas: «infravalorada/sobrevalorada» (valor > precio) no anticipaba
    // nada a 12 meses; el puesto relativo sí ordenó a 24 (lib/watchlist/value-rank.ts).
    // Reserva de la franja del resumen del monitor mientras llega por
    // streaming. Con fallback=null su llegada empujaba titulo, boton de alta y
    // tabla (CLS 0.164-0.176 medido en prod, 17-nov-2026). Tambien es el
    // resultado cuando no hay ranks validos (ranked=0): devolver null ahi
    // colapsaba la reserva al resolver el stream y el contenido subia (CLS
    // inverso al resolver el stream).
    // Alturas por ancho disponible (@container): dimensionadas con la franja
    // larga medida (167 chars reales, 17-nov-2026), que ocupa 4 lineas bajo
    // 344px de contenedor, 3 bajo 640, 2 bajo 1216 y 1 por encima. Si la
    // franja sale mas corta que la reserva, el min-h solo deja aire. La franja
    // resuelta lleva las mismas min-h para conservar la altura reservada
    // (replica medida 17-nov-2026).
    const rankSummarySlotClass = "min-h-20 text-sm leading-5 @min-[344px]:min-h-15 @min-[640px]:min-h-10 @min-[1216px]:min-h-5";
    const rankSummarySlot = <p aria-hidden="true" className={rankSummarySlotClass}>&nbsp;</p>;
    const rankSummaryEl = (data: MonitorData) => {
        // Ambos resúmenes cubren toda la lista, pero miden cosas distintas.
        // El motor puede dar puesto a una cifra orientativa comparable.
        // UNA definición canónica (valueRankCoverage/canonicalValueRank):
        // la cabecera cuenta exactamente los puestos que las filas pintan,
        // derivados de la misma lectura visible; ranked nunca supera a las
        // filas con cifra ni incluye puestos de filas sin valoración,
        // caducadas o fuera de banda.
        const monitors = watchlistItems.map((item) => data.items[item.symbol.trim().toUpperCase()] ?? null);
        const rankSummary = valueRankCoverage(monitors, locale);
        if (rankSummary.ranked === 0) return rankSummarySlot;
        const { unranked, indicative: rankedIndicative } = rankSummary;
        const summaryParams = { ...rankSummary, total: watchlistItems.length };
        return (
            <p className={`${rankSummarySlotClass} font-medium text-gray-400`}>
                {t('watchlist.page.fairValue.rankScope', { ranked: rankSummary.ranked, total: watchlistItems.length })}{' '}
                {rankedIndicative > 0 ? <>{t(rankedIndicative === 1 ? 'watchlist.page.fairValue.rankIndicativeOne' : 'watchlist.page.fairValue.rankIndicativeMany', { count: rankedIndicative })}{' '}</> : null}
                {unranked > 0 ? t('watchlist.page.fairValue.summaryUnranked', summaryParams) : t('watchlist.page.fairValue.summary', summaryParams)}
            </p>
        );
    };
    const monitorEl = (render: (data: MonitorData) => ReactNode, fallback: ReactNode = null) => monitorSort ? render(monitorData) : <Suspense fallback={fallback}><MonitorStockStream promise={monitorPromise} symbolCount={watchlistItems.length} render={render} /></Suspense>;

    // Barra sobre/infravalorados de la lista (patrón de la captura de Nicolás,
    // identidad propia): conteos solo con valor justo PUBLICABLE y su
    // procedencia (tesis/motor + etiqueta OFICIAL/INFERIDO); el resto se
    // declara «sin valoración» y no se reparte. Convive con el puesto
    // relativo medido de arriba, que es la cifra con evidencia a 24 meses.
    const overviewEl = (data: MonitorData) => {
        const missing = new Set(data.missing);
        const observed = watchlistItems.filter((item) => !missing.has(item.symbol.trim().toUpperCase()));
        const breakdown = valuationBreakdown(observed.map((item) => (data.items[item.symbol.trim().toUpperCase()] ?? null) as ValuationMonitorLike), locale);
        const total = watchlistItems.length;
        const noResponse = total - breakdown.total;
        const current = breakdown.overvalued + breakdown.undervalued + breakdown.valuedNoSide;
        if (total === 0) return null;
        // Monitor caído sin último bueno: declarar no disponible, nunca
        // publicar «0 de 55» como si la lista hubiera perdido su valoración.
        if (data.unavailable && breakdown.covered === 0) {
            return (
                <section aria-label={t('watchlist.page.overview.riskTitle')} data-testid="watchlist-valuation-overview" className="min-h-42 sm:min-h-34 rounded-xl border border-gray-700/60 bg-surface-1 p-3 sm:p-5">
                    <h2 className="text-base font-semibold text-gray-100">{t('watchlist.page.overview.riskTitle')}</h2>
                    <p className="mt-2 text-base text-gray-300" role="alert">
                        {t('watchlist.page.overview.unavailable')}{' '}
                        {/* La lectura abortada calienta la caché del backend:
                            reintentar en la misma vista suele rescatarla sin
                            recargar la página entera. */}
                        <ResearchRetryButton
                            label={t('watchlist.page.slotRetry')}
                            className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200"
                        />
                    </p>
                </section>
            );
        }
        const sourceNote = [
            breakdown.byThesis > 0 ? t('watchlist.page.fairValue.byThesis', { count: breakdown.byThesis }) : null,
            breakdown.byEngine > 0 ? t('watchlist.page.fairValue.byEngine', { count: breakdown.byEngine }) : null,
        ].filter(Boolean).join(', ');
        const segment = (count: number, className: string) => count > 0 ? (
            <span aria-hidden="true" className={`block h-full ${className}`} style={{ width: `${(count / total) * 100}%` }} />
        ) : null;
        return (
            <section aria-label={t('watchlist.page.overview.riskTitle')} data-testid="watchlist-valuation-overview" className="min-h-42 sm:min-h-34 rounded-xl border border-gray-700/60 bg-surface-1 p-3 sm:p-5">
                <h2 className="flex items-center gap-1 text-base font-semibold text-gray-100">{t('watchlist.page.overview.riskTitle')}{breakdown.covered > 0 ? <InfoTip label={t('watchlist.page.overview.riskTitle')}><p>{t('watchlist.page.overview.sourceNote', { labels: breakdown.labels.join(' / '), source: sourceNote, covered: breakdown.covered })}</p></InfoTip> : null}</h2>
                {/* Cobertura del valor justo, declarada una sola vez y con
                    denominador: cuántas filas tienen cifra y cuántas no.
                    En el orden por defecto las sin valoración van al final. */}
                <p className="mt-2 text-base font-medium text-gray-200">
                    {t(data.stale ? 'watchlist.page.overview.coverageCached' : 'watchlist.page.overview.coverage', { covered: current, total, pct: formatPercent(current / total, { digits: 0 }) })}
                    {sort === 'added' && breakdown.unrated > 0 ? <span className="font-normal text-gray-400"> · {t('watchlist.page.overview.unratedLast')}</span> : null}
                </p>
                {/* El nivel manda en esta tarjeta, mismas cifras en los
                    tres: Simple ve el resumen llano y el siguiente paso;
                    Intermedio, el resumen sin el siguiente paso; Experto
                    no ve la explicacion basica y el detalle tecnico
                    (banda, procedencia y por que falta el valor justo)
                    le viene abierto. En Simple/Intermedio ese detalle
                    sigue a un toque, en la misma pantalla. */}
                <PlainSummary className="mt-2 max-w-prose text-base leading-6 text-gray-300">{t('watchlist.page.overview.plainSummary')}</PlainSummary>
                <BeginnerNote className="mt-1 max-w-prose text-base leading-6 text-gray-300">{t('watchlist.page.overview.plainNextStep')}</BeginnerNote>
                <AdvancedDetail title={t('watchlist.page.overview.expertDetail')} className="mt-1 max-w-prose">
                    <p className="pb-1 text-sm leading-6 text-gray-400">{t('watchlist.page.overview.expertText')}</p>
                    {/* Por que falta el valor justo, con el motivo exacto
                        del backend agrupado (top 3 + resto): la cobertura
                        no es solo un conteo. Es detalle tecnico, asi que
                        vive con el resto del detalle: plegado en
                        Simple/Intermedio, abierto en Experto. */}
                    {breakdown.unrated > 0 ? (
                        <p className="pb-1 text-sm leading-6 text-gray-400" data-testid="watchlist-unrated-reasons">
                            {t('watchlist.page.overview.unratedWhy', {
                                reasons: [
                                    ...breakdown.unratedReasons.slice(0, 3).map((entry) => `${entry.count}× ${entry.reason ?? t('watchlist.page.overview.unratedNoReason')}`),
                                    ...(breakdown.unratedReasons.length > 3
                                        ? [t('watchlist.page.overview.unratedMore', { count: breakdown.unratedReasons.slice(3).reduce((sum, entry) => sum + entry.count, 0) })]
                                        : []),
                                ].join(' · '),
                            })}
                        </p>
                    ) : null}
                </AdvancedDetail>
                <div className="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-base">
                    <span className="font-semibold text-red-300">{t('watchlist.page.overview.overvalued', { count: breakdown.overvalued })}</span>
                    <span className="font-semibold text-emerald-300">{t('watchlist.page.overview.undervalued', { count: breakdown.undervalued })}</span>
                    {breakdown.indicative > 0 ? <span className="font-semibold text-sky-200">{t('watchlist.page.overview.indicative', { count: breakdown.indicative })}</span> : null}
                    {breakdown.valuedNoSide > 0 ? <span className="font-medium text-sky-200">{t('watchlist.page.overview.valuedNoSide', { count: breakdown.valuedNoSide })}</span> : null}
                    {breakdown.stale > 0 ? <span className="font-medium text-slate-300">{t('watchlist.page.overview.expired', { count: breakdown.stale })}</span> : null}
                    {noResponse > 0 ? <span className="font-medium text-gray-300">{t('watchlist.page.overview.noResponse', { count: noResponse })}</span> : null}
                    {breakdown.unrated > 0 ? <span className="font-medium text-gray-300">{t('watchlist.page.overview.unrated', { count: breakdown.unrated })}</span> : null}
                </div>
                <div
                    role="img"
                    aria-label={t('watchlist.page.overview.barLabel', { over: breakdown.overvalued, under: breakdown.undervalued, indicative: breakdown.indicative, valuedNoSide: breakdown.valuedNoSide, expired: breakdown.stale, noResponse, unrated: breakdown.unrated })}
                    className="mt-3 flex h-3.5 w-full overflow-hidden rounded-full bg-gray-700/70"
                >
                    {segment(breakdown.overvalued, 'bg-red-400')}
                    {segment(breakdown.undervalued, 'bg-emerald-400')}
                    {segment(breakdown.indicative, 'bg-sky-400')}
                    {segment(breakdown.valuedNoSide, 'bg-sky-400')}
                    {segment(breakdown.stale, 'bg-slate-400')}
                    {segment(breakdown.unrated, 'bg-gray-500')}
                    {segment(noResponse, 'bg-gray-700')}
                </div>
                {/* Por qué falta el valor justo, con el motivo exacto del
                    backend agrupado (top 3 + resto): la cobertura no es solo
                    un conteo. Sin motivo del servidor se dice así. */}
                {data.stale || data.unavailable || (data.missing?.length ?? 0) > 0 ? (
                    <p className="mt-2 text-sm text-gray-400" role="status">
                        {data.stale ? (data.staleAsOf ? t('watchlist.page.overview.staleDated', { datetime: formatUserDateTime(data.staleAsOf, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) }) : t('watchlist.page.overview.stale')) : t('watchlist.page.overview.partial', { count: data.missing?.length ?? 0 })}
                    </p>
                ) : null}
            </section>
        );
    };
    const overviewSlot = (
        <section aria-busy="true" aria-label={t('watchlist.page.overview.riskTitle')} className="min-h-42 sm:min-h-34 rounded-xl border border-gray-700/60 bg-surface-1 p-3 sm:p-5" role="status">
            <h2 className="text-base font-semibold text-gray-100">{t('watchlist.page.overview.riskTitle')}</h2>
            <p className="mt-2 text-sm text-gray-400">{t('common.states.loading')}</p>
            <div aria-hidden="true" className="mt-3 h-3.5 w-full animate-pulse rounded-full bg-gray-700/70" />
        </section>
    );
    const overviewStreamEl = monitorSort
        ? overviewEl(monitorData)
        : <Suspense fallback={overviewSlot}><MonitorStockStream promise={overviewMonitorPromise} symbolCount={watchlistItems.length} render={overviewEl} /></Suspense>;

    // Accesos de la lista: Noticias de tus valores (carril «para ti», que ya
    // filtra por cartera + seguimiento), Detalles (la tabla) y Análisis (el
    // grid de valoraciones). Anclas a superficies existentes, sin duplicarlas.
    const chipClass = 'inline-flex min-h-11 items-center gap-2 rounded-full border border-gray-700/70 bg-surface-1 px-3 text-sm sm:px-4 sm:text-base text-gray-200 transition-colors hover:border-teal-400/40 hover:text-teal-200 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300';
    const sectionsNavEl = (
        <nav aria-label={t('watchlist.page.overview.sectionsNav')} className="flex flex-wrap gap-2 print:hidden">
            <Link prefetch={false} href="/research/news?lane=para-ti" className={chipClass}>
                <Newspaper className="h-4 w-4" aria-hidden="true" />{t('watchlist.page.overview.news')}
            </Link>
            <a href="#watchlist-detalles" className={chipClass}>
                <LayoutList className="h-4 w-4" aria-hidden="true" />{t('watchlist.page.overview.details')}
            </a>
            <a href="#watchlist-analisis" className={chipClass}>
                <BarChart3 className="h-4 w-4" aria-hidden="true" />{t('watchlist.page.overview.analysis')}
            </a>
        </nav>
    );

    // Un único formateador para móvil y desktop: sin dato -> NA ('N/D'),
    // nunca un número interpolado sin guarda.
    const formatPeRatio = (peRatio: number | null) => {
        if (peRatio === null || peRatio === undefined || !Number.isFinite(peRatio)) return NA;
        return `${formatNumber(peRatio, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}x`;
    };

    const formatChangePercent = (changePercent: number | null) => {
        // Caída < -100 % imposible (unidad/escala): N/D, no la mayor caída.
        if (changePercent === null || changePercent === undefined || !Number.isFinite(changePercent) || changePercent < -100) return NA;
        // Finnhub ya manda puntos porcentuales (dp), no ratio.
        return formatPercent(changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' });
    };

    // La divisa la fija el listado real; sin divisa verificada se muestra el
    // número pelado, nunca un «US$» asumido (F253).
    // Detalle de «Próx. resultados» para el title: la celda solo pinta la
    // fecha o «Sin fecha»/N/D. Cuando el calendario (NASDAQ) cae o llega
    // incompleto, el motivo se explica en el title, no como frase en la fila.
    const earningsDetailFor = (data: MonitorData) => data.earningsStatus === 'unavailable'
        ? t('watchlist.page.earningsUnavailable')
        : data.earningsStatus === 'partial'
          ? t('watchlist.page.earningsPartial')
          : data.earningsStatus === 'stored' || data.earningsStatus === 'ok'
            ? t('watchlist.page.earningsNoDateTitle')
            : null;
    // Calendario leído bien y sin fecha para esta empresa: «Sin fecha». Si la
    // lectura falló, N/D: un «sin fecha» afirmaría que se consultó el calendario.
    const earningsReadOk = (data: MonitorData) => data.earningsStatus === 'stored' || data.earningsStatus === 'ok';
    // Cotización/valor no positivo o no finito = N/D, como la tarjeta DCA
    // (dcaQuote): la tabla pintaba «0,00 US$» donde la tarjeta ponía «—».
    const formatPriceCell = (price: number | null, currency: string | null) =>
        price === null || !Number.isFinite(price) || price <= 0 ? NA : currency ? formatPrice(price, currency) : formatNumber(price);
    // Variación absoluta con signo (patrón Investing: precio, variación
    // absoluta y %, cierre anterior). Sin divisa verificada, número pelado
    // con signo: nunca un «US$» asumido (F253).
    // Cordura compartida (formatPriceChange): bajo medio céntimo es 0,00 sin
    // signo; nunca la resta cruda de premercado con 10 decimales.
    const formatChangeCell = (change: number | null, currency: string | null) =>
        formatPriceChange(change, currency, locale);

    // Cifras del backtest: del artefacto medido que manda el backend, nunca fijas en el texto.
    const listJoin = new Intl.ListFormat(locale, { style: 'long', type: 'conjunction' });
    const rankTitle = (rank: ValueRank) => {
        const evidence = valueRankEvidenceParams(
            rank.evidence,
            (value) => formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: 'exceptZero' }),
            (parts) => listJoin.format(parts),
        );
        const base = t('watchlist.page.fairValue.rankTitle', { peers: rank.peers, pct: rank.cheaper_than_pct });
        return evidence ? `${base} ${t('watchlist.page.fairValue.rankEvidence', evidence)}` : base;
    };
    const valueRankNote = (stock: WatchlistStock) => {
        // El mismo puesto canónico que cuenta la cabecera: sin cifra visible
        // vigente y en banda no hay nota de puesto en la fila.
        const rank = canonicalValueRank(stock.monitor, locale);
        const key = valueRankKey(rank);
        if (!rank || !key) return null;
        return (
            <Explained className="mt-0.5 block text-sm font-medium text-gray-300" explanation={rankTitle(rank)}>
                {t(key)}
            </Explained>
        );
    };

    // Motivo del PER «N/D» (lib/watchlist/pe-nd-reason): lectura cortada,
    // motivo del backend («en pérdidas», divisas mezcladas…) o mercado sin
    // cobertura. La celda queda en N/D limpio; el motivo va en title y
    // aria-label, que sí llegan al lector de pantalla sin llenar la fila.
    const peNdDetail = (stock: WatchlistStock): string | null => {
        const note = peNdNote(stock);
        return note ? t(note.key, note.params) : null;
    };

    // Celda sin dato: «N/D» corto y el motivo tras la viñeta (i) a un toque
    // (el title era invisible en móvil); sin frases en la fila. Nunca se
    // rellena con una cifra inferida sin etiquetar (la cap derivada sí).
    const emptyCell = (reason?: string | null): ReactNode => (
        <span className="inline-flex items-center justify-end gap-0.5 text-gray-500">
            <span aria-hidden="true">{NA}</span>
            <span className="sr-only">{reason ? `${spokenNA}: ${reason}` : spokenNA}</span>
            {reason ? <InfoTip label={spokenNA} align="end" className="-my-2"><p>{reason}</p></InfoTip> : null}
        </span>
    );
    // En móvil estrecho (<sm) el motivo del N/D esencial va en llano y
    // visible, sin depender del toque en la (i): es la respuesta a «¿por
    // qué no hay precio/valor justo?» y la tarjeta compacta tiene sitio
    // para esa frase. Desde sm, N/D corto + (i) como siempre.
    const emptyCellPlainOnMobile = (reason?: string | null): ReactNode => (
        <>
            <span className="hidden sm:inline">{emptyCell(reason)}</span>
            <span className="block font-sans text-sm font-normal leading-snug text-gray-400 sm:hidden">{reason ?? NA}</span>
        </>
    );
    const noQuoteReason = (stock: WatchlistStock): string =>
        stock.timedOut ? t('watchlist.page.noDataTimedOut') : stock.quoteTimedOut ? t('watchlist.page.noDataQuoteTimedOut') : t('watchlist.page.noData');

    // Sin orden por métrica el cierre llega después: cada fila va en su propio
    // <Suspense> (fallback = fila sin cierre datado).
    const dated = (stock: WatchlistStock, render: (stock: WatchlistStock) => ReactNode): ReactNode =>
        metricSort ? render(stock) : (
            <Suspense key={stock.symbol} fallback={render(stock)}>
                <DatedRow stock={stock} promise={datedChangesPromise} render={render} />
            </Suspense>
        );

    // La fila mantiene el enlace y la reserva para las nueve métricas.
    // WatchlistEntry conserva el foco del enlace al sustituirla.
    const pendingRow = (symbol: string) => (
        <WatchlistEntry as="tr" symbol={symbol} className="grid grid-cols-2 gap-x-3 gap-y-3 max-xl:[&>td]:p-0 rounded-xl border border-gray-700/60 bg-gray-900/60 p-3 sm:p-4 xl:table-row xl:h-30 xl:rounded-none xl:border-0 xl:border-b xl:bg-transparent xl:p-0">
            <TableCell className="col-span-2 block min-w-0 max-xl:min-h-28 xl:col-span-1 xl:table-cell">
                <div className="flex min-w-0 items-center gap-3">
                    <span aria-hidden="true" className="size-11 shrink-0 rounded-lg bg-gray-800 xl:size-10" />
                    <div className="min-w-0">
                        <Link prefetch={false} href={`/research/${symbol}`} className="flex min-h-11 min-w-0 items-center wrap-anywhere text-lg font-bold text-gray-100 hover:text-blue-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300 xl:text-base">{symbol}</Link>
                        <span className="text-sm text-gray-400" aria-busy="true">{t('common.states.loading')}</span>
                    </div>
                </div>
            </TableCell>
            {Array.from({ length: 10 }, (_, i) => (
                <TableCell key={i} aria-busy="true" className={i < 3 ? `block min-w-0 max-xl:wrap-anywhere h-14 xl:table-cell${i === 1 ? ' max-sm:order-3 max-sm:col-span-2' : i === 2 ? ' max-sm:order-2' : ''}` : 'hidden min-w-0 max-xl:wrap-anywhere h-14 sm:block xl:table-cell'}>
                    <span aria-hidden="true" className="block h-4 w-2/3 rounded bg-gray-800 xl:ml-auto" />
                </TableCell>
            ))}
        </WatchlistEntry>
    );

    const streamEntry = (baseStock: WatchlistStock, index: number, render: (stock: WatchlistStock) => ReactNode): ReactNode => {
        if (metricSort) return dated(baseStock, render);
        const row = (basics: ResearchCompanyBasics | null) => (
            <Suspense key={baseStock.symbol} fallback={dated(initialStock(pageItems[index], basics), render)}>
                <EntryRowStream
                    promise={entryPromises[index]}
                    render={(settled) => dated(buildStock(pageItems[index], basics, settled, {}), render)}
                />
            </Suspense>
        );
        if (initialBasics) return row(initialBasics[index]);
        return (
            <Suspense key={baseStock.symbol} fallback={pendingRow(baseStock.symbol)}>
                <BasicsRowStream promise={basicsPromises[index]} render={row} />
            </Suspense>
        );
    };

    // Badge «No encontrado» por streaming: el documento no espera al perfil
    // del proveedor (cadena de 3 s en frío tras los basics).
    const notFoundBadge = (stock: WatchlistStock): ReactNode => {
        // Solo «No encontrado» (accionable: el símbolo puede estar mal) y en
        // neutro. Sin cotización ya no hay badge «N/D» + frase por fila: la
        // celda de precio lleva el guion discreto con el motivo en title.
        const cluster = (notFound: boolean): ReactNode =>
            notFound && stock.price === null ? (
                <Badge variant="outline" className="mt-1 border-gray-700 px-2.5 py-1 text-sm text-gray-300" title={t('watchlist.page.notFound.title')}>
                    {t('watchlist.page.notFound.label')}
                </Badge>
            ) : null;
        return (
            <Suspense fallback={null}>
                <NotFoundBadgeStream promise={notFoundBySymbol.get(stock.symbol.trim().toUpperCase()) ?? Promise.resolve(false)} render={cluster} />
            </Suspense>
        );
    };

    // Tarjetas de análisis con el MISMO valor justo del monitor que la
    // fila y la cabecera (override siempre, también en N/D: sin él la
    // tarjeta caía a otra lectura y contradecía la tabla). Lógica pura en
    // lib/watchlist/summary-quotes.
    const summaryQuotes = (stocks: WatchlistStock[], data: MonitorData) =>
        watchlistSummaryQuotes(stocks, { items: data.items as Record<string, ValuationMonitorLike>, unavailable: data.unavailable }, t('watchlist.page.overview.unavailable'), locale);

    // Los Suspense de abajo hacen streaming despues: esto cubre solo lo que bloquea el primer byte.
    const ssrLine = ssr.line('/watchlist', null);
    if (ssrLine) console.info(ssrLine);

    // Fallo con última lista buena: la lista se queda y se declara
    // anterior; solo sin ninguna lista se pinta la tarjeta de no disponible.
    const listUnavailable = unavailable && watchlistItems.length === 0;
    return (
        <WatchlistMembership key={watchlistItems.map((item) => item.symbol).sort().join('|')}>
        <main id="content" tabIndex={-1} className="watchlist-print mx-auto flex w-full max-w-[1600px] min-w-0 flex-col space-y-6 overflow-x-clip">
            {!listUnavailable && watchlistStocks.length > 0 ? (
                <a className="skip-link" href="#watchlist-fichas">{t('watchlist.page.overview.skipToCompanies')}</a>
            ) : null}
            {/* @container: la altura de la reserva se decide por ancho
                disponible (el sidebar resta 240/64px desde md), no por ventana. */}
            <div className="@container flex min-w-0 flex-wrap items-center justify-between gap-3">
                {/* w-full siempre: el boton de alta vive en su propia fila a
                    cualquier ancho; en linea con la franja, su wrap variaba con
                    el largo del texto (+56px medidos en replica a 1440 con la
                    franja larga, 17-nov-2026). */}
                <div className="min-w-0 w-full">
                    <h1 className="flex items-center gap-2.5 text-2xl font-bold tracking-tight break-words text-gray-100 sm:text-3xl">
                        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-purple-500/20 bg-purple-500/10">
                            <Eye className="h-5 w-5 text-purple-300" aria-hidden="true" />
                        </span>
                        {t('watchlist.page.overview.listTitle')}
                    </h1>
                    {!listUnavailable ? (
                        <p className="mt-1 text-base text-gray-400">
                            {watchlistItems.length === 1
                                ? t('watchlist.page.overview.instrumentsOne')
                                : t('watchlist.page.overview.instrumentsMany', { count: watchlistItems.length })}
                        </p>
                    ) : null}
                    {!listUnavailable && displayStocks.length > 0 ? (
                        metricSort ? (
                            <CanonicalCutoffLine locale={locale} className="mt-1" values={displayStocks.map((stock) => priceSessionDate(stock))} />
                        ) : (
                            <Suspense fallback={<CanonicalCutoffLine locale={locale} className="mt-1" />}>
                                <CutoffStream stocksPromise={entriesStocksPromise} datedPromise={datedChangesPromise} locale={locale} />
                            </Suspense>
                        )
                    ) : null}
                    {/* Con watchlist vacia no hay franja posible (se sabe sin el
                        stream): no se reserva nada. */}
                    {/* Efecto visible del nivel: en Simple e Intermedio, qué
                        es esta pantalla en lenguaje llano; en Experto no
                        ocupa sitio. Misma cifra y mismas filas. */}
                    <div className="mt-3 max-w-3xl">
                        <PlainSummary>{t('nav.descriptionsPlain.watchlist')}</PlainSummary>
                    </div>
                    {watchlistStocks.length > 0 && monitorEl(rankSummaryEl, rankSummarySlot)}
                </div>
                {/* Alta directa desde la página (QA 2026-10-19: antes solo se
                    podía añadir desde la ficha research o el screener). */}
                <div className="flex flex-wrap items-center gap-2 print:hidden">
                    <WatchlistRefreshButton />
                    {!listUnavailable ? <WatchlistAddButton followedSymbols={watchlistItems.map((item) => item.symbol)} /> : null}
                    {!unavailable && !stateStale && watchlistItems.length > 0 ? (
                        // Solo con lectura fresca y vigente: si la lista se
                        // sirve desde copia guardada (unavailable/stale +
                        // aviso), no se ofrece exportar — el CSV no podría
                        // declarar su vejez y parecería el estado completo
                        // actual. La etiqueta declara el alcance con claves
                        // existentes: «Exportar CSV · 12 instrumentos» (el
                        // total seguido, no la página visible).
                        <ExportCsvButton
                            csv={watchlistCsv}
                            filename="seguimiento.csv"
                            label={`${t('screener.screens.exportCsv')} · ${watchlistItems.length === 1
                                ? t('watchlist.page.overview.instrumentsOne')
                                : t('watchlist.page.overview.instrumentsMany', { count: watchlistItems.length })}`}
                        />
                    ) : null}
                </div>
            </div>

            {/* Vista compartible/guardable: el orden ya vive en la URL
                (?sort=&dir=&page=); la barra copia ese enlace y guarda
                vistas con nombre en este navegador. */}
            <SavedViewsBar scope="watchlist" />
            {!listUnavailable && watchlistItems.length > 0 ? sectionsNavEl : null}

            {unavailable && watchlistItems.length > 0 ? (
                <p className="rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-3 text-sm text-gray-400" role="alert" data-testid="watchlist-stale">
                    {t(stateStale ? 'watchlist.page.staleList' : 'watchlist.page.unavailable')}
                </p>
            ) : null}
            {listUnavailable ? (
                <Card className="border-gray-700/60 bg-surface-1" role="alert" data-testid="watchlist-unavailable">
                    <CardContent className="px-4 py-8 text-center text-sm text-gray-200">
                        {t('watchlist.page.unavailable')}
                    </CardContent>
                </Card>
            ) : watchlistStocks.length === 0 ? (
                <Card>
                    <CardContent className="flex flex-col items-center justify-center px-4 py-12 text-center sm:py-16">
                        <Eye className="mb-4 h-12 w-12 text-gray-500 sm:h-16 sm:w-16" aria-hidden="true" />
                        <h2 className="mb-2 text-lg font-semibold text-gray-300 sm:text-xl">{t('watchlist.page.empty.title')}</h2>
                        <p className="mb-6 max-w-md text-sm text-gray-500 sm:text-base">
                            {t('watchlist.page.empty.body')}
                            {/* El atajo de teclado solo tiene sentido con teclado físico: en móvil se oculta. */}
                            <span className="hidden md:inline"> {t('watchlist.page.empty.shortcut')}</span>
                        </p>
                        <div className="flex flex-wrap items-center justify-center gap-3">
                            <WatchlistAddButton followedSymbols={[]} />
                            <Link prefetch={false}
                                href="/search"
                                className="inline-flex min-h-11 items-center justify-center rounded-lg border border-teal-400/20 px-5 text-sm text-teal-400 transition-colors hover:text-teal-300"
                            >
                                {t('watchlist.page.empty.searchCta')}
                            </Link>
                        </div>
                    </CardContent>
                </Card>
            ) : (
                <>
                    {/* La cobertura y su reserva comparten altura para no empujar la tabla al llegar. */}
                    <div className="@container mb-2">
                        <p className="min-h-[3lh] text-sm leading-relaxed text-gray-400 @min-[480px]:min-h-[2lh] @min-[920px]:min-h-[1lh]">
                            <Suspense fallback={<span aria-busy="true">{t('common.states.loading')}</span>}>
                                <ThesisCoverageStream promise={coveragePromise} formatNumber={formatNumber} t={t} />
                            </Suspense>
                        </p>
                    </div>
                    <nav aria-label={t('watchlist.page.pagesNav')} className="relative flex flex-wrap items-center justify-between gap-2 text-sm text-gray-400 print:hidden">
                        <WatchlistCount symbols={watchlistItems.map((item) => item.symbol)} page={page} totalPages={totalPages} />
                        {/* Ordenar también sin cabeceras de tabla (móvil/tablet con tarjetas): menú de enlaces, sin JS. */}
                        <WatchlistColumnsPicker />
                        {/* En móvil el desplegable se ancla a la fila entera (details
                            estático + nav relativo): anclado al resumen, con letra
                            grande su ancho en rem salía por el borde izquierdo. */}
                        <details className="relative max-sm:static xl:hidden">
                            <summary className="flex min-h-11 cursor-pointer list-none items-center rounded px-2 py-2 text-sm font-medium text-gray-200 hover:text-gray-100">
                                {t('watchlist.page.sortBy')}: {SORT_LABELS[sort]}{sort !== 'added' && !monitorSortUnavailable ? <span aria-hidden="true" className="text-teal-400"> {dir === 'asc' ? '▲' : '▼'}</span> : null}
                            </summary>
                            <div className="surface-elevated absolute right-0 z-10 mt-1 min-w-44 max-w-[calc(100vw-2rem)] rounded-xl border border-gray-700/70 bg-surface-1/95 p-1 shadow-xl backdrop-blur-xl max-sm:inset-x-0 max-sm:min-w-0 max-sm:max-w-none">
                                {SORT_KEYS.map((key) => (
                                    <Link prefetch={false}
                                        key={key}
                                        href={sortHref(key)}
                                        aria-current={sort === key ? 'true' : undefined}
                                        className={`flex min-h-11 items-center px-3 py-2 text-sm ${sort === key ? 'text-teal-300' : 'text-gray-300 hover:text-gray-100'}`}
                                    >
                                        {SORT_LABELS[key]}{sort === key && key !== 'added' ? <span aria-hidden="true"> {dir === 'asc' ? '▲' : '▼'}</span> : null}
                                    </Link>
                                ))}
                            </div>
                        </details>
                        <div className="flex gap-3">
                            {page > 1 ? <Link prefetch={false} className="inline-flex min-h-11 items-center text-teal-300" href={pageHref(page - 1)}>{t('watchlist.page.prev')}</Link> : null}
                            {page < totalPages ? <Link prefetch={false} className="inline-flex min-h-11 items-center text-teal-300" href={pageHref(page + 1)}>{t('watchlist.page.next')}</Link> : null}
                        </div>
                    </nav>
                    {/* Móvil y tablet (<xl): cards apiladas con acciones táctiles ≥44px.
                        A 820-1280px la tabla de 6 columnas (~805px de mínimo) no cabe
                        en el contenido con el menú lateral y salía cortada con un
                        scroll horizontal sin indicio (QA 2026-10-19, tablet 820px). */}
                    {/* En móvil estrecho (<sm, 360-390 px) la tarjeta se queda con
                        lo esencial: empresa + estado de la tesis, precio/fecha y
                        cambio en una fila, y valor justo (o su motivo en llano) a
                        ancho completo; 1M/1A/52s/cap/PER/analistas/resultados se
                        ocultan solo ahí (hidden sm:block) y viven en la ficha a
                        un toque. Antes las 10 métricas apiladas daban tarjetas de
                        media pantalla (Watchlist 4/10 en la pasada móvil).
                        Una sola tabla responsiva (mismo patrón que PositionsTable y
                        screener): debajo de xl cada fila es una tarjeta apilada con las
                        métricas etiquetadas (span xl:hidden); desde xl, tabla completa
                        con cabeceras ordenables. Antes se pintaban DOS árboles por fila
                        (tarjetas xl:hidden + tabla hidden xl:block) y cada empresa iba
                        dos veces en el payload RSC y en el HTML (661.831 B en 44 chunks
                        medido en prod, 2026-11-14). El contenido visible en cada
                        viewport es el de antes. */}
                    <div
                        id="watchlist-detalles"
                        role="group"
                        aria-label={t('watchlist.page.overview.details')}
                        tabIndex={-1}
                        className="surface-card mx-1 scroll-mt-24 overflow-hidden rounded-xl border-gray-700/60 bg-surface-1 max-xl:border-0 xl:border"
                    >
                        {monitorSortUnavailable ? (
                            // Sin lectura del monitor no hay métrica con la que
                            // ordenar: la lista va en su orden habitual y se
                            // declara; ninguna cabecera afirma un orden ficticio.
                            <p role="status" className="border-b border-gray-800 px-3 py-2 text-sm text-gray-400">
                                {t('watchlist.page.sortMonitorUnavailable', { metric: SORT_LABELS[sort] })}
                            </p>
                        ) : null}
                        {/* xl:table-fixed con anchos proporcionales: en layout
                            automático las 11 columnas pedían su min-content
                            (nombre + métricas nowrap + p-4 por celda) y la
                            tabla superaba el contenedor incluso a 1920 px,
                            cortando la última columna tras un scroll
                            horizontal sin indicio (re-test 20-dic-2026).
                            Fija, la tabla ocupa el 100 % disponible y cada
                            columna encoge a su proporción; el padding xl
                            baja a px-2 para que la cifra quepa en ella.
                            Bajo xl sigue siendo tarjeta apilada (block). Los
                            <col> llevan data-col para que el selector de
                            columnas los oculte con sus celdas, sin hueco. */}
                        <Table className="block xl:table xl:table-fixed xl:[&_th]:px-2 xl:[&_td]:px-2 xl:[&_th]:break-words xl:[&_td]:break-words" regionLabel={t('watchlist.page.tableRegion')} regionClassName="xl:max-h-[80vh] xl:overflow-y-auto">
                            <TableCaption className="sr-only">{t('watchlist.page.tableCaption')}</TableCaption>
                            <colgroup className="hidden xl:table-column-group">
                                <col style={{ width: '22%' }} />
                                <col data-col="price" style={{ width: '9%' }} />
                                <col data-col="fairValue" style={{ width: '10%' }} />
                                <col data-col="change" style={{ width: '9%' }} />
                                <col data-col="ret1m" style={{ width: '7%' }} />
                                <col data-col="ret1y" style={{ width: '7%' }} />
                                <col data-col="range52w" style={{ width: '9%' }} />
                                {hideMarketCap ? null : <col data-col="marketCap" style={{ width: '8%' }} />}
                                {hidePe ? null : <col data-col="pe" style={{ width: '6%' }} />}
                                <col data-col="analyst" style={{ width: '7%' }} />
                                <col data-col="earnings" style={{ width: '6%' }} />
                            </colgroup>
                            {/* Cabecera fija al hacer scroll dentro de la region en xl
                                (Modern Web Guidance, responsive-table): cada celda lleva
                                fondo opaco propio porque el sticky sale del flujo del thead. */}
                            <TableHeader className="hidden bg-gray-800/80 xl:table-header-group">
                                <TableRow className="border-gray-700 hover:bg-gray-800/80">
                                    <TableHead className="text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('symbol')}>
                                        <Link prefetch={false} href={sortHref('symbol')} className="inline-flex min-h-11 items-center gap-1 hover:text-gray-100">{t('watchlist.page.sort.symbol')}{sortIndicator('symbol')}</Link>
                                    </TableHead>
                                    <TableHead data-col="price" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('price')}>
                                        <Link prefetch={false} href={sortHref('price')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.price')}{sortIndicator('price')}</Link>
                                    </TableHead>
                                    <TableHead data-col="fairValue" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('fairValue')} title={t('watchlist.page.fairValue.columnTitle')}>
                                        <Link prefetch={false} href={sortHref('fairValue')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.fairValue')}{sortIndicator('fairValue')}</Link>
                                    </TableHead>
                                    <TableHead data-col="change" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('change')}>
                                        <Link prefetch={false} href={sortHref('change')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.change')}{sortIndicator('change')}</Link>
                                    </TableHead>
                                    <TableHead data-col="ret1m" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('ret1m')} title={t('watchlist.page.ret1mTitle')}>
                                        <Link prefetch={false} href={sortHref('ret1m')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.ret1m')}{sortIndicator('ret1m')}</Link>
                                    </TableHead>
                                    <TableHead data-col="ret1y" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('ret1y')} title={t('watchlist.page.ret1yTitle')}>
                                        <Link prefetch={false} href={sortHref('ret1y')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.ret1y')}{sortIndicator('ret1y')}</Link>
                                    </TableHead>
                                    <TableHead data-col="range52w" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('range52w')} title={t('watchlist.page.range52wTitle')}>
                                        <Link prefetch={false} href={sortHref('range52w')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.range52w')}{sortIndicator('range52w')}</Link>
                                    </TableHead>
                                    {hideMarketCap ? null : <>
                                    <TableHead data-col="marketCap" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('marketCap')}>
                                        <Link prefetch={false} href={sortHref('marketCap')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.marketCap')}{sortIndicator('marketCap')}</Link>
                                    </TableHead>
                                    </>}
                                    {hidePe ? null : <>
                                    <TableHead data-col="pe" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('pe')}>
                                        <Link prefetch={false} href={sortHref('pe')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.pe')}{sortIndicator('pe')}</Link>
                                    </TableHead>
                                    </>}
                                    <TableHead data-col="analyst" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" title={t('watchlist.page.analystTitle')}>
                                        {t('watchlist.page.analystTarget')}
                                    </TableHead>
                                    <TableHead data-col="earnings" className="text-right text-sm font-semibold text-gray-200 xl:sticky xl:top-0 xl:z-10 xl:bg-gray-800" aria-sort={ariaSortFor('earnings')}>
                                        <Link prefetch={false} href={sortHref('earnings')} className="inline-flex min-h-11 items-center justify-end gap-1 hover:text-gray-100">{t('watchlist.page.sort.earnings')}{sortIndicator('earnings')}</Link>
                                    </TableHead>

                                </TableRow>
                            </TableHeader>
                            {/* El cuerpo permanece montado al sustituir las filas por streaming. */}
                            <TableBody
                                id="watchlist-fichas"
                                tabIndex={-1}
                                aria-label={t('watchlist.page.overview.listTitle')}
                                className="block scroll-mt-24 space-y-3 rounded-xl focus-visible:-outline-offset-2 xl:table-row-group xl:space-y-0 xl:rounded-none"
                            >
                                {displayStocks.map((baseStock, index) => streamEntry(baseStock, index, (stock) => (
                                    <WatchlistEntry as="tr" symbol={stock.symbol} key={stock.symbol} className="grid grid-cols-2 gap-x-3 gap-y-3 max-xl:[&>td]:p-0 rounded-xl border border-gray-700/60 bg-gray-900/60 p-3 sm:p-4 xl:table-row xl:rounded-none xl:border-0 xl:border-b xl:bg-transparent xl:p-0 xl:transition-colors xl:hover:bg-gray-800/30">
                                        <TableCell className="col-span-2 block min-w-0 xl:col-span-1 xl:table-cell">
                                            <div className="flex min-w-0 items-center gap-3">
                                                <CompanyLogo ticker={stock.quoteSymbol ?? stock.symbol} loading="lazy" name={stock.name} className="size-11 shrink-0 rounded-lg xl:size-10" />
                                                <div className="min-w-0 flex-1">
                                                    <div className="flex min-w-0 items-center gap-1">
                                                        <Link prefetch={false}
                                                            href={`/research/${stock.symbol}`}
                                                            className="flex min-h-11 min-w-0 items-center max-xl:wrap-anywhere xl:truncate text-lg font-bold text-gray-100 xl:text-base transition-colors hover:text-blue-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300 xl:min-h-0 -mr-5 pr-5 xl:-mr-0 xl:pr-0"
                                                            title={stock.name}
                                                        >
                                                            {stock.name.trim() ? stock.name : stock.symbol}
                                                            <ChevronRight aria-hidden="true" className="size-5 shrink-0 text-gray-500 sm:hidden" />
                                                        </Link>
                                                    </div>
                                                    {/* La fecha del cierre va una vez, junto al
                                                        precio («Cierre <fecha> · fuente»); aquí
                                                        solo símbolo y bolsa. */}
                                                    {(stock.name.trim() && stock.name.trim() !== stock.symbol) || stock.exchange ? (
                                                    <p className="text-sm text-gray-400">
                                                        {stock.name.trim() && stock.name.trim() !== stock.symbol ? stock.symbol : null}{stock.exchange ? `${stock.name.trim() && stock.name.trim() !== stock.symbol ? ' · ' : ''}${stock.exchange}` : null}
                                                    </p>
                                                    ) : null}<TrackedAnalysisStatus analysis={stock.analysis} locale={locale} />{notFoundBadge(stock)}<span className="hidden sm:contents"><Suspense fallback={null}><DcaBadgeStream promise={dcaPromise} symbol={stock.symbol.trim().toUpperCase()} /></Suspense><Suspense fallback={null}><PortfolioWeightBadge userId={userId} symbol={stock.symbol} /></Suspense>
                                                    {monitorEl(data => {
                                                        const monitored = stock.monitorSkipped ? stock : {...stock, monitor: data.items[stock.symbol.trim().toUpperCase()] ?? null};
                                                        const { monitor } = monitored;
                                                        const range = rangeInPriceUnit(monitor?.low_52w, monitor?.high_52w, monitor?.currency, monitored.currency);
                                                        const tags = contextualTags({
                                                            price: monitored.price,
                                                            low52w: range.low,
                                                            high52w: range.high,
                                                            has52wHistory: has52WeekRangeHistory(monitor),
                                                            nextEarningsDate: monitor?.next_earnings_date,
                                                            // «Hoy» del usuario (Europe/Madrid), como /calendar/resultados y la
                                                            // tira de Inicio: con el día UTC la etiqueta iba un día por
                                                            // detrás entre las 00:00 y la 01:00 (CET).
                                                            todayIso: todayLocal(),
                                                        });
                                                        const rangePrice = (value: number) => monitored.currency ? formatPrice(value, monitored.currency) : formatNumber(value);
                                                        return <>{valueRankNote(monitored)}
                                                    {tags.map((tag) => tag.kind === 'near-low-52w' && monitor && range.low !== null ? (
                                                        <Badge key={tag.kind} variant="outline" className="ml-1 border-gray-700 px-2.5 py-1 text-sm font-normal text-gray-300" title={t('watchlist.page.low52Title', { price: rangePrice(range.low), sessions: monitor.low_52w_sessions })}>
                                                            {t('watchlist.page.low52')}
                                                        </Badge>
                                                    ) : tag.kind === 'near-high-52w' && monitor && range.high !== null ? (
                                                        <Badge key={tag.kind} variant="outline" className="ml-1 border-sky-800/60 px-2.5 py-1 text-sm font-normal text-sky-300/90" title={t('watchlist.page.overview.high52Title', { price: rangePrice(range.high), sessions: monitor.low_52w_sessions })}>
                                                            {t('watchlist.page.overview.high52')}
                                                        </Badge>
                                                    ) : tag.kind === 'earnings-soon' ? (
                                                        <Badge key={tag.kind} variant="outline" className="ml-1 border-purple-400/60 px-2.5 py-1 text-sm font-normal text-purple-200" title={monitor?.next_earnings_date ? formatMarketDate(monitor.next_earnings_date) : undefined}>
                                                            {tag.days === 0 ? t('watchlist.page.overview.earningsToday') : tag.days === 1 ? t('watchlist.page.overview.earningsTomorrow') : t('watchlist.page.overview.earningsInDays', { days: tag.days })}
                                                        </Badge>
                                                    ) : null)}</>;
                                                    })}</span>
                                                </div>
                                            </div>
                                            {/* Acciones: UN solo botón por fila (auditoría 5,
                                                11-dic-2026). Antes había cinco: icono de alerta,
                                                «Ver análisis» (móvil), «Registrar compra» y
                                                «Quitar» más el menú «Opciones». Ahora todo vive
                                                en «Opciones»: ver análisis, alerta rápida (el
                                                mismo popover de la ficha), registrar compra y
                                                quitar. */}
                                            <div className="mt-2 flex items-center gap-2 print:hidden xl:ml-2 xl:mt-0">
                                                <details className="relative inline-block align-middle">
                                                    <summary className="flex min-h-11 cursor-pointer items-center rounded px-2 py-2 text-sm font-medium text-gray-300 hover:text-gray-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300" aria-label={t('watchlist.page.optionsOf', { symbol: stock.symbol })}>{t('watchlist.page.options')}</summary>
                                                    <div className="mt-1 min-w-40 rounded-md border border-gray-700 bg-gray-900 p-1 shadow-xl">
                                                        <Link prefetch={false} href={`/research/${stock.symbol}`} className="flex min-h-11 items-center px-3 py-2 text-sm text-teal-300">{t('watchlist.page.viewAnalysis')}</Link>
                                                        <div className="flex min-h-11 items-center px-1 py-1">
                                                            <QuickAlertButton ticker={stock.symbol} currency={stock.currency ?? undefined} compact />
                                                        </div>
                                                        <WatchlistBuyAction userId={userId} symbol={stock.symbol} companyName={stock.name} currency={stock.currency} variant="menu-item" />
                                                        <WatchlistRemoveButton symbol={stock.symbol} variant="menu-item" />
                                                    </div>
                                                </details>
                                            </div>
                                        </TableCell>
                                        <TableCell data-col="price" className="block min-w-0 max-xl:wrap-anywhere font-mono text-lg font-semibold text-gray-100 xl:table-cell xl:text-right">
                                            <span className="block font-sans text-sm font-normal text-gray-400 xl:hidden">{t('watchlist.page.sort.price')}</span>
                                            {stock.price === null || !Number.isFinite(stock.price) || stock.price <= 0 ? emptyCellPlainOnMobile(noQuoteReason(stock)) : (
                                                <span title={[priceSourceLabel(stock.priceSource), stock.priceKind === 'close' && stock.priceAsOf ? formatMarketDate(stock.priceAsOf) : null, stock.previousClose !== null && stock.previousClose !== undefined && Number.isFinite(stock.previousClose) ? `${t('research.headerQuote.previousClose')}: ${formatPriceCell(stock.previousClose, stock.currency)}` : null].filter(Boolean).join(' · ') || undefined}>{formatPriceCell(stock.price, stock.currency)}</span>
                                            )}
                                            {(() => {
                                                // Sesión compacta por fila: «Cierre <fecha> · fuente»
                                                // (+ antigüedad si la sesión es vieja). La fuente
                                                // del cierre vivía solo en el title (invisible en
                                                // móvil) y en crudo; el precio en vivo ya declara
                                                // hora y fuente en su procedencia.
                                                const provenance = stock.price === null || stock.priceKind !== 'live' ? null
                                                    : formatPriceProvenance({ source: stock.priceSource, timestamp: stock.priceTimestamp }, locale === 'en' ? 'en' : 'es');
                                                const sessionDay = stock.priceAsOf?.match(/^(\d{4}-\d{2}-\d{2})/)?.[1] ?? null;
                                                const sessionAgeDays = sessionDay ? Math.round((Date.parse(`${todayLocal()}T00:00:00Z`) - Date.parse(`${sessionDay}T00:00:00Z`)) / 86_400_000) : null;
                                                const stale = stock.priceKind === 'close' && sessionAgeDays !== null && sessionAgeDays >= 4;
                                                const parts = [
                                                    stock.priceKind === 'close' && stock.price !== null ? (stock.priceAsOf ? t('watchlist.page.closeOn', { date: formatMarketDate(stock.priceAsOf) }) : t('watchlist.page.closeUndated')) : null,
                                                    stale ? t('watchlist.page.sessionAge', { days: sessionAgeDays ?? 0 }) : null,
                                                    stock.priceKind === 'close' ? priceSourceLabel(stock.priceSource) : null,
                                                    provenance,
                                                ].filter(Boolean);
                                                return parts.length ? <div className={`font-sans text-sm font-normal break-words text-gray-400`} title={stock.priceKind === 'live' && stock.priceTimestamp ? t('watchlist.page.priceTimeMadrid') : undefined}>{parts.join(' · ')}</div> : null;
                                            })()}
                                            <ExtendedHoursLine symbol={stock.symbol} currency={stock.currency} />
                                        </TableCell>
                                        {monitorEl(data => {
                                            const monitored = stock.monitorSkipped ? stock : {...stock, monitor: data.items[stock.symbol.trim().toUpperCase()] ?? null};
                                            const reading = fairValueReading(monitored.monitor as ValuationMonitorLike, monitored.price, monitored.currency, locale);
                                            const bounded = reading.margin === null ? null : boundedSafetyMargin(reading.margin);
                                            // Margen ≤-100 % no se pinta como %: el múltiplo
                                            // precio/valor de la banda de cordura dice lo mismo
                                            // sin un «≤ -100 %» que se lee como dato roto.
                                            const showMargin = bounded !== null && !bounded.capped;
                                            const ratioText = reading.ratio === null ? null : formatNumber(reading.ratio, { minimumFractionDigits: reading.ratio < 1 ? 2 : 1, maximumFractionDigits: reading.ratio < 1 ? 2 : 1 });
                                            // Extremo fuera de banda: titular capado (>5x / <0,2x),
                                            // nunca el valor ni el múltiplo precisos como si fueran
                                            // fiables, tampoco en title ni en sr-only: el re-test
                                            // los leía ahí (0,1x / 12,7x) pese a la cuarentena.
                                            const extremeSide = reading.sanity === 'extreme' ? extremeRatioSide(reading.ratio) : null;
                                            const sanityText = extremeSide ? t('watchlist.page.fairValue.extreme')
                                                : reading.sanity === 'review' && ratioText ? t('watchlist.page.fairValue.review', { ratio: ratioText }) : null;
                                            const sourceText = reading.stale
                                                ? t('watchlist.page.fairValue.stale')
                                                : reading.kind === 'indicative' || reading.sanity === 'extreme'
                                                ? t('watchlist.page.fairValue.indicative')
                                                : reading.source === 'tesis' ? t('watchlist.page.fairValue.fromThesis') : t('watchlist.page.fairValue.fromEngine');
                                            const detail = [reading.label, reading.asOf ? formatMarketDate(reading.asOf) : null, reading.reason].filter(Boolean).join(' · ') || undefined;
                                            return <TableCell data-col="fairValue" data-testid="watchlist-fair-value" className="block min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-100 max-sm:order-3 max-sm:col-span-2 xl:table-cell xl:text-right" title={detail}>
                                                <span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.sort.fairValue')}</span>
                                                {reading.value === null ? emptyCellPlainOnMobile(data.unavailable && !monitored.monitor ? t('watchlist.page.overview.unavailable') : reading.reason ?? t('watchlist.page.fairValue.none')) : <>
                                                    {extremeSide ? <span data-testid="watchlist-fair-value-capped" className="font-normal text-gray-400">{extremeSide === 'above' ? `>${formatNumber(5, { maximumFractionDigits: 0 })}×` : `<${formatNumber(0.2, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}×`}</span>
                                                        : <span className="font-semibold">{formatPriceCell(reading.value, reading.currency)}</span>}
                                                    {sanityText ? <span data-testid="watchlist-fair-value-sanity" className={`mt-0.5 block w-fit max-w-full wrap-anywhere rounded border px-1.5 py-0.5 font-sans text-sm font-medium xl:ml-auto ${reading.sanity === 'extreme' ? 'border-gray-600/60 text-gray-400' : 'border-gray-600/60 text-gray-400'}`}>{sanityText}</span> : null}
                                                    <span className="block font-sans text-sm text-gray-400">
                                                        {showMargin && bounded ? <span className={bounded.value > 0 ? 'text-good' : bounded.value < 0 ? 'text-bad' : undefined}>{formatPercent(bounded.value, { digits: 1, signDisplay: 'always' })}</span> : null}
                                                        {showMargin ? ' · ' : null}{sourceText}{reading.asOf ? ` · ${formatMarketDate(reading.asOf)}` : ''}
                                                    </span>
                                                    {reading.kind === 'indicative' && reading.reason ? <span data-testid="watchlist-fair-value-reason" className="block max-w-full wrap-anywhere font-sans text-sm text-gray-400">{reading.reason}</span> : null}
                                                </>}
                                            </TableCell>;
                                        }, <TableCell data-col="fairValue" className="block min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-300 max-sm:order-3 max-sm:col-span-2 xl:table-cell xl:text-right" aria-busy="true"><span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.sort.fairValue')}</span><span aria-hidden="true" className="text-gray-600">—</span></TableCell>)}
                                        <TableCell data-col="change" className="block min-w-0 max-xl:wrap-anywhere text-base max-sm:order-2 xl:table-cell xl:text-right">
                                            <span className="block text-sm text-gray-400 xl:hidden">{t('watchlist.page.sort.change')}</span>
                                            {stock.changePercent === null || !Number.isFinite(stock.changePercent) || stock.changePercent < -100 ? (
                                                <span className="font-mono text-base">{emptyCell(noQuoteReason(stock))}</span>
                                            ) : (
                                                <div className={`flex items-center gap-1 xl:justify-end ${changeToneClass(stock.changePercent)}`}>
                                                    {changeDirection(stock.changePercent) === 'neutral' ? null : stock.changePercent >= 0 ? <TrendingUp aria-hidden="true" className="h-3 w-3" /> : <TrendingDown aria-hidden="true" className="h-3 w-3" />}
                                                    <span className="font-mono">
                                                        {formatChangeCell(stock.change, stock.currency) ? <>{formatChangeCell(stock.change, stock.currency)}{' '}</> : null}{formatChangePercent(stock.changePercent)}
                                                    </span>
                                                </div>
                                            )}
                                        </TableCell>
                                        {/* 1M, 1A y distancia 52s: una sola promesa de
                                            monitor por fila; el fallback deja las tres
                                            celdas vacías mientras llega (aria-busy). */}
                                        {monitorEl(data => {
                                            const monitored = stock.monitorSkipped ? stock : {...stock, monitor: data.items[stock.symbol.trim().toUpperCase()] ?? null};
                                            // Monitor vencido o fallido y sin datos de esta fila: N/D
                                            // TEMPORAL declarado, nunca un «sin datos» de verdad (IAW-03).
                                            const monitorDown = data.unavailable && !monitored.monitor;
                                            const ret1m = periodReturnPct(monitored.monitor?.change_1m_pct);
                                            const ret1y = periodReturnPct(monitored.monitor?.change_1y_pct);
                                            // Extremos en la unidad del precio de la fila (GBX -> GBP): sin esto, CGEO.L -99,1 %.
                                            const range = rangeInPriceUnit(monitored.monitor?.low_52w, monitored.monitor?.high_52w, monitored.monitor?.currency, monitored.currency);
                                            const distance = rangeDistances(monitored.price, range.low, range.high);
                                            const rangeSessions = monitored.monitor?.low_52w_sessions ?? null;
                                            const rangeTooShort = !has52WeekRangeHistory(monitored.monitor);
                                            const monitorCurrency = monitored.currency;
                                            const rangePrice = (value: number) => monitorCurrency ? formatPrice(value, monitorCurrency) : formatNumber(value);
                                            const rangePart = (label: string, value: number | null, date: string | null) =>
                                                value === null ? null : `${label} ${rangePrice(value)}${date ? ` (${formatMarketDate(date)})` : ''}`;
                                            const rangeTitle = [
                                                rangePart(t('watchlist.page.range52wMax'), range.high, monitored.monitor?.high_52w_date ?? null),
                                                rangePart(t('watchlist.page.range52wMin'), range.low, monitored.monitor?.low_52w_date ?? null),
                                                distance.positionPct === null ? null : t('watchlist.page.range52wPosition', { pct: formatNumber(distance.positionPct, { maximumFractionDigits: 0 }) }),
                                            ].filter(Boolean).join(' · ') || t('watchlist.page.range52wNoData');
                                            const periodCell = (which: '1m' | '1y', label: string, metricTitle: string, value: number | null) => (
                                                <TableCell
                                                    data-col={which === '1m' ? 'ret1m' : 'ret1y'}
                                                    data-testid={`watchlist-ret-${which}`}
                                                    className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-200 sm:block xl:table-cell xl:text-right"
                                                    title={value === null ? (monitorDown ? t('watchlist.page.monitorCellUnavailable') : t('watchlist.page.retNoData')) : metricTitle}
                                                >
                                                    <span className="block font-sans text-sm text-gray-400 xl:hidden">{label}</span>
                                                    {value === null ? emptyCell(monitorDown ? t('watchlist.page.monitorCellUnavailable') : t('watchlist.page.retNoData')) : (
                                                        <span className={value >= 0 ? 'text-good' : 'text-bad'}>
                                                            {formatPercent(value, { fromRatio: false, digits: 1, signDisplay: 'always' })}
                                                        </span>
                                                    )}
                                                </TableCell>
                                            );
                                            return <>
                                                {periodCell('1m', t('watchlist.page.ret1mLabel'), t('watchlist.page.ret1mTitle'), ret1m)}
                                                {periodCell('1y', t('watchlist.page.ret1yLabel'), t('watchlist.page.ret1yTitle'), ret1y)}
                                                <TableCell data-col="range52w" data-testid="watchlist-range-52w" className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-200 sm:block xl:table-cell xl:text-right" title={rangeTooShort && rangeSessions !== null ? t('watchlist.page.range52wShortSessions', { sessions: rangeSessions }) : monitorDown ? t('watchlist.page.monitorCellUnavailable') : rangeTitle}>
                                                    <span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.range52wLabel')}</span>
                                                    {rangeTooShort || (distance.fromHighPct === null && distance.fromLowPct === null) ? emptyCell(rangeTooShort && rangeSessions !== null ? t('watchlist.page.range52wShortSessions', { sessions: rangeSessions }) : monitorDown ? t('watchlist.page.monitorCellUnavailable') : t('watchlist.page.range52wNoData')) : (
                                                        <span className="block space-y-0.5">
                                                            {distance.fromHighPct !== null ? <span className="block"><span className="font-sans text-sm text-gray-400">{t('watchlist.page.range52wMaxShort')} </span>{formatPercent(distance.fromHighPct, { fromRatio: false, digits: 1, signDisplay: 'always' })}</span> : null}
                                                            {distance.fromLowPct !== null ? <span className="block"><span className="font-sans text-sm text-gray-400">{t('watchlist.page.range52wMinShort')} </span>{formatPercent(distance.fromLowPct, { fromRatio: false, digits: 1, signDisplay: 'always' })}</span> : null}
                                                        </span>
                                                    )}
                                                </TableCell>
                                            </>;
                                        }, <>
                                            <TableCell data-col="ret1m" className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-300 sm:block xl:table-cell xl:text-right" aria-busy="true"><span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.ret1mLabel')}</span><span aria-hidden="true" className="text-gray-600">—</span></TableCell>
                                            <TableCell data-col="ret1y" className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-300 sm:block xl:table-cell xl:text-right" aria-busy="true"><span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.ret1yLabel')}</span><span aria-hidden="true" className="text-gray-600">—</span></TableCell>
                                            <TableCell data-col="range52w" className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-300 sm:block xl:table-cell xl:text-right" aria-busy="true"><span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.range52wLabel')}</span><span aria-hidden="true" className="text-gray-600">—</span></TableCell>
                                        </>)}
                                        {hideMarketCap ? null : <TableCell data-col="marketCap" className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-200 sm:block xl:table-cell xl:text-right" title={stock.marketCap === null && stock.metricsNotApplicable && !stock.metricsReadFailed ? t('watchlist.page.noMetricsTitle') : undefined}>
                                            <span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.sort.marketCap')}</span>
                                            {stock.marketCap !== null ? formatMarketCap(stock.marketCap, stock.marketCapCurrency ?? stock.currency) : emptyCell((() => { const r = marketCapGapReason(stock); return r ? MARKET_CAP_GAP_TEXT[r] : null; })())}{stock.marketCap !== null && stock.marketCapDerived ? <span className="ml-1 font-sans text-sm text-gray-400">· {t('watchlist.page.derived')}</span> : null}
                                            {stock.marketCap !== null && stock.marketCapAsOf ? <span className="font-sans text-sm text-gray-400"> · {t('watchlist.page.capAsOf', { date: formatMarketDate(stock.marketCapAsOf) })}</span> : null}
                                        </TableCell>}
                                        {hidePe ? null : <TableCell data-col="pe" className="hidden min-w-0 max-xl:wrap-anywhere text-base sm:block xl:table-cell xl:text-right">
                                            <span className="block text-sm text-gray-400 xl:hidden">{stock.peKind === 'fy' ? t('watchlist.page.peFy') : t('watchlist.page.peTtm')}</span>
                                            {stock.peRatio !== null && stock.peRatio !== undefined && Number.isFinite(stock.peRatio) && stock.peRatio > 0 ? (
                                                // F144: sin semáforo. Los umbrales <15/<25 eran
                                                // arbitrarios y ciegos al sector: pintaban de rojo
                                                // KO 26x o ASML 55x, una recomendación implícita en
                                                // una app de «datos, no recomendaciones». Color
                                                // neutro, como en la vista de tarjetas.
                                                <Badge variant="outline" className="max-w-full wrap-anywhere border-gray-700 px-2.5 py-1 font-mono text-base text-gray-200" title={[stock.peKind ? (stock.peKind === 'fy' ? t('watchlist.page.peFy') : t('watchlist.page.peTtm')) : null, stock.pePriceKind === 'live' ? t('watchlist.page.peLive') : stock.pePriceKind === 'close' && stock.pePriceDate ? t('watchlist.page.closeOn', { date: formatMarketDate(stock.pePriceDate) }) : null, stock.peSource].filter(Boolean).join(' · ') || undefined} aria-label={[formatPeRatio(stock.peRatio), stock.peKind ? (stock.peKind === 'fy' ? t('watchlist.page.peFy') : t('watchlist.page.peTtm')) : null].filter(Boolean).join(' ')}>
                                                    {formatPeRatio(stock.peRatio)}{stock.peKind === 'fy' ? <span className="ml-1 font-sans text-sm text-gray-400">· FY</span> : null}
                                                </Badge>
                                            ) : (
                                                // Celda limpia (P2-12): N/D y el motivo en title/aria-label,
                                                // con la cadena del backend para trazabilidad.
                                                <span
                                                    className="text-base text-gray-400"
                                                    data-testid="pe-nd-reason"
                                                    title={[peNdDetail(stock), stock.peSource].filter(Boolean).join(' · ') || undefined}
                                                    aria-label={peNdDetail(stock) ?? undefined}
                                                >
                                                    {emptyCell(peNdDetail(stock))}
                                                </span>
                                            )}
                                        </TableCell>}
                                        <TableCell data-col="analyst" className="hidden min-w-0 max-xl:wrap-anywhere text-base sm:block xl:table-cell xl:text-right">
                                            <span className="block text-sm text-gray-400 xl:hidden" title={t('watchlist.page.analystTitle')}>{t('watchlist.page.analystTarget')}</span>
                                            <Suspense fallback={<span className="inline-block min-h-5" role="status" aria-busy="true" aria-label={t('ui.analystTargets.loading', { symbol: stock.symbol })}><span aria-hidden="true" className="block h-4 w-16 animate-pulse rounded bg-gray-800 xl:ml-auto" /></span>}>
                                                <AnalystTargetStream promise={fxPromise} stock={stock} />
                                            </Suspense>
                                        </TableCell>
                                        {monitorEl(data => {
                                            const monitored = stock.monitorSkipped ? stock : {...stock, monitor: data.items[stock.symbol.trim().toUpperCase()] ?? null};
                                            // P2-12: la celda dice la fecha o «Sin fecha»/N/D; la
                                            // explicación larga vive en el title.
                                            const earningsDetail = monitored.monitor?.next_earnings_source ?? earningsDetailFor(data) ?? undefined;
                                            return <TableCell data-col="earnings" className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-200 sm:block xl:table-cell xl:text-right" title={earningsDetail}>
                                                <span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.sort.earnings')}</span>
                                                {monitored.monitor?.next_earnings_date ? formatMarketDate(monitored.monitor.next_earnings_date) : emptyCell(earningsReadOk(data) ? t('watchlist.page.earningsNoDate') : earningsDetail ?? null)}
                                            </TableCell>;
                                        }, <TableCell data-col="earnings" className="hidden min-w-0 max-xl:wrap-anywhere font-mono text-base text-gray-300 sm:block xl:table-cell xl:text-right" aria-busy="true"><span className="block font-sans text-sm text-gray-400 xl:hidden">{t('watchlist.page.sort.earnings')}</span><span aria-hidden="true" className="text-gray-600">—</span></TableCell>)}

                                    </WatchlistEntry>
                                )))}
                            </TableBody>
                        </Table>
                    </div>
                    {totalPages > 1 ? (
                        <nav aria-label={t('watchlist.page.pagesNav')} className="flex flex-wrap items-center justify-between gap-2 text-sm text-gray-400 print:hidden">
                            <WatchlistCount symbols={watchlistItems.map((item) => item.symbol)} page={page} totalPages={totalPages} />
                            <div className="flex gap-3">
                                {page > 1 ? <Link prefetch={false} className="inline-flex min-h-11 items-center text-teal-300" href={pageHref(page - 1)}>{t('watchlist.page.prev')}</Link> : null}
                                {page < totalPages ? <Link prefetch={false} className="inline-flex min-h-11 items-center text-teal-300" href={pageHref(page + 1)}>{t('watchlist.page.next')}</Link> : null}
                            </div>
                        </nav>
                    ) : null}
                </>
            )}

            {/* Resumen de valoración DESPUÉS de la tabla: antes la tarjeta
                (cobertura, explicación, barra y conteos) era un muro de
                texto entre la cabecera y la primera fila, y en escritorio
                la tabla nacía bajo el pliegue. La franja de puesto de la
                cabecera ya declara la cobertura en una línea; el detalle
                completo vive aquí, tras las filas que resume. */}
            {!listUnavailable && watchlistItems.length > 0 ? overviewStreamEl : null}

            {/* Panel DCA en su propio Suspense (autorizado por Nico): aparece
                cuando llega getDcaSignals, sin frenar el documento. */}
            <Suspense fallback={null}>
                <DcaPanelStream promise={dcaPromise} ti={t} locale={locale} />
            </Suspense>
            <Suspense fallback={null}><New13fSection promise={boundedSlot(new13fPromise).then((result) => result ?? { data: null, unavailable: true })} t={t} /></Suspense>
            {!listUnavailable && watchlistStocks.length > 0 ? (
                <div
                    id="watchlist-analisis"
                    role="group"
                    aria-label={t('watchlist.page.overview.analysis')}
                    tabIndex={-1}
                    className="mx-1 scroll-mt-24 rounded"
                >
                    {metricSort ? (
                        // Solo la página visible, como las filas: antes con
                        // orden por métrica salían tarjetas de toda la lista.
                        monitorEl(
                            (data) => <ValuationSummaryGrid quotes={summaryQuotes(displayStocks, data)} />,
                            <p role="status" aria-busy="true" className="p-2 text-sm text-gray-400">{t('common.states.loading')}</p>,
                        )
                    ) : (
                        <Suspense fallback={<p role="status" aria-busy="true" className="p-2 text-sm text-gray-400">{t('common.states.loading')}</p>}>
                            <StocksStream promise={entriesStocksPromise} fallback={watchlistStocks} render={(stocks) => monitorEl((data) => (
                                <Suspense fallback={<p role="status" aria-busy="true" className="p-2 text-sm text-gray-400">{t('common.states.loading')}</p>}>
                                    <DatedValuationGrid stocks={stocks} promise={datedChangesPromise} render={(datedStocks) => <ValuationSummaryGrid quotes={summaryQuotes(datedStocks, data)} />} />
                                </Suspense>
                            ))} />
                        </Suspense>
                    )}
                </div>
            ) : null}
        </main>
        </WatchlistMembership>
    );
}


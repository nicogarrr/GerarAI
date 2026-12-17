import { randomUUID } from 'node:crypto';
import { lastGoodRouteEvidence } from '@/lib/cache/last-good';
import ValuationSummaryGrid from '@/components/research/ValuationSummaryGrid';
import { quoteObserved } from '@/lib/market/quote-observed';
import PriceProvenanceLine from '@/components/common/PriceProvenanceLine';
import { priceSourceLabel } from '@/lib/market/price-provenance';
import { isLatestSessionClose, sessionDateEt } from '@/lib/market/quote-freshness';
import type { Metadata } from 'next';
import { Suspense } from 'react';
import { getMarketIndicesResult, getMarketMoversResult } from '@/lib/actions/market.actions';
import { marketIndexName } from '@/lib/market/index-name';
import { getTickerContext } from '@/lib/actions/ticker-context.actions';
import { MoversTable } from '@/components/market/MoversTable';
import BackendOffline from '@/components/system/BackendOffline';
import ResearchRateLimited from '@/components/research/ResearchRateLimited';
import { explicitResearchRateLimitWaitSeconds } from '@/lib/research/rate-limit';
import { getSavedScreenerEngines, getScreenerStocksRealWithStatus } from '@/lib/actions/screener.actions';
import { changeToneClass, formatMarketCap, formatMarketDate, formatNumber, formatPercent, formatPrice, formatUserDateTime, isValidCurrencyCode, naFor } from '@/lib/format';
import { etiquetaSector } from '@/lib/labels';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { indicesCardState } from '@/lib/market/indices-card-state';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import type { Locale } from '@/lib/i18n/locale';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { OverflowScrollRegion } from '@/components/ui/overflow-scroll-region';
import ColumnToggle from '@/components/tables/ColumnToggle';
import { DataState, ProvenanceLine } from '@/components/ui/data-state';
import { LinkPendingIndicator } from '@/components/layout/LinkPendingIndicator';
import Link from 'next/link';
import { RefreshCcw } from 'lucide-react';
import FollowButton from '@/components/screener/FollowButton';
import { getWatchlistState } from '@/lib/actions/watchlist.actions';
import SectorSelect from '@/components/screener/SectorSelect';
import { exploreSortHref, parseExploreSort, sortExploreRows, type ExploreSortKey } from '@/lib/screener-explore-sort';
import { filterCompanyRows } from '@/lib/screener-table-search';
import { summarizeScreenerFreshness } from '@/lib/screener-freshness';
import { companyDisplayName } from '@/lib/company-display';
import ScreenerTabs from '@/components/screener/ScreenerTabs';
import SavedViewsBar from '@/components/share/SavedViewsBar';
import { ScreenersWorkspace, type ScreenersQuery } from '@/components/screeners/ScreenersWorkspace';
import { MarketRegimeVista } from '@/components/market/MarketRegime';
import { PlainSummary } from '@/components/ui/experience-mode';
import { Skeleton } from '@/components/ui/skeleton';
import { InfoTip } from '@/components/ui/info-tip';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('screener.metaTitle'), description: t('screener.metaDescription') };
}

/** Sectores que el Screener ofrece: etiqueta ES de lib/labels.ts + valor EN
 *  que espera el backend. */
// Nombres GICS exactamente como los sirve el backend: filtrar por un nombre
// distinto (p.ej. 'Technology' en vez de 'Information Technology') devuelve
// 0 filas y el primer pintado salía siempre vacío (F223).
const SECTORES = [
  { en: 'Information Technology' },
  { en: 'Health Care' },
  { en: 'Financials' },
  { en: 'Consumer Discretionary' },
  { en: 'Consumer Staples' },
  { en: 'Energy' },
  { en: 'Communication Services' },
  { en: 'Industrials' },
  { en: 'Materials' },
  { en: 'Real Estate' },
  { en: 'Utilities' },
];

const sectorEn = (value: string) =>
  SECTORES.some((s) => s.en === value) ? value : 'Information Technology';

// En inglés el sector va con su nombre GICS original (el valor del backend).
const sectorEs = (value: string, locale: Locale = 'es') => (locale === 'en' ? value : etiquetaSector(value));

function screenerMarketCap(value: number, currency: string | null | undefined, locale: Locale = 'es'): string {
  // Divisa propia del hecho/perfil (A19): asumir USD rotulaba mal un
  // respaldo en otra divisa; sin divisa, número pelado (formatMarketCap).
  return value > 0 ? formatMarketCap(value, currency ?? null, undefined, locale) : naFor(locale);
}

// Solo el proveedor confirma la divisa, nunca se infiere del ticker.
function screenerPrice(price: number, currency: string | null | undefined, locale: Locale = 'es'): string {
  // Precio no positivo/no finito = N/D, nunca «0,00 US$» (misma regla que
  // la watchlist): un cero del proveedor no es una cotización.
  if (!Number.isFinite(price) || price <= 0) return naFor(locale);
  return isValidCurrencyCode(currency)
    ? formatPrice(price, currency, {}, undefined, locale)
    : formatNumber(price, { minimumFractionDigits: 2, maximumFractionDigits: 2 }, undefined, locale);
}

const VISTAS = [
  { id: 'empresas', href: '/screener' },
  { id: 'subidas', href: '/screener?vista=subidas' },
  { id: 'bajadas', href: '/screener?vista=bajadas' },
  { id: 'activas', href: '/screener?vista=activas' },
  { id: 'regimen', href: '/screener?vista=regimen' },
] as const;

type Vista = (typeof VISTAS)[number]['id'];

const vistaDe = (value: string | undefined): Vista =>
  VISTAS.some((v) => v.id === value) ? (value as Vista) : 'empresas';

/**
 * Esqueleto de sección en streaming (retest 15-dic, frío): la carcasa
 * (pestañas, título, filtros) pinta al instante y cada lectura llega en
 * su Suspense; antes la página entera esperaba a la lectura más lenta
 * tras el esqueleto de ruta.
 */
function ScreenerSectionSkeleton({ label }: { label: string }) {
  return (
    <div aria-busy="true" className="grid min-w-0 grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(18rem,0.4fr)]" data-testid="screener-section-loading" role="status">
      <span className="sr-only">{label}</span>
      <Card className="p-4 sm:p-5">
        <Skeleton className="mb-4 h-5 w-56" />
        {Array.from({ length: 6 }).map((_, index) => (
          <Skeleton className="mb-3 h-12 w-full last:mb-0" key={index} />
        ))}
      </Card>
      <Card className="p-4 sm:p-5">
        <Skeleton className="mb-4 h-5 w-32" />
        {Array.from({ length: 4 }).map((_, index) => (
          <Skeleton className="mb-3 h-8 w-full last:mb-0" key={index} />
        ))}
      </Card>
    </div>
  );
}

async function VistaTabs({ vista }: { vista: Vista }) {
  const t = await getT();
  const labels: Record<Vista, string> = {
    empresas: t('screener.vistas.empresas'),
    subidas: t('screener.vistas.subidas'),
    bajadas: t('screener.vistas.bajadas'),
    activas: t('screener.vistas.activas'),
    regimen: t('screener.vistas.regimen'),
  };
  return (
    // flex-wrap como en LiveMarketsPanel (fix del 21-oct): con nowrap +
    // overflow-x-auto la 4ª pestaña salía cortada a 390 px ("Acti…") sin
    // pista de que había scroll; al envolver se ven las cinco y ninguna
    // queda a medio pintar. min-h-11 = diana táctil de 44 px.
    <nav aria-label={t('screener.vistasAria')} className="flex flex-wrap gap-1.5">
      {VISTAS.map((v) => (
        <Button key={v.id} asChild variant={vista === v.id ? 'default' : 'outline'} size="sm" className="min-h-11 shrink-0 rounded-md px-3 text-sm">
          <Link aria-current={vista === v.id ? 'page' : undefined} href={v.href} scroll={false}>{labels[v.id]}<LinkPendingIndicator /></Link>
        </Button>
      ))}
    </nav>
  );
}

async function MoversVista({ vista }: { vista: Exclude<Vista, 'empresas'> }) {
  const t = await getT();
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-[1600px] min-w-0 space-y-6 overflow-x-clip">
      <ScreenerTabs active="explorar" />
      <SavedViewsBar scope="screener" />
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold break-words text-gray-100">{t('nav.screener')}</h1>
        <PlainSummary>{t('nav.descriptionsPlain.screener')}</PlainSummary>
      </div>
      <VistaTabs vista={vista} />
      <Suspense fallback={<ScreenerSectionSkeleton label={t('common.states.loading')} />}>
        <MoversStream vista={vista} />
      </Suspense>
    </main>
  );
}

async function MoversStream({ vista }: { vista: Exclude<Vista, 'empresas'> }) {
  const t = await getT();
  const locale = await getLocale();
  let moversResult, tickerContext;
  try {
    [moversResult, tickerContext] = await Promise.all([getMarketMoversResult(25), getTickerContext()]);
    if (!moversResult.data) throw moversResult.error;
  } catch (error) {
    if (isBackendUnavailableError(error)) {
      return <BackendOffline feature={t('screener.metaTitle')} retryHref={`/screener?vista=${vista}`} />;
    }
    throw error;
  }
  const movers = moversResult.data;
  const tickerSets = {
    portfolioTickers: new Set(tickerContext.portfolioTickers),
    watchlistTickers: new Set(tickerContext.watchlistTickers),
  };
  const rows = vista === 'subidas' ? movers.gainers : vista === 'bajadas' ? movers.losers : movers.most_active;
  const caption = vista === 'subidas' ? t('screener.captionSubidas') : vista === 'bajadas' ? t('screener.captionBajadas') : t('screener.captionActivas');
  return (
    <>
      {movers.session_date ? (
        <p className="-mt-2 text-sm text-gray-400">
          {t('screener.sessionLine', { date: formatMarketDate(movers.session_date, undefined, undefined, locale) })}
          {movers.last_registered_at
            ? ` ${t('screener.lastData', { datetime: formatUserDateTime(movers.last_registered_at, { hour: '2-digit', minute: '2-digit', timeZoneName: 'short' }, undefined, locale) })}`
            : ''}
          {movers.excluded_not_comparable
            ? ` ${movers.excluded_not_comparable === 1 ? t('screener.excludedNotComparable.one', { count: movers.excluded_not_comparable }) : t('screener.excludedNotComparable.other', { count: movers.excluded_not_comparable })}`
            : ''}
          {movers.excluded_illiquid
            ? ` ${t('screener.excludedIlliquid', { count: movers.excluded_illiquid })}`
            : ''}
          {!isLatestSessionClose(movers.session_date) ? ` ${t('screener.sessionStale')}` : ''}
        </p>
      ) : rows.length > 0 ? (
        <p className="-mt-2 text-sm text-gray-400">{t('screener.sessionUnknown')}</p>
      ) : null}
      {movers.universe === 0 ? (
        <p className="text-sm text-gray-500">{t('screener.noMovers')}</p>
      ) : (
        <section className="surface-card min-w-0 rounded-xl border border-gray-700/60 bg-surface-1 p-3 sm:p-5">
          <MoversTable rows={rows} caption={caption} tickerSets={tickerSets} showVolume={vista === 'activas'} />
        </section>
      )}
    </>
  );
}

export default async function ScreenerPage({ searchParams }: { searchParams?: Promise<ScreenersQuery & { sector?: string; vista?: string; tab?: string; orden?: string; dir?: string; q?: string | string[] }> }) {
  const t = await getT();
  const locale = await getLocale();
  const fmt = await getFormat();
  const params = await searchParams;
  // A5 (auditoria UX 5, prioridad 4a): /screener es la unica pagina del
  // screener; ?tab=filtros (o un filtro en la URL) muestra el workspace de
  // «Mis filtros» que antes vivia en /screeners.
  const showFiltros =
    params?.tab === 'filtros' || params?.left !== undefined || params?.right !== undefined || params?.ranking !== undefined || params?.universo !== undefined;
  if (showFiltros) {
    return (
      <ScreenersWorkspace
        searchParams={Promise.resolve({
          left: params?.left,
          operator: params?.operator,
          right: params?.right,
          ranking: params?.ranking,
          direction: params?.direction,
          universo: params?.universo,
          pagina: params?.pagina,
        })}
      />
    );
  }
  const vista = vistaDe(params?.vista);
  if (vista === 'regimen') {
    return (
      <main id="content" tabIndex={-1} className="mx-auto w-full max-w-[1600px] min-w-0 space-y-6 overflow-x-clip">
        {/* Igual que en las vistas de movimientos: sin la barra única no
            había forma de llegar a «Mis filtros» ni a «Ranking de fosos». */}
        <ScreenerTabs active="explorar" />
        <SavedViewsBar scope="screener" />
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold break-words text-gray-100">{t('nav.screener')}</h1>
        </div>
        <PlainSummary>{t('nav.descriptionsPlain.screener')}</PlainSummary>
        <VistaTabs vista={vista} />
        <Suspense fallback={<ScreenerSectionSkeleton label={t('common.states.loading')} />}>
          <MarketRegimeVista />
        </Suspense>
      </main>
    );
  }
  if (vista !== 'empresas') return <MoversVista vista={vista} />;
  const sector = sectorEn(params?.sector ?? 'Information Technology');
  // Buscador dentro de la tabla Empresas (?q=): filtra las filas cargadas
  // del sector por ticker/nombre; el sector y el orden se conservan.
  const tableQuery = (Array.isArray(params?.q) ? params.q[0] : params?.q)?.trim().slice(0, 80) ?? '';
  const exploreSort = parseExploreSort(params?.orden, params?.dir);
  const sectorHref = `/screener?sector=${encodeURIComponent(sector)}`;
  const orderQuery = exploreSort ? `orden=${exploreSort.key}&dir=${exploreSort.dir}` : undefined;
  const searchQuery = tableQuery ? `q=${encodeURIComponent(tableQuery)}` : undefined;
  const extraQuery = [orderQuery, searchQuery].filter(Boolean).join('&') || undefined;
  const clearSearchHref = orderQuery ? `${sectorHref}&${orderQuery}` : sectorHref;
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-[1600px] min-w-0 space-y-6 overflow-x-clip">
      <ScreenerTabs active="explorar" />
      <SavedViewsBar scope="screener" />
      <div className="min-w-0 space-y-1">
        <h1 className="text-xl font-semibold break-words text-gray-100 sm:text-2xl">{t('nav.screener')}</h1>
        <PlainSummary>{t('nav.descriptionsPlain.screener')}</PlainSummary>
      </div>
      <div aria-label={t('screener.filtersAria')} className="surface-card flex min-w-0 flex-col gap-2 rounded-lg border border-gray-700/60 bg-surface-1 p-2 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
        <VistaTabs vista={vista} />
        <form action="/screener" method="get" role="search" aria-label={t('screener.tableSearchLabel')} className="flex min-w-0 flex-wrap items-center gap-2">
          <input type="hidden" name="sector" value={sector} />
          {exploreSort ? <input type="hidden" name="orden" value={exploreSort.key} /> : null}
          {exploreSort ? <input type="hidden" name="dir" value={exploreSort.dir} /> : null}
          <label className="sr-only" htmlFor="screener-table-search">{t('screener.tableSearchLabel')}</label>
          <input
            id="screener-table-search"
            name="q"
            type="search"
            defaultValue={tableQuery}
            placeholder={t('screener.tableSearchPlaceholder')}
            className="h-11 min-w-0 flex-1 rounded-md border border-gray-700 bg-gray-900 px-3 text-base text-gray-200 sm:w-56 sm:flex-none"
          />
          <Button type="submit" variant="outline" size="sm" className="min-h-11">{t('screener.tableSearchSubmit')}</Button>
          {tableQuery ? (
            <Link href={clearSearchHref} scroll={false} className="inline-flex min-h-11 items-center px-2 text-sm text-teal-300">
              {t('screener.tableSearchClear')}
            </Link>
          ) : null}
        </form>
        <SectorSelect
          options={SECTORES.map((s) => ({ value: s.en, label: sectorEs(s.en, locale) }))}
          value={sector}
          extraQuery={extraQuery}
        />
      </div>
      <Suspense fallback={<ScreenerSectionSkeleton label={t('common.states.loading')} />}>
        <EmpresasStream exploreSort={exploreSort} params={params} sector={sector} tableQuery={tableQuery} />
      </Suspense>
    </main>
  );
}

type ScreenerParams = ScreenersQuery & { sector?: string; vista?: string; tab?: string; orden?: string; dir?: string; q?: string | string[] };

async function EmpresasStream({ exploreSort, params, sector, tableQuery }: {
  exploreSort: ReturnType<typeof parseExploreSort>;
  params: ScreenerParams | undefined;
  sector: string;
  tableQuery: string;
}) {
  const t = await getT();
  const locale = await getLocale();
  const fmt = await getFormat();
  // Screener (backend) e índices (backend) son independientes: en paralelo
  // en vez de en serie. El flag distingue "backend caído" (reintentar) de
  // "filtro sin resultados" (cambiar de sector).
  const [screenerResult, indicesResult, engineScreens, watchlist] = await Promise.all([
    getScreenerStocksRealWithStatus({ sector, limit: 25 }, { rateLimitMode: 'surface' }).then(
      (result) => ({ ...result, error: null as unknown }),
      (error: unknown) => ({
        rows: [] as Awaited<ReturnType<typeof getScreenerStocksRealWithStatus>>['rows'],
        refreshing: false,
        unavailable: false,
        universeSize: null as number | null,
        staleAsOf: null as string | null,
        rateLimitSeconds: undefined,
        error,
      }),
    ),
    // Resultado discriminado PROPIO (datos/error): la tarjeta de índices no
    // infiere su estado de la petición vecina (screener). Cada llamada puede
    // fallar de forma independiente (caché, ruta, proveedor).
    getMarketIndicesResult(),
    // Motor de análisis (POST /api/screeners/run ad-hoc y filtros guardados):
    // si cae, la tabla Finnhub de abajo queda como lectura offline.
    getSavedScreenerEngines().then(
      (screens) => ({ screens, engineDown: false }),
      () => ({ screens: [] as Awaited<ReturnType<typeof getSavedScreenerEngines>>, engineDown: true }),
    ),
    getWatchlistState(),
  ]);
  const followed = new Set(watchlist.items.map((item) => item.symbol.trim().toUpperCase()));
  // One opaque identity per successful read; no watchlist contents cross via the token.
  const membershipSnapshot = watchlist.unavailable ? undefined : randomUUID();
  const {
    rows,
    refreshing: screenerRefreshing,
    unavailable: screenerUnavailable,
    universeSize,
    staleAsOf: screenerStaleAsOf,
    error: screenerError,
  } = screenerResult;
  const rateLimitSeconds = screenerResult.rateLimitSeconds ?? explicitResearchRateLimitWaitSeconds(screenerError);
  const backendDown = screenerError !== null || screenerUnavailable;
  // Orden por columna (A21 escritorio): sin ?orden= manda el backend; con
  // él se reordenan solo las filas mostradas y la tarjeta lo declara.
  // Procedencia de la tabla (P2.11): la cabecera declara la sesión/fuente
  // comunes (la moda, no la unanimidad: con unanimidad una sola fila de otra
  // sesión hacía que TODAS repitieran fecha+fuente). Pero la frescura se
  // juzga sobre TODAS las filas: antes mandaba la fecha más reciente y una
  // mayoría vieja con una fila fresca se declaraba sin aviso de dato
  // antiguo; y las filas en vivo (timestamp, sin priceDate) no contaban
  // como fechadas ni aportaban fuente a la cabecera.
  const visibleRows = filterCompanyRows(rows, tableQuery);
  const freshness = summarizeScreenerFreshness(
    visibleRows.map((row) => ({ ...row, sourceLabel: priceSourceLabel(row.priceSource) })),
  );
  const sortedRows = sortExploreRows(visibleRows.map((row, i) => ({ ...row, evidence: freshness.observations[i] })), exploreSort);
  const tablePriceDate = freshness.modalDate;
  // Only a source present on every displayed row may stand for the table.
  const tablePriceSource = freshness.modalSourceCount === visibleRows.length ? freshness.modalSource : null;
  const sourceCounts = new Map<string, number>();
  for (const row of visibleRows) {
    const source = priceSourceLabel(row.priceSource);
    if (source) sourceCounts.set(source, (sourceCounts.get(source) ?? 0) + 1);
  }
  const sourceCount = (source: string, count: number) =>
    `${source} (${fmt.formatNumber(count)}/${fmt.formatNumber(visibleRows.length)})`;
  const priceSources = [...sourceCounts].map(([source, count]) => sourceCount(source, count));
  const unknownSources = visibleRows.length - [...sourceCounts.values()].reduce((total, n) => total + n, 0);
  if (unknownSources > 0) priceSources.push(sourceCount(t('ui.dataState.sourceUnknown'), unknownSources));
  const sourceSummary = tablePriceSource ?? (sourceCounts.size > 0 ? priceSources.join(' · ') : null);
  const knownUniverse = universeSize !== null && Number.isSafeInteger(universeSize) && universeSize > 0;
  const shown = fmt.formatNumber(visibleRows.length);
  const coverage = backendDown
    ? `${t('screener.coverage')}: ${naFor(locale)}`
    : tableQuery
      ? `${t('screener.tableSearchResults', { shown, total: fmt.formatNumber(rows.length), query: tableQuery })}${knownUniverse ? ` · ${t('screener.basicUniverse', { count: fmt.formatNumber(universeSize) })}` : ''}`
      : rows.length === 0 && screenerRefreshing
        ? `${t('screener.coverage')}: ${t('common.states.loading')}`
        : knownUniverse
        ? t('screener.shownOfUniverse', { shown, count: fmt.formatNumber(universeSize) })
        : `${t('screener.resultsTitle')}: ${shown}${knownUniverse ? '' : ` · ${t('screener.coverage')}: ${naFor(locale)}`}`;
  const oldestPriceDate = freshness.oldestDate;
  const latestPriceDate = freshness.latestDate;
  const modeOf = (values: Array<string | null | undefined>): string | null => {
    const counts = new Map<string, number>();
    for (const value of values) if (value) counts.set(value, (counts.get(value) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
  };
  const capNoteOf = (row: (typeof rows)[number]) => (row.marketCap != null && row.marketCap > 0 && row.marketCapSource
    ? `${row.marketCapSource}|${row.marketCapAsOf ?? ''}` : null);
  // La nota de procedencia describe la tabla VISIBLE: con ?q= la moda de
  // las filas ocultas declaraba una fuente/fecha que ninguna fila mostrada
  // tenía (y marcaba como excepción a la única visible).
  const modalCapNote = modeOf(visibleRows.map(capNoteOf));
  const uniformCapNote = modalCapNote ? modalCapNote.split('|') : null;
  const allCurrencyMissing = visibleRows.length > 0 && visibleRows.every((row) => !isValidCurrencyCode(row.currency));
  // Solo se trasladan el sector y el orden validados. Un reintento no
  // debe devolver la lista en otro orden sin que el usuario lo pida.
  const sectorHref = `/screener?sector=${encodeURIComponent(sector)}`;
  const orderQuery = exploreSort ? `orden=${exploreSort.key}&dir=${exploreSort.dir}` : undefined;
  const searchQuery = tableQuery ? `q=${encodeURIComponent(tableQuery)}` : undefined;
  const extraQuery = [orderQuery, searchQuery].filter(Boolean).join('&') || undefined;
  const retryHref = extraQuery ? `${sectorHref}&${extraQuery}` : sectorHref;
  const clearSearchHref = orderQuery ? `${sectorHref}&${orderQuery}` : sectorHref;
  const sortColumnLabels: Record<ExploreSortKey, string> = {
    ticker: 'Ticker',
    precio: t('screener.colPrice'),
    cambio: t('screener.colChange'),
    cap: t('screener.colMarketCap'),
  };
  const sortDirection = exploreSort?.key === 'ticker'
    ? (exploreSort.dir === 'asc' ? 'A → Z' : 'Z → A')
    : (exploreSort?.dir === 'asc' ? t('screener.screens.asc') : t('screener.screens.desc'));
  const sortHeader = (key: ExploreSortKey, dataCol: string, className: string) => {
    const active = exploreSort?.key === key;
    return (
      <th
        data-col={dataCol}
        className={className}
        scope="col"
        aria-sort={active ? (exploreSort.dir === 'asc' ? 'ascending' : 'descending') : undefined}
      >
        <Link
          href={`${exploreSortHref(sector, exploreSort, key)}${searchQuery ? `&${searchQuery}` : ''}`}
          scroll={false}
          aria-label={t('screener.sortByColumn', { column: sortColumnLabels[key] })}
          className={`inline-flex min-h-[44px] items-center gap-1 hover:text-teal-300 ${active ? 'text-teal-300' : ''}`}
        >
          {sortColumnLabels[key]}
          <span aria-hidden="true">{active ? (exploreSort.dir === 'asc' ? '↑' : '↓') : '↕'}</span>
        </Link>
      </th>
    );
  };
  // Un indice sin precio real (fallo del proveedor) no se pinta como $0.00.
  const validIndices = indicesResult.data.filter((i) => Number.isFinite(i.price) && i.price > 0);
  // «Desconectado» solo lo decide el error PROPIO de índices (5xx o sin red
  // según el helper común, no un 4xx): antes se miraba el fallo del screener,
  // así una ruta caída apagaba la tarjeta de la otra y viceversa. Con la
  // petición de índices completada y la lista vacía, «Sin datos de índices»
  // es la lectura honesta.
  const indicesState = indicesCardState(validIndices.length, indicesResult.error, isBackendUnavailableError);
  // F152: un nivel de índice no es dinero - sin sufijo «US$». Solo las
  // series etiquetadas "usd" (Bitcoin/Oro/Plata) llevan US$; un nivel de
  // índice o una serie sin unidad conocida va como número plano, jamás
  // asumiendo dólares.
  const formatIndexValue = (i: (typeof validIndices)[number]) =>
    i.unit === 'usd'
      ? fmt.formatPrice(i.price, 'USD')
      : fmt.formatNumber(i.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  // Solo esta vista acredita la query: el servidor ya ha resuelto las
  // filas con el sector y el orden de estos mismos parámetros.
  const routeEvidence = !backendDown && rows.length > 0
    ? lastGoodRouteEvidence('/screener', Object.entries(params ?? {}).flatMap(([name, value]) =>
      (Array.isArray(value) ? value : [value]).flatMap((entry) => entry === undefined ? [] : [[name, entry] as const]),
    ))
    : undefined;

  return (
    <div className="space-y-6" data-last-good-route={routeEvidence}>
      <div className="min-w-0 space-y-1">
        <p className="text-sm tabular-nums text-gray-400">{coverage}</p>
        <div data-testid="screener-quote-provenance">
          <ProvenanceLine
            locale={locale}
            asOf={tablePriceDate ?? latestPriceDate}
            source={sourceSummary}
            staleAfterMs={freshness.allFresh ? Number.POSITIVE_INFINITY : 1}
            explain
          />
        </div>
      </div>
      <div className="grid min-w-0 grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(18rem,0.4fr)]">
        <Card className="min-w-0 border-gray-800">
          <CardHeader>
            <div className="flex items-center gap-1">
              <CardTitle as="h2" className="text-lg break-words">{t('screener.opportunitiesTitle', { sector: sectorEs(sector, locale) })}</CardTitle>
              <InfoTip label={t('screener.expertDetail')}><p>{t('screener.plainSummary')}</p><p>{t('screener.expertText')}</p></InfoTip>
            </div>
            {/* La cabecera de tabla es invisible en las tarjetas móviles.
                Mismos destinos y criterio de desempate, sin estado paralelo. */}
            {rows.length > 0 ? (
              <details className="md:hidden">
                <summary className="min-h-11 cursor-pointer rounded-lg border border-gray-700 px-3 py-3 text-sm text-teal-300">
                  {exploreSort
                    ? `${sortColumnLabels[exploreSort.key]} · ${sortDirection}`
                    : t('screener.orderBy')}
                </summary>
                <div className="mt-1 grid grid-cols-2 gap-1">
                  {(Object.keys(sortColumnLabels) as ExploreSortKey[]).map((key) => (
                    <Link
                      key={key}
                      href={`${exploreSortHref(sector, exploreSort, key)}${searchQuery ? `&${searchQuery}` : ''}`}
                      scroll={false}
                      aria-current={exploreSort?.key === key ? 'true' : undefined}
                      aria-label={t('screener.sortByColumn', { column: sortColumnLabels[key] })}
                      className="flex min-h-11 min-w-0 items-center justify-between gap-1 rounded-lg px-2 text-sm text-gray-200 hover:bg-surface-2 aria-current:bg-surface-2 aria-current:text-teal-300"
                    >
                      <span className="min-w-0 wrap-anywhere">{sortColumnLabels[key]}</span>
                      <span aria-hidden="true">{exploreSort?.key === key ? (exploreSort.dir === 'asc' ? '↑' : '↓') : '↕'}</span>
                    </Link>
                  ))}
                </div>
                {exploreSort ? (
                  <Link href={searchQuery ? `${sectorHref}&${searchQuery}` : sectorHref} scroll={false} className="inline-flex min-h-11 items-center px-2 text-sm text-teal-300">
                    {t('screener.clearSelection')}
                  </Link>
                ) : null}
              </details>
            ) : null}
            {exploreSort && rows.length > 0 ? (
              <p className="mt-1 text-sm text-gray-400">{t('screener.sortScope', { column: sortColumnLabels[exploreSort.key], count: visibleRows.length })}</p>
            ) : null}
            {/* Qué es esta tabla y detalle experto: en la (i) del título,
                no como dos bloques de texto antes de la primera fila. */}
            {screenerStaleAsOf ? (
              <p className="mt-1 text-sm font-medium text-gray-400" role="status">{t('screener.staleDated', { datetime: fmt.formatUserDateTime(screenerStaleAsOf, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) })}</p>
            ) : null}
          </CardHeader>
          <CardContent className="min-w-0 px-3 sm:px-6">
            {rateLimitSeconds !== null ? <ResearchRateLimited key={randomUUID()} waitSeconds={rateLimitSeconds} inline /> : null}
            {rateLimitSeconds !== null && rows.length === 0 ? null : rows.length > 0 && visibleRows.length === 0 ? (
              <DataState
                locale={locale}
                kind="empty"
                description={t('screener.tableSearchNoMatch', { query: tableQuery })}
                action={(
                  <Button asChild variant="outline" className="min-h-[44px] px-6">
                    <Link href={clearSearchHref}>{t('screener.tableSearchClear')}</Link>
                  </Button>
                )}
              />
            ) : rows.length === 0 ? (
              backendDown ? (
              /* Estado uniforme de error (P2.8): mismo reintento en línea,
               * sin tirar el resto de la página (filtros, índices). */
              <DataState
                locale={locale}
                kind="error"
                title={t('screener.marketDataUnavailable')}
                description={`${t('screener.noDataNow')} ${t('ui.system.failedDetail')}`}
                action={(
                  <Button asChild className="min-h-[44px] px-6">
                    <Link href={retryHref}>
                      <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                      {t('common.actions.retry')}
                    </Link>
                  </Button>
                )}
              />
              ) : screenerRefreshing ? (
              /* Carga fría: el motor responde pero aún no tiene precios (refresco
               * en vuelo). No es «filtro sin resultados»: la acción es reintentar
               * en unos segundos, no cambiar de sector. */
              <DataState
                locale={locale}
                kind="loading"
                title={t('screener.loadingPrices')}
                description={(
                  <Button asChild className="min-h-[44px] px-6" variant="outline">
                    <Link href={retryHref}>
                      <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                      {t('common.actions.retry')}
                    </Link>
                  </Button>
                )}
              />
              ) : (
              /* Distinto del anterior: aquí el motor responde y el filtro no tiene
               * coincidencias. No se ofrece "Reintentar" porque repetir la misma
               * consulta daría el mismo vacío: la acción es cambiar de sector. */
              <DataState
                locale={locale}
                kind="empty"
                description={t('screener.noResultsForSector', { sector: sectorEs(sector, locale) })}
              />
              )
            ) : (
              <>
              {freshness.mixed && oldestPriceDate && latestPriceDate ? (
                <p className="mb-2 text-sm font-medium text-gray-400" role="status">
                  {t('screener.mixedSessions', {
                    fresh: freshness.fresh,
                    total: freshness.total,
                    from: formatMarketDate(oldestPriceDate, undefined, undefined, locale),
                    to: formatMarketDate(latestPriceDate, undefined, undefined, locale),
                  })}
                  {freshness.undated > 0 ? ` ${t('screener.undatedRows', { count: freshness.undated })}` : ''}
                </p>
              ) : freshness.undated > 0 ? (
                <p className="mb-2 text-sm font-medium text-gray-400" role="status">
                  {t('screener.undatedRows', { count: freshness.undated })}
                </p>
              ) : null}
              {uniformCapNote ? (
                <p className="mb-2 text-sm text-gray-400">
                  {uniformCapNote[1]
                    ? t('screener.capProvenance', { source: uniformCapNote[0], date: formatMarketDate(uniformCapNote[1], undefined, undefined, locale) })
                    : uniformCapNote[0]}
                </p>
              ) : visibleRows.some((row) => row.marketCap != null && row.marketCap > 0) ? (
                <p className="mb-2 text-sm text-gray-400">{t('screener.capProvenanceUnknown')}</p>
              ) : null}
              {allCurrencyMissing ? (
                <p className="mb-2 text-sm text-gray-400">{t('screener.currencyMissing')}</p>
              ) : null}
              <ColumnToggle
                tableId="screener"
                columns={[
                  // priority: el nombre nace visible tambien en movil; sin el, la
                  // fila era solo el ticker y no se sabia que empresa es.
                  { key: 'name', label: t('screener.colName'), priority: true },
                  { key: 'price', label: t('screener.colPrice'), priority: true },
                  { key: 'change', label: t('screener.colChange'), priority: true },
                  // priority: el resumen en llano promete la capitalización; sin
                  // priority nacía oculta en móvil y la columna prometida no
                  // aparecía (auditoría 15-dic-2026).
                  { key: 'mktcap', label: t('screener.colMarketCap'), priority: true },
                ]}
                labels={{ button: t('ui.colToggle.button'), reset: t('ui.colToggle.reset') }}
              >
                <OverflowScrollRegion label={t('screener.tableRegionLabel')}>
                {/*
                  Misma <table> en el DOM en todos los viewports (accesibilidad y
                  tests): en <md las filas se muestran como cards apiladas
                  (display block + etiquetas por celda) y desde md como tabla.
                */}
                <table className="w-full text-sm">
                  <caption className="sr-only">{t('screener.tableCaption')}</caption>
                  <thead className="hidden md:table-header-group">
                    <tr className="border-b border-gray-700/60 text-left text-xs uppercase tracking-wide text-gray-500">
                      {sortHeader('ticker', 'ticker', 'pb-3 pr-4')}
                      <th data-col="name" className="pb-3 pr-4" scope="col">{t('screener.colName')}</th>
                      {sortHeader('precio', 'price', 'pb-3 pr-4 text-right')}
                      {sortHeader('cambio', 'change', 'pb-3 pr-4 text-right')}
                      {sortHeader('cap', 'mktcap', 'pb-3 pr-4 text-right')}
                      <th data-col="follow" className="pb-3 text-right" scope="col">{t('screener.colFollow')}</th>
                    </tr>
                  </thead>
                  <tbody className="block space-y-2 md:table-row-group md:space-y-0">
                    {sortedRows.map((r) => (
                      <tr key={r.symbol} className="surface-card block rounded-xl border border-gray-700/60 bg-surface-2/50 p-3 transition-colors hover:bg-surface-2/70 max-md:[content-visibility:auto] max-md:[contain-intrinsic-size:auto_180px] md:table-row md:rounded-none md:border-0 md:border-b md:border-gray-800/60 md:bg-transparent md:p-0 md:shadow-none md:hover:bg-surface-2/40 md:last:border-0">
                        <td data-col="ticker" className="flex items-center justify-between gap-3 py-0.5 md:table-cell md:py-3 md:pr-4">
                          <span className="text-sm text-gray-400 md:hidden">Ticker</span>
                          <Link
                            href={`/research/${r.symbol}`}
                            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center text-base font-bold text-teal-300 hover:text-teal-200"
                          >
                            {r.symbol}
                          </Link>
                        </td>
                        <td data-col="name" className="flex items-center justify-between gap-3 py-0.5 md:table-cell md:py-3 md:pr-4">
                          <span className="shrink-0 text-sm text-gray-400 md:hidden">{t('screener.colName')}</span>
                          {/* Mismo destino que el ticker (ya 44 px): el nombre amplía su zona
                              táctil con el pseudo-elemento (48 px efectivos dentro de la tarjeta). */}
                          <Link href={`/research/${r.symbol}`} className="relative min-w-0 max-w-[55vw] truncate text-right text-gray-300 before:absolute before:-inset-3.5 before:content-[''] hover:text-teal-200 md:max-w-[220px] md:text-left" title={companyDisplayName(r.name, r.symbol, locale)}>{companyDisplayName(r.name, r.symbol, locale)}</Link>
                        </td>
                        <td data-col="price" className="flex items-center justify-between gap-3 py-0.5 md:table-cell md:py-3 md:pr-4 md:text-right">
                          <span className="text-sm text-gray-400 md:hidden">{t('screener.colPrice')}</span>
                          <div className="text-right">
                            <span className="text-lg font-bold tabular-nums text-gray-100">{screenerPrice(r.price, r.currency, locale)}</span>
                            {!isValidCurrencyCode(r.currency) && !allCurrencyMissing ? <div className="text-sm text-gray-400">{t('screener.currencyMissing')}</div> : null}
                            {r.evidence.date && r.evidence.date !== tablePriceDate ? (
                              <div className="text-sm font-medium text-gray-400">{t('screener.dailyData', { date: formatMarketDate(r.evidence.date, undefined, undefined, locale) })}</div>
                            ) : !r.evidence.date ? (
                              <div className="text-sm text-gray-400">{quoteObserved(r.evidence.timestamp, r.priceTimestampKind, locale)}</div>
                            ) : null}
                            {priceSourceLabel(r.priceSource) !== tablePriceSource ? (
                              <div><PriceProvenanceLine align="end" provenance={{ source: r.priceSource, date: r.evidence.date, timestamp: r.evidence.date ? null : r.evidence.timestamp, registeredAt: r.evidence.date ? r.priceRegisteredAt : null }} /></div>
                            ) : null}
                          </div>
                        </td>
                        <td data-col="change" className="flex items-center justify-between gap-3 py-0.5 md:table-cell md:py-3 md:pr-4 md:text-right">
                          <span className="text-sm text-gray-400 md:hidden">{t('screener.colChange')}</span>
                          <span className={`text-base font-semibold tabular-nums ${changeToneClass(r.changePercent != null && Number.isFinite(r.changePercent) && r.changePercent >= -100 ? r.changePercent : null)}`}>
                            {r.changePercent == null || !Number.isFinite(r.changePercent) || r.changePercent < -100 ? naFor(locale) : formatPercent(r.changePercent, { fromRatio: false, digits: 2, signDisplay: 'always' }, undefined, locale)}
                          </span>
                        </td>
                        <td data-col="mktcap" className="flex items-center justify-between gap-3 py-0.5 md:table-cell md:py-3 md:pr-4 md:text-right">
                          <span className="text-sm text-gray-400 md:hidden">{t('screener.colMarketCap')}</span>
                          <span className="text-base tabular-nums text-gray-200">
                            {r.marketCap != null && r.marketCap > 0 ? screenerMarketCap(r.marketCap, r.marketCapCurrency, locale) : naFor(locale)}
                            {modalCapNote && capNoteOf(r) !== modalCapNote && r.marketCap != null && r.marketCap > 0 ? <span className="block font-sans text-sm text-gray-400">{r.marketCapSource ? (r.marketCapAsOf ? t('screener.capNote', { source: r.marketCapSource, date: formatMarketDate(r.marketCapAsOf, undefined, undefined, locale) }) : r.marketCapSource) : t('screener.capProvenanceUnknown')}</span> : null}
                          </span>
                        </td>
                        <td data-col="follow" className="mt-1 flex items-center justify-between gap-3 border-t border-gray-800/60 pt-2 md:table-cell md:mt-0 md:border-0 md:py-3 md:pt-3 md:text-right">
                          <span className="text-sm text-gray-400 md:hidden">{t('screener.colFollow')}</span>
                          <div className="min-w-0 [&_button]:h-auto [&_button]:whitespace-normal">
                            <FollowButton symbol={r.symbol} company={companyDisplayName(r.name, r.symbol, locale)} isFollowed={followed.has(r.symbol.trim().toUpperCase())} stateUnknown={watchlist.unavailable} membershipSnapshot={membershipSnapshot} />
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                </OverflowScrollRegion>
              </ColumnToggle>
              </>
            )}
          </CardContent>
        </Card>

        <Card className="min-w-0 border-gray-800">
          <CardHeader>
            <CardTitle className="text-base">{t('screener.indicesTitle')}</CardTitle>
          </CardHeader>
          <CardContent>
            {indicesState === 'unavailable' ? (
              /* Mismo tratamiento que la tabla de arriba, en línea: la página
               * sigue teniendo contenido útil (filtros, motor) y sustituir la
               * tarjeta por un error a pantalla completa tiraría el resto.
               * Solo cuando el servidor NO ha podido completar la consulta: con
               * el servidor operativo y la lista vacía, «Sin datos de índices»
               * es la lectura honesta. */
              <div className="py-6 text-center">
                <span className="inline-block rounded-full border border-gray-700/60 bg-gray-800/40 px-3 py-1.5 text-sm font-semibold uppercase tracking-wide text-gray-400">
                  {t('screener.indicesUnavailable')}
                </span>
                <p className="mt-4 text-sm text-gray-400">
                  {t('ui.system.failedDetail')}
                </p>
                {rateLimitSeconds === null ? (
                  <Button asChild variant="outline" size="sm" className="mt-4 min-h-[44px]">
                    <Link href={retryHref}>
                      <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                      {t('common.actions.retry')}
                    </Link>
                  </Button>
                ) : null}
              </div>
            ) : (
              <>
                <div className="space-y-3">
                  {validIndices.map((i) => (
                    <div key={i.symbol} className="min-w-0 space-y-1 border-b border-gray-800 pb-3 last:border-0 last:pb-0">
                      <span className="block text-sm leading-5 text-gray-300">{marketIndexName(i, locale)}</span>
                      <div className="text-right">
                        <span className="text-lg font-bold tabular-nums text-gray-100">{formatIndexValue(i)}{i.unit === 'index' ? ` ${t('screener.indexPoints')}` : ''}</span>
                      </div>
                      <div className="text-right text-sm text-gray-400">{quoteObserved(i.priceAsOf, 'daily_candle_open', locale)}</div>
                    </div>
                  ))}
                  {validIndices.length === 0 && <p className="text-sm text-gray-500">{t('screener.noIndices')}</p>}
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>
      <Card className="min-w-0 border-gray-800">
        <CardHeader>
          <div className="flex flex-wrap items-center gap-2">
            <CardTitle className="text-base break-words">{t('screener.engineTitle')}</CardTitle>
            {engineScreens.engineDown ? (
              <Badge variant="outline">{t('screener.engineDownBadge')}</Badge>
            ) : engineScreens.screens.length === 0 ? (
              <Badge variant="outline">{t('screener.noSavedFiltersBadge')}</Badge>
            ) : (
              <Badge>{engineScreens.screens.length === 1 ? t('screener.savedFilters.one', { count: 1 }) : t('screener.savedFilters.other', { count: engineScreens.screens.length })}</Badge>
            )}
            <Button asChild variant="outline" size="sm" className="ml-auto min-h-11">
              <Link href="/screener?tab=filtros">{t('screener.openScreeners')}</Link>
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {engineScreens.engineDown ? (
            <p className="text-sm text-gray-500">
              {t('screener.engineDownText')}
            </p>
          ) : engineScreens.screens.length === 0 ? (
            <p className="text-sm text-gray-500">
              {t('screener.noSavedFiltersText')}{' '}
              <Link href="/screener?tab=filtros" className="text-teal-300 underline underline-offset-2 hover:text-teal-200">
                {t('screener.createFirstLink')}
              </Link>.
            </p>
          ) : (
            <ul className="flex flex-wrap gap-2">
              {engineScreens.screens.slice(0, 6).map((screen) => (
                <li key={screen.id}>
                  <Button asChild variant="outline" size="sm" className="min-h-11">
                    <Link href={`/screeners/${screen.id}`}>{screen.name}</Link>
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>


      <ValuationSummaryGrid quotes={visibleRows.map(s => ({
        symbol: s.symbol,
        price: Number.isFinite(s.price) && s.price > 0 ? s.price : null,
        currency: s.currency ?? null,
        // Misma sesión que declara la fila de la tabla, también en la tarjeta.
        priceAsOf: s.priceDate ?? (s.priceTimestampKind === 'quote' && s.priceAsOf ? sessionDateEt(s.priceAsOf) : null),
      }))} />
    </div>
  );
}

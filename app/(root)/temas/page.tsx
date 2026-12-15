import { Suspense } from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { TrendingDown, TrendingUp } from 'lucide-react';
import { Skeleton } from '@/components/ui/skeleton';
import { PlainSummary } from '@/components/ui/experience-mode';

import BackendOffline from '@/components/system/BackendOffline';
import { MarketThemesRefreshing } from './_components/MarketThemesRefreshing';
import { ThemeBrainButton } from './_components/ThemeBrainButton';
import { ThemeOrderToggle } from './_components/ThemeOrderToggle';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getBottlenecks } from '@/lib/actions/bottlenecks.actions';
import { getMarketThemes } from '@/lib/actions/market-themes.actions';
import { getFlowHoldings, getMoneyFlow, getMoneyFlowThemes } from '@/lib/actions/money-flows.actions';
import type { MoneyFlowThemeSummary } from '@/lib/market/flows';
import { themeReasonText } from '@/lib/market/theme-reason-text';
import { themeMethodText } from '@/lib/market/theme-method-text';
import { ThemeFlow, ThemeFlowUnavailable } from './_components/ThemeFlow';
import { ThemeFundamentals } from './_components/ThemeFundamentals';
import type { Formatters } from '@/lib/format';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import type { TranslateFn } from '@/lib/i18n/translate';
import {
  constituentContribution,
  constituentWeight,
  m1Window,
  parseThemeOrder,
  sortThemes,
  themeBadge,
  themeMetric,
  themeRank,
  themeTone,
  type MarketTheme,
  type ThemeOrder,
} from '@/lib/market/themes';
import { paginateThemes, parseThemePage, themePageHref } from '@/lib/market/theme-pagination';
import { THEME_TO_BOTTLENECK, basketName, bottleneckThemeName } from '@/lib/market/theme-bottleneck-map';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('themes.page.metaTitle', 'themes.page.metaDescription');
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

type PageProps = { searchParams: Promise<{ orden?: string | string[]; pagina?: string | string[] }> };

const pctWith = (fmt: Formatters) => (value: number | null) =>
  value === null ? fmt.na : fmt.formatPercent(value, { fromRatio: false, digits: 1, signDisplay: 'always' });

const BADGE_LABELS = {
  'turn-up': 'themes.page.badge.turnUp',
  'turn-down': 'themes.page.badge.turnDown',
  hot: 'themes.page.badge.hot',
} as const;

const TONE_CARD = {
  up: 'border-teal-400/25 bg-gradient-to-br from-teal-400/10 to-transparent',
  down: 'border-red-400/25 bg-gradient-to-br from-red-400/10 to-transparent',
  none: 'border-gray-800 bg-gray-900/40',
} as const;
const TONE_TEXT = { up: 'text-teal-300', down: 'text-red-400', none: 'text-gray-500' } as const;

type FlowHoldings = { portfolio: Set<string>; watchlist: Set<string>; unavailable: boolean };
type BottlenecksPayload = Awaited<ReturnType<typeof getBottlenecks>> | null;

type DeferredThemeData = {
  bottlenecks: Promise<BottlenecksPayload>;
  flowIds: Promise<MoneyFlowThemeSummary[]>;
  holdings: Promise<FlowHoldings>;
};

function ThemeCard({
  theme,
  order,
  deferred,
  t,
  fmt,
}: {
  t: TranslateFn;
  fmt: Formatters;
  theme: MarketTheme;
  order: ThemeOrder;
  deferred: DeferredThemeData;
}) {
  const pct = pctWith(fmt);
  const NA = fmt.na;
  const main = themeMetric(theme, order);
  const other = order === 'ytd' ? theme.m1 : theme.ytd;
  const tone = themeTone(main.pct);
  const rank = themeRank(theme, order);
  const badge = themeBadge(theme, order);
  const first = order === 'ytd' ? theme.ytd : theme.m1;
  const firstLabel = order === 'ytd' ? 'YTD' : '1M';
  const metrics: string[] = [];
  // Cobertura real por métrica: la media es de los valores con dato, no de
  // toda la cesta; decir «media de {n_total}» con cobertura parcial engaña.
  if (theme.ytd.pct !== null) metrics.push(`YTD ${pct(theme.ytd.pct)} (${theme.ytd.n}/${theme.n_total})`);
  if (theme.m1.pct !== null) metrics.push(`1M ${pct(theme.m1.pct)} (${theme.m1.n}/${theme.n_total})`);
  const name = basketName(theme.id, theme.name, t);
  const brainQuestion = t('themes.page.brainQuestion', {
    name,
    metrics: metrics.length > 0 ? t('themes.page.brainMetrics', { metrics: metrics.join(', ') }) : '',
  });
  const rows = [...theme.constituents].sort(
    (x, y) =>
      ((order === 'ytd' ? y.ytd : y.m1) ?? -Infinity) - ((order === 'ytd' ? x.ytd : x.m1) ?? -Infinity),
  );
  const Arrow = tone === 'down' ? TrendingDown : TrendingUp;
  return (
    <li className={`rounded-xl border [content-visibility:auto] [contain-intrinsic-size:auto_220px] ${TONE_CARD[tone]}`}>
      <details className="group">
        <summary className="flex min-h-12 cursor-pointer list-none flex-col gap-3 p-4 [&::-webkit-details-marker]:hidden">
          <div className="flex items-start justify-between gap-2">
            <p className="text-xs font-semibold text-gray-500">{rank === null ? NA : `#${rank}`}</p>
            {badge ? (
              <span
                className={`rounded px-1.5 py-0.5 text-xs font-bold uppercase ${
                  badge.kind === 'turn-up'
                    ? 'bg-teal-400/15 text-teal-300'
                    : badge.kind === 'turn-down'
                      ? 'bg-red-400/15 text-red-300'
                      : 'bg-red-600 text-white'
                }`}
              >
                {t(BADGE_LABELS[badge.kind])}
              </span>
            ) : null}
          </div>
          <h2 className="text-sm font-semibold text-gray-100">{name}</h2>
          {main.pct === null ? (
            <p className="text-lg font-semibold text-gray-500">{t('themes.page.notEnoughData')}</p>
          ) : (
            <p className={`flex items-center gap-2 text-3xl font-bold tabular-nums ${TONE_TEXT[tone]}`}>
              <Arrow aria-hidden="true" className="h-5 w-5" />
              {pct(main.pct)}
            </p>
          )}
          <div className="flex items-center justify-between border-t border-gray-800 pt-2 text-xs text-gray-500">
            <span>{t('themes.page.coverage', { n: main.n, total: theme.n_total })}</span>
            <span className={`font-semibold tabular-nums ${TONE_TEXT[themeTone(other.pct)]}`}>
              {order === 'ytd' ? '1M' : 'YTD'}: {pct(other.pct)}
            </span>
          </div>
        </summary>
        <div className="border-t border-gray-800 px-4 pb-4 pt-3">
          {/* La tarjeta mide ~315 px en la rejilla de 2-3 columnas: «Aporta» sale
              sólo si cabe en la tarjeta (container query, no ancho de ventana) y la
              tabla nunca se sale de la tarjeta ni pisa la vecina. */}
          <div className="@container overflow-x-auto">
            <table className="w-full text-left text-xs">
              <caption className="sr-only">{t('themes.page.composition', { name })}</caption>
              <thead className="uppercase text-gray-500">
                <tr>
                  <th className="py-1 pr-2 font-medium" scope="col">{t('themes.page.col.stock')}</th>
                  <th className="px-2 py-1 text-right font-medium" scope="col">{t('themes.page.col.weight')}</th>
                  <th className="px-2 py-1 text-right font-medium" scope="col">{firstLabel}</th>
                  <th className="hidden px-2 py-1 text-right font-medium @sm:table-cell" scope="col">{t('themes.page.col.contributes')}</th>
                  <th className="py-1 pl-2 text-right font-medium" scope="col">{order === 'ytd' ? '1M' : 'YTD'}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const v1 = order === 'ytd' ? row.ytd : row.m1;
                  const v2 = order === 'ytd' ? row.m1 : row.ytd;
                  const weight = constituentWeight(theme, first, v1);
                  const contribution = constituentContribution(theme, first, v1);
                  return (
                    <tr className="border-t border-gray-900" key={row.ticker}>
                      <th className="py-1.5 pr-2 font-semibold" scope="row">
                        <Link className="-my-1 inline-flex min-h-11 min-w-11 items-center justify-center text-teal-300 hover:text-teal-200" href={`/research/${row.ticker}`}>
                          {row.ticker}
                        </Link>
                        {row.reason ? (
                          <span className="mt-0.5 block max-w-[11rem] text-xs font-normal leading-4 text-gray-500">
                            {themeReasonText(row.reason, fmt.locale)}
                          </span>
                        ) : null}
                      </th>
                      <td className="px-2 py-1.5 text-right tabular-nums text-gray-400">
                        {weight === null ? NA : fmt.formatPercent(weight, { fromRatio: false, digits: 1 })}
                      </td>
                      <td className={`px-2 py-1.5 text-right tabular-nums ${TONE_TEXT[themeTone(v1)]}`}>{pct(v1)}</td>
                      <td className={`hidden px-2 py-1.5 text-right tabular-nums @sm:table-cell ${TONE_TEXT[themeTone(contribution)]}`}>
                        {contribution === null ? NA : fmt.formatPercent(contribution, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                      </td>
                      <td className={`pl-2 py-1.5 text-right tabular-nums ${TONE_TEXT[themeTone(v2)]}`}>{pct(v2)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <ThemeFundamentals themeId={theme.id} />
          <Suspense fallback={null}>
            <ThemeFlowSection flowIdsPromise={deferred.flowIds} holdingsPromise={deferred.holdings} themeId={theme.id} />
          </Suspense>
          <ThemeBrainButton question={brainQuestion} />
          <Suspense fallback={null}>
            <ThemeHoldingsSection constituents={theme.constituents} holdingsPromise={deferred.holdings} t={t} />
          </Suspense>
          <Suspense fallback={null}>
            <ThemeBottleneckSection bottlenecksPromise={deferred.bottlenecks} t={t} themeId={theme.id} />
          </Suspense>
        </div>
      </details>
    </li>
  );
}

async function ThemeFlowSection({
  flowIdsPromise,
  holdingsPromise,
  themeId,
}: {
  flowIdsPromise: Promise<MoneyFlowThemeSummary[]>;
  holdingsPromise: Promise<FlowHoldings>;
  themeId: string;
}) {
  const [flowIds, holdings] = await Promise.all([flowIdsPromise, holdingsPromise]);
  if (!flowIds.some((item) => item.id === themeId)) return null;
  // Si el backend declara el flujo pero el detalle no llega, la tarjeta dice
  // N/D con causa; nunca desaparece en silencio ni inventa importes.
  const flow = await getMoneyFlow(themeId);
  return flow ? <ThemeFlow flow={flow} holdings={holdings} /> : <ThemeFlowUnavailable />;
}

async function ThemeHoldingsSection({
  constituents,
  holdingsPromise,
  t,
}: {
  constituents: MarketTheme['constituents'];
  holdingsPromise: Promise<FlowHoldings>;
  t: TranslateFn;
}) {
  const holdings = await holdingsPromise;
  if (holdings.unavailable) return null;
  return <HoldingsLines constituents={constituents} holdings={holdings} t={t} />;
}

async function ThemeBottleneckSection({
  bottlenecksPromise,
  t,
  themeId,
}: {
  bottlenecksPromise: Promise<BottlenecksPayload>;
  t: TranslateFn;
  themeId: string;
}) {
  const bottleneck = THEME_TO_BOTTLENECK[themeId];
  if (!bottleneck) return null;
  const bottlenecks = await bottlenecksPromise;
  const detected = (bottlenecks?.signals ?? []).some(
    (signal) => signal.status === 'detectado' && signal.theme === bottleneck,
  );
  if (!detected) return null;
  return (
    <p className="mt-3 border-t border-gray-800 pt-2 text-xs text-gray-400">
      {t('themes.page.bottleneck')}{' '}
      <Link className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href="/cuellos">
        {bottleneckThemeName(bottleneck, t)}
      </Link>
    </p>
  );
}

function HoldingsLines({
  constituents,
  holdings,
  t,
}: {
  constituents: MarketTheme['constituents'];
  holdings: { portfolio: Set<string>; watchlist: Set<string> };
  t: TranslateFn;
}) {
  const tickers = constituents.map((row) => row.ticker.toUpperCase());
  const held = tickers.filter((ticker) => holdings.portfolio.has(ticker));
  const watched = tickers.filter(
    (ticker) => holdings.watchlist.has(ticker) && !holdings.portfolio.has(ticker),
  );
  if (held.length === 0 && watched.length === 0) return null;
  const line = (label: string, symbols: string[]) => (
    <p className="text-xs text-gray-400">
      {label}:{' '}
      {symbols.map((symbol, index) => (
        <span key={symbol}>
          {index > 0 ? ' · ' : ''}
          <Link className="inline-flex min-h-11 min-w-11 items-center justify-center text-teal-300 hover:text-teal-200" href={`/research/${symbol}`}>
            {symbol}
          </Link>
        </span>
      ))}
    </p>
  );
  return (
    <div className="mt-3 space-y-1 border-t border-gray-800 pt-2">
      {held.length > 0 ? line(t('themes.page.inPortfolio'), held) : null}
      {watched.length > 0 ? line(t('themes.page.inWatchlist'), watched) : null}
    </div>
  );
}


function TemasBodySkeleton() {
  return (
    <>
      <ul aria-hidden="true" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <li className="rounded-xl border border-gray-800 bg-surface-1 p-5" key={i}>
            <Skeleton className="h-5 w-32" />
            <Skeleton className="mt-3 h-8 w-24" />
            <Skeleton className="mt-3 h-4 w-full" />
          </li>
        ))}
      </ul>
      <Skeleton aria-hidden="true" className="h-4 w-2/3" />
    </>
  );
}

type TemasBodyProps = { order: ReturnType<typeof parseThemeOrder>; requestedPage: number };

async function TemasBody({ order, requestedPage }: TemasBodyProps) {
  const [t, fmt] = await Promise.all([getT(), getFormat()]);
  // Todas las peticiones independientes se disparan a la vez. Solo el ranking
  // de temas bloquea las tarjetas; flujos, exposición y cuellos se resuelven
  // en secciones Suspense propias para no volver a sumar sus esperas al LCP.
  const themesPromise = getMarketThemes();
  const bottlenecksPromise = getBottlenecks().catch(() => null);
  const flowIdsPromise = getMoneyFlowThemes();
  const holdingsPromise = getFlowHoldings();
  const deferred = {
    bottlenecks: bottlenecksPromise,
    flowIds: flowIdsPromise,
    holdings: holdingsPromise,
  };
  const retryHref = themePageHref(order, requestedPage);
  let data;
  try {
    data = await themesPromise;
  } catch (error) {
    if (isBackendUnavailableError(error)) return <BackendOffline as="section" feature={t('themes.page.feature')} retryHref={retryHref} />;
    throw error;
  }

  // En frío el backend devuelve refreshing=true y calcula en segundo plano:
  // eso es un estado transitorio, nunca un «sin datos» definitivo.
  if (data.refreshing === true && data.themes.length === 0) {
    return <MarketThemesRefreshing />;
  }

  const window1m = m1Window(data);
  // Frescura real del cálculo: intradía puede ser una foto de hace casi una
  // hora (TTL de caché) y stale la última versión; la hora lo declara.
  const generatedAt = data.generated_at && !Number.isNaN(Date.parse(data.generated_at))
    ? data.generated_at
    : null;
  const sortedThemes = sortThemes(data.themes, order);
  const { items: themes, page, pages } = paginateThemes(sortedThemes, requestedPage);


  return (
    <>
    {themes.length === 0 ? (
        <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
          <h2 className="font-semibold text-gray-100">{t('themes.page.noMarketData')}</h2>
          {/* Reintentar vuelve a pedir el documento, también cuando la URL no cambia. */}
          <a className="mt-2 inline-flex min-h-11 items-center font-medium text-teal-300 underline hover:text-teal-200" href={retryHref}>
            {t('themes.page.retry')}
          </a>
        </section>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {themes.map((theme) => (
            <ThemeCard
              deferred={deferred}
              key={theme.id}
              order={order}
              theme={theme}
              t={t}
              fmt={fmt}
            />
          ))}
        </ul>
      )}

      {pages > 1 ? (
        <nav aria-label={t('themes.page.pagerAria')} className="flex items-center justify-between gap-2">
          {page > 1 ? (
            <Link className="inline-flex min-h-11 items-center rounded-lg px-4 text-sm font-medium text-teal-300 hover:bg-gray-800" href={themePageHref(order, page - 1)} rel="prev">
              {t('themes.page.prev')}
            </Link>
          ) : (
            <span aria-disabled="true" className="inline-flex min-h-11 items-center px-4 text-sm text-gray-500">{t('themes.page.prev')}</span>
          )}
          <p aria-current="page" className="text-sm tabular-nums text-gray-400">{t('themes.page.page', { page, total: pages })}</p>
          {page < pages ? (
            <Link className="inline-flex min-h-11 items-center rounded-lg px-4 text-sm font-medium text-teal-300 hover:bg-gray-800" href={themePageHref(order, page + 1)} rel="next">
              {t('themes.page.next')}
            </Link>
          ) : (
            <span aria-disabled="true" className="inline-flex min-h-11 items-center px-4 text-sm text-gray-500">{t('themes.page.next')}</span>
          )}
        </nav>
      ) : null}

      {/* El proveedor no se pinta: es una etiqueta de fuente y la fuente ya
          viaja en la API. Se conservan la frescura del dato, el metodo y los
          avisos de calidad (parcial / recalculando). */}
      <footer className="border-t border-gray-800 pt-3 text-xs text-gray-500">
        <p>
          {data.as_of
            ? `${t(data.intraday ? 'themes.page.intraday' : 'themes.page.close', { date: fmt.formatMarketDate(data.as_of) })} · ${themeMethodText(data.method, t)}`
            : `${t('themes.page.noDate')} · ${themeMethodText(data.method, t)}`}
          {window1m
            ? window1m.earliest < window1m.latest
              ? ` · ${t('themes.page.m1WindowRange', { earliest: fmt.formatMarketDate(window1m.earliest), latest: fmt.formatMarketDate(window1m.latest), to: fmt.formatMarketDate(window1m.to) })}`
              : ` · ${t('themes.page.m1Window', { from: fmt.formatMarketDate(window1m.from), to: fmt.formatMarketDate(window1m.to) })}`
            : ''}
          {generatedAt ? ` · ${t('themes.page.generatedAt', { when: fmt.formatUserDateTime(generatedAt) })}` : ''}
          {data.status === 'parcial' ? t('themes.page.partial') : ''}
          {data.stale ? t('themes.page.stale') : ''}
        </p>
        <details className="mt-2">
          <summary className="inline-flex min-h-11 cursor-pointer items-center font-semibold text-gray-400">{t('themes.page.methodology')}</summary>
          <ul className="list-disc space-y-1 pl-5 leading-5">
            <li>{t('themes.page.method.basket')}</li>
            <li>{t('themes.page.method.fixed')}</li>
            <li>{t('themes.page.method.threshold')}</li>
            <li>{t('themes.page.method.window')}</li>
            <li>{t('themes.page.method.labels')}</li>
            <li>{t('themes.page.method.contributes')}</li>
          </ul>
        </details>
      </footer>
    </>
  );
}
export default async function TemasPage({ searchParams }: PageProps) {

  const query = await searchParams;
  const order = parseThemeOrder(query.orden);
  const requestedPage = parseThemePage(query.pagina);
  const t = await getT();

  // La cabecera pinta en el primer chunk; los datos llegan por streaming
  // (antes el primer byte útil esperaba a temas + cuellos + flujos: LCP
  // medido 7,3 s en prod a 390px, 31-oct-2026).
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold text-gray-100">{t('themes.page.title')}</h1>
        <ThemeOrderToggle order={order} />
      </header>
      <PlainSummary>{t('nav.descriptionsPlain.temas')}</PlainSummary>
      {/* key por orden/página: sin ella, al pulsar 1M React conservaba la
          lista YTD en pantalla mientras el servidor recalculaba y el clic
          parecía muerto (auditoría 15-dic-2026). Con key, el esqueleto
          sustituye a la lista anterior hasta que llega el orden pedido. */}
      <Suspense key={`${order}-${requestedPage}`} fallback={<TemasBodySkeleton />}>
        <TemasBody order={order} requestedPage={requestedPage} />
      </Suspense>
    </main>
  );
}

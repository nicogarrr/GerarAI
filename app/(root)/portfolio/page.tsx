import { Suspense } from 'react';
import PortfolioXray from '@/components/portfolio/PortfolioXray';
import PortfolioValuationSummaryGrid from '@/components/portfolio/PortfolioValuationSummaryGrid';
import type { Metadata } from 'next';
import type { Locale } from '@/lib/i18n/locale';
import { headers } from 'next/headers';
import { createSsrTimer, MW_START_HEADER, type SsrTimer } from '@/lib/home/ssr-timing';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import { getLocale, getT } from '@/lib/i18n/server';
import { parseHistoryKind, HISTORY_PAGE_SIZE } from '@/components/portfolio/portfolio-history';
import { getPortfolioHistory } from '@/lib/actions/portfolio-history.actions';
import { getPortfolioSummary, getPortfolioScores, getPortfolioForecast, getPortfolioTearsheetStrict, getPortfolioDividendProjection, getPortfolioMoves, getPortfolioWealth, getPortfolioXray } from '@/lib/actions/portfolio.actions';
import PortfolioTabs from '@/components/portfolio/PortfolioTabs';
import { HubChildren } from '@/components/layout/HubChildren';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import BackendOffline from '@/components/system/BackendOffline';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { isAuthError } from '@/lib/types/errors';
import { sectionErrorKey } from '@/lib/section-error';
import { backendMessage } from '@/lib/research/backend-error-es';
import { normalizePortfolioTab } from '@/lib/portfolio/tab';

// Forzar renderizado dinámico
export const dynamic = 'force-dynamic';
export const revalidate = 0;
// Server Actions on this page must outlive the 55s chat fetch budget.
export const maxDuration = 60;

export async function generateMetadata(): Promise<Metadata> {
  const ti = await getT();
  return {
    title: ti('portfolio.page.metaTitle'),
    description: ti('portfolio.page.metaDescription'),
  };
}

type PortfolioPageProps = { searchParams: Promise<{ tab?: string; historyOffset?: string; transactionOffset?: string; kind?: string; type?: string }> };

export default async function PortfolioPage(props: PortfolioPageProps) {
  // Solo observabilidad (lib/home/ssr-timing.ts): tiempo de la pagina hasta que
  // devuelve su arbol, con la fase del summary (la unica lectura que se espera).
  // Lo que hace streaming dentro de <Suspense> no cuenta. Nunca rompe la pagina.
  const ssr = createSsrTimer();
  try {
    return await PortfolioPageContent(props, ssr);
  } finally {
    try {
      const line = ssr.line('/portfolio', (await headers()).get(MW_START_HEADER), { scope: 'page' });
      if (line) console.info(line);
    } catch {
      // La observabilidad nunca rompe la cartera.
    }
  }
}

async function PortfolioPageContent({ searchParams }: PortfolioPageProps, ssr: SsrTimer) {
  const ti = await getT();
  const locale = await getLocale();
  const query = await searchParams;
  const activeTab = normalizePortfolioTab(query.tab);
  // Historial único: el filtro y la página viven en la URL y los aplica el
  // servidor. `type`/`transactionOffset` son los parámetros viejos de
  // Movimientos; se aceptan para que un enlace guardado no se rompa.
  const historyKind = parseHistoryKind(query);
  const rawOffset = query.historyOffset ?? query.transactionOffset;
  const offset = Number.isSafeInteger(Number(rawOffset)) && Number(rawOffset) >= 0 ? Number(rawOffset) : 0;
  let userId: string;

  try {
    userId = (await requireAuthenticatedUser()).id;
  } catch {
    return redirectToSignIn();
  }

  let summary: Awaited<ReturnType<typeof getPortfolioSummary>> | null = null;
  let tolerant: {
    history?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioHistory>>; error: string | null }>;
    scores?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioScores>>; error: string | null }>;
    tearsheet?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioTearsheetStrict>>; error: string | null }>;
    forecast?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioForecast>> | null; error: string | null }>;
    dividends?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioDividendProjection>> | null; error: string | null }>;
    moves?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioMoves>> | null; error: string | null }>;
    wealth?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioWealth>> | null; error: string | null }>;
    xray?: Promise<{ value: Awaited<ReturnType<typeof getPortfolioXray>> | null; error: string | null }>;
    partialMessage: Promise<string | null>;
  } | null = null;
  try {
    // Cada lectura va con su propio catch para que un fallo no oculte el
    // resto de la cartera. Summary es la única lectura esencial y la única
    // que se espera aquí. Solo se lanzan las lecturas de la pestaña activa;
    // las pestañas inactivas se cargan bajo demanda vía /api/portfolio/tab.
    const summaryPromise = getPortfolioSummary(userId).then((value) => ({ value, error: null as string | null, cause: null as unknown })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadSummaryFailed'), cause: error as unknown }));
    const needsScores = activeTab === 'resumen' || activeTab === 'factores';
    const needsTearsheet = activeTab === 'resumen' || activeTab === 'historial';
    const needsXray = activeTab === 'resumen';
    const needsHistory = activeTab === 'movimientos';
    const needsMoves = activeTab === 'movimientos';
    const needsForecast = activeTab === 'prevision';
    const needsDividends = activeTab === 'dividendos';
    const needsWealth = activeTab === 'patrimonio';

    const scoresPromise = needsScores
      ? getPortfolioScores(userId).then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: { quality: null, growth: null, value: null, dividend: null, cagr3y: null }, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadScoresFailed') }))
      : undefined;
    const tearsheetPromise = needsTearsheet
      ? getPortfolioTearsheetStrict(userId).then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadTearsheetFailed') }))
      : undefined;
    const xrayPromise = needsXray
      ? getPortfolioXray().then((value) => ({ value, error: null as string | null })).catch(() => ({ value: null, error: null as string | null }))
      : undefined;
    const historyPromise = needsHistory
      ? getPortfolioHistory(userId, historyKind, offset, HISTORY_PAGE_SIZE).then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: { items: [], total: 0, hasMore: false, nextOffset: null, kind: historyKind, offset, limit: HISTORY_PAGE_SIZE } as Awaited<ReturnType<typeof getPortfolioHistory>>, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadTransactionsFailed') }))
      : undefined;
    const movesPromise = needsMoves
      ? getPortfolioMoves().then((value) => ({ value, error: null as string | null })).catch(() => ({ value: null, error: ti('portfolio.page.loadMovesFailed') }))
      : undefined;
    const forecastPromise = needsForecast
      ? getPortfolioForecast().then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadForecastFailed') }))
      : undefined;
    const dividendsPromise = needsDividends
      ? getPortfolioDividendProjection().then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadDividendsFailed') }))
      : undefined;
    const wealthPromise = needsWealth
      ? getPortfolioWealth().then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.wealth.loadError') }))
      : undefined;

    // El aviso de lectura parcial solo espera a las lecturas realmente lanzadas
    // para la pestaña activa (evita esperar history en resumen).
    const activeChecks: Promise<{ error: string | null }>[] = [];
    if (historyPromise) activeChecks.push(historyPromise);
    if (scoresPromise) activeChecks.push(scoresPromise);
    if (tearsheetPromise) activeChecks.push(tearsheetPromise);
    const partialMessagePromise = activeChecks.length > 0
      ? Promise.all(activeChecks).then((results) => {
          const secondaryErrors = results
            .map((result) => result.error)
            .filter((error): error is string => Boolean(error));
          return secondaryErrors.length ? ti('portfolio.page.partialPrefix', { errors: [...new Set(secondaryErrors.map((error) => ti(sectionErrorKey(new Error(error)))))].join(' · ') }) : null;
        })
      : Promise.resolve(null);
    const summaryResult = await ssr.measure('summary', () => summaryPromise);
    if (!summaryResult.value) {
      if (isAuthError(summaryResult.cause)) return redirectToSignIn();
      console.error('[portfolio] summary failed, rendering retry notice', summaryResult.cause);
    } else {
      summary = summaryResult.value;
      tolerant = {
        history: historyPromise,
        scores: scoresPromise,
        tearsheet: tearsheetPromise,
        forecast: forecastPromise,
        dividends: dividendsPromise,
        moves: movesPromise,
        wealth: wealthPromise,
        xray: xrayPromise,
        partialMessage: partialMessagePromise,
      };
    }
  } catch (error) {
    if (!isBackendUnavailableError(error)) throw error;
  }
  // El JSX se construye FUERA del try/catch (react-hooks/error-boundaries):
  // sin resumen —backend caído o lectura esencial fallida— se pinta el aviso
  // con Reintentar.
  if (!summary || !tolerant) {
    return <BackendOffline feature={ti('portfolio.page.featureName')} retryHref="/portfolio" />;
  }

  return (
    <>
    <PortfolioTabs
      summary={summary}
      history={tolerant.history}
      scores={tolerant.scores}
      tearsheet={tolerant.tearsheet}
      forecast={tolerant.forecast}
      dividends={tolerant.dividends}
      moves={tolerant.moves}
      wealth={tolerant.wealth}
      xrayPanel={tolerant.xray ? <Suspense fallback={null}><PortfolioXraySlot locale={locale} promise={tolerant.xray} /></Suspense> : undefined}
      userId={userId}
      partialMessage={tolerant.partialMessage}
      hubIndex={<HubChildren hubHref="/portfolio" compact />}
    />
    <PortfolioValuationSummaryGrid quotes={summary.holdings.map(h => ({ symbol: h.symbol, price: h.currentPrice, currency: h.nativeCurrency, quantity: h.quantity, priceAsOf: h.asOf ?? null }))} />
    </>
  );
}

// Mantiene la lectura tolerante, pero el resumen y sus etiquetas se pintan
// en el servidor. Solo el InfoTip interno necesita código cliente.
async function PortfolioXraySlot({ locale, promise }: {
  locale: Locale;
  promise: Promise<{ value: Awaited<ReturnType<typeof getPortfolioXray>> | null }>;
}) {
  return <PortfolioXray locale={locale} xray={(await promise).value} />;
}

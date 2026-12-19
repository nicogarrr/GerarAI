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

type PortfolioPageProps = { searchParams: Promise<{ historyOffset?: string; transactionOffset?: string; kind?: string; type?: string }> };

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
    history: Promise<{ value: Awaited<ReturnType<typeof getPortfolioHistory>>; error: string | null }>;
    scores: Promise<{ value: Awaited<ReturnType<typeof getPortfolioScores>>; error: string | null }>;
    tearsheet: Promise<{ value: Awaited<ReturnType<typeof getPortfolioTearsheetStrict>>; error: string | null }>;
    forecast: Promise<{ value: Awaited<ReturnType<typeof getPortfolioForecast>> | null; error: string | null }>;
    dividends: Promise<{ value: Awaited<ReturnType<typeof getPortfolioDividendProjection>> | null; error: string | null }>;
    moves: Promise<{ value: Awaited<ReturnType<typeof getPortfolioMoves>> | null; error: string | null }>;
    wealth: Promise<{ value: Awaited<ReturnType<typeof getPortfolioWealth>> | null; error: string | null }>;
    xray: Promise<{ value: Awaited<ReturnType<typeof getPortfolioXray>> | null; error: string | null }>;
    partialMessage: Promise<string | null>;
  } | null = null;
  try {
    // Cada lectura va con su propio catch para que un fallo no oculte el
    // resto de la cartera. Summary es la única lectura esencial y la única
    // que se espera aquí: las demás viajan como promesas y cada panel las
    // desenvuelve con use() dentro de su <Suspense>, así un módulo lento
    // retrasa solo su panel y no el primer pintado (medido en prod
    // 17-nov-2026: TTFB 0,3 s pero primer contenido a los 9,6 s cuando la
    // página esperaba a todas a la vez).
    const summaryPromise = getPortfolioSummary(userId).then((value) => ({ value, error: null as string | null, cause: null as unknown })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadSummaryFailed'), cause: error as unknown }));
    // Prioridad de la primera pantalla: resumen + lecturas de la pestaña
    // Resumen (factores/gráfico, tearsheet, rayos X) salen ya; las de las
    // pestañas inactivas (historial, previsión, dividendos, movimientos,
    // patrimonio) esperan a que el resumen resuelva en vez de competir con
    // él y con el gráfico por el backend (9 lecturas a la vez). El documento
    // ya espera solo al resumen, así que al devolverlo esas lecturas acaban
    // de salir y cada panel sigue desenvoviendo la suya en su <Suspense>.
    // Si el resumen falla, la página degrada al aviso y no se lanzan.
    const afterSummary = <T,>(load: () => Promise<{ value: T; error: string | null }>, skipped: T) =>
      summaryPromise.then((result) => (result.value ? load() : { value: skipped, error: null as string | null }));
    const historyPromise = afterSummary(() => getPortfolioHistory(userId, historyKind, offset, HISTORY_PAGE_SIZE).then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: { items: [], total: 0, hasMore: false, nextOffset: null, kind: historyKind, offset, limit: HISTORY_PAGE_SIZE } as Awaited<ReturnType<typeof getPortfolioHistory>>, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadTransactionsFailed') })), { items: [], total: 0, hasMore: false, nextOffset: null, kind: historyKind, offset, limit: HISTORY_PAGE_SIZE } as Awaited<ReturnType<typeof getPortfolioHistory>>);
    // Un fallo al pedir los factores no son cinco ceros: son cinco fatores
    // desconocidos, y la UI los pinta como "no disponible" en vez de
    // "0,00", que es lo que se veia cuando el backend no respondia.
    const scoresPromise = getPortfolioScores(userId).then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: { quality: null, growth: null, value: null, dividend: null, cagr3y: null }, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadScoresFailed') }));
    // Estricta a propósito: un fallo del backend llega como error visible;
    // el «sin historial» es una respuesta 200 con métricas null, no un throw.
    const tearsheetPromise = getPortfolioTearsheetStrict(userId).then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadTearsheetFailed') }));
    // La previsión es lectura tolerante: un fallo deja la pestaña con aviso, nunca rompe la página.
    const forecastPromise = afterSummary(() => getPortfolioForecast().then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadForecastFailed') })), null);
    // La proyección de dividendos también es lectura tolerante: un fallo
    // deja la pestaña con aviso, nunca rompe la página.
    const dividendsPromise = afterSummary(() => getPortfolioDividendProjection().then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.page.loadDividendsFailed') })), null);
    // El digest de movimientos es lectura tolerante: un fallo deja su bloque
    // con aviso, nunca rompe la página ni el historial.
    const movesPromise = afterSummary(() => getPortfolioMoves().then((value) => ({ value, error: null as string | null })).catch(() => ({ value: null, error: ti('portfolio.page.loadMovesFailed') })), null);
    const xrayPromise = getPortfolioXray().then((value) => ({ value, error: null as string | null })).catch(() => ({ value: null, error: null as string | null }));
    const wealthPromise = afterSummary(() => getPortfolioWealth().then((value) => ({ value, error: null as string | null })).catch((error) => ({ value: null, error: error instanceof Error ? backendMessage(error.message, locale) : ti('portfolio.wealth.loadError') })), null);
    // El aviso de lectura parcial también se calcula sin bloquear: aparece
    // solo cuando alguna lectura tolerante ha fallado.
    const partialMessagePromise = Promise.all([historyPromise, scoresPromise, tearsheetPromise]).then(([historyResult, scoresResult, tearsheetResult]) => {
      const secondaryErrors = [historyResult.error, scoresResult.error, tearsheetResult.error]
        .filter((error): error is string => Boolean(error));
      return secondaryErrors.length ? ti('portfolio.page.partialPrefix', { errors: [...new Set(secondaryErrors.map((error) => ti(sectionErrorKey(new Error(error)))))].join(' · ') }) : null;
    });
    const summaryResult = await ssr.measure('summary', () => summaryPromise);
    if (!summaryResult.value) {
      // Antes se reconstruia un Error plano desde el mensaje: perdia code y
      // statusCode, nada se reconocia como "no disponible" y cualquier fallo
      // del resumen (429 tras el reintento, 5xx en arranque en frio) acababa
      // en HTTP 500. Un fallo de sesion vuelve al login; el resto degrada a
      // aviso con Reintentar.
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
      xrayPanel={<Suspense fallback={null}><PortfolioXraySlot locale={locale} promise={tolerant.xray} /></Suspense>}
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

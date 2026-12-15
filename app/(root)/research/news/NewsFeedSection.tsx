import Link from 'next/link';
import { RefreshCcw } from 'lucide-react';

import BackendOffline from '@/components/system/BackendOffline';
import { Button } from '@/components/ui/button';
import { NewsEventsFlow } from '@/components/research/NewsEventsFlow';
import { getResearchNews } from '@/lib/actions/research.actions';
import { getTickerContext } from '@/lib/actions/ticker-context.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getT } from '@/lib/i18n/server';
import { dedupeNewsEvents, sortNewsChronological } from '@/lib/news-display';
import { NEWS_PAGE_SIZE } from '@/lib/news-paging';

// Extraído de page.tsx (8-nov-2026): Next solo admite los exports propios de
// página en page.tsx; el componente vive aquí para poder probarlo directo.
export async function NewsFeedSection({ lane, ticker, page, tickerContextPromise }: {
  lane: 'macro' | 'empresa' | 'para-ti' | 'gobierno' | null;
  ticker: string | null;
  page: number;
  tickerContextPromise: ReturnType<typeof getTickerContext>;
}) {
  const t = await getT();
  const retryParams = new URLSearchParams();
  // Sin carril = «Todas» explícita: el defecto de la página es «Para ti» y
  // un reintento no debe cambiar de carril en silencio.
  retryParams.set('lane', lane ?? 'todas');
  if (ticker) retryParams.set('ticker', ticker);
  if (page > 1) retryParams.set('pagina', String(page));
  const retryQuery = retryParams.toString();
  const retryHref = retryQuery ? `/research/news?${retryQuery}` : '/research/news';

  // Carril «Para ti»: solo empresas de la cartera y la watchlist del usuario
  // (relevancia por contexto; el backend recibe los tickers explícitos). En el
  // resto de carriles el contexto se resuelve en paralelo con el feed.
  // El contexto puede fallar antes de que llegue la lista o no consumirse
  // (noticias sin ticker). La promesa original sigue propagando su error
  // a los consumidores; nunca lo convertimos en una lista vacía.
  void tickerContextPromise.catch(() => undefined);
  let personalContext: Awaited<typeof tickerContextPromise> | undefined;
  let paraTiTickers: string[] = [];
  let contextWarning: 'partial' | 'total' | null = null;
  let failedSource: 'portfolio' | 'watchlist' | null = null;
  if (lane === 'para-ti') {
    personalContext = await tickerContextPromise;
    const { availability } = personalContext;
    if (!availability.portfolio && !availability.watchlist) {
      contextWarning = 'total';
    } else if (!availability.portfolio || !availability.watchlist) {
      contextWarning = 'partial';
      failedSource = availability.portfolio ? 'watchlist' : 'portfolio';
    }
    paraTiTickers = [...new Set([...personalContext.portfolioTickers, ...personalContext.watchlistTickers])];
  }
  // Fallo total del contexto: no hay forma honesta de elegir «Para ti»; error
  // con reintento, NUNCA el estado vacío normal (que afirmaría «no sigues
  // ninguna empresa»). Fallo parcial con cero tickers disponibles: igualmente
  // no se puede afirmar el vacío — aviso + reintento sin feed.
  if (contextWarning === 'total' || (contextWarning === 'partial' && paraTiTickers.length === 0)) {
    const sourceKey = failedSource === 'portfolio' ? 'research.newsContextSourcePortfolio' : 'research.newsContextSourceWatchlist';
    const title = contextWarning === 'total'
      ? t('research.newsContextErrorTitle')
      : t('research.newsContextPartialErrorTitle', { source: t(sourceKey) });
    const body = contextWarning === 'total'
      ? t('research.newsContextErrorBody')
      : t('research.newsContextPartialErrorBody', { source: t(sourceKey) });
    return (
      <section className="mx-auto flex w-full max-w-2xl flex-col items-center gap-4 px-4 py-16 text-center">
        <h2 className="text-xl font-bold text-gray-100">{title}</h2>
        <p className="max-w-md text-sm leading-6 text-gray-400">{body}</p>
        <Button asChild className="min-h-[44px] px-6">
          <Link href={retryHref}>
            <RefreshCcw aria-hidden="true" className="h-4 w-4" />
            {t('common.actions.retry')}
          </Link>
        </Button>
      </section>
    );
  }
  // Sin empresas en cartera ni watchlist (ambas lecturas OK) no hay nada que
  // filtrar: estado vacío sin llamar al backend (NO FAV auditoría PR #1753).
  // Solo la caída reconocida del backend (red o 5xx) degrada a BackendOffline;
  // auth, 4xx y errores de programación siguen al error boundary de la ruta.
  let fetched: Awaited<ReturnType<typeof getResearchNews>>;
  try {
    fetched =
      lane === 'para-ti' && paraTiTickers.length === 0
        ? []
        : await getResearchNews(
            lane,
            (page - 1) * NEWS_PAGE_SIZE,
            NEWS_PAGE_SIZE + 1,
            ticker,
            paraTiTickers,
          );
  } catch (error) {
    if (isBackendUnavailableError(error)) {
      return <BackendOffline feature={t('research.newsFeature')} retryHref={retryHref} />;
    }
    throw error;
  }
  const hasMore = fetched.length > NEWS_PAGE_SIZE;
  // Cronológico estricto en pantalla (14, 29, 37… min ya no): se ordena
  // la página por fecha antes de agrupar, así el representante de cada
  // historia es su copia más reciente y el «hace X min» solo baja.
  const events = dedupeNewsEvents(sortNewsChronological(fetched.slice(0, NEWS_PAGE_SIZE)));


  return (
    <>
      {contextWarning === 'partial' && failedSource !== null ? (
        <div role="status" className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-gray-700/60 bg-gray-800/40 px-3 py-2 text-sm text-gray-300">
          <span className="min-w-0 flex-1">
            {t('research.newsContextPartial', { source: t(failedSource === 'portfolio' ? 'research.newsContextSourcePortfolio' : 'research.newsContextSourceWatchlist') })}
          </span>
          <Link href={retryHref} className="inline-flex min-h-[44px] shrink-0 items-center gap-1 underline underline-offset-2">
            <RefreshCcw aria-hidden="true" className="h-3.5 w-3.5" />
            {t('common.actions.retry')}
          </Link>
        </div>
      ) : null}
      <NewsEventsFlow
        events={events}
        hasMore={hasMore}
        key={`${lane ?? 'todas'}-${ticker ?? 'todos'}-${page}`}
        lane={lane}
        page={page}
        ticker={ticker}
        portfolioTickers={personalContext?.portfolioTickers ?? []}
        watchlistTickers={personalContext?.watchlistTickers ?? []}
        pendingContext={lane === 'para-ti' ? undefined : tickerContextPromise}
      />
    </>
  );
}

import type { Metadata } from 'next';
import { Suspense } from 'react';
import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import { DegradedState, TimedFallback } from '@/components/ui/degraded-state';
import { PlainSummary } from '@/components/ui/experience-mode';

import { RecommendationsHistoryPanel } from '@/components/research/RecommendationsHistoryPanel';
import { RecommendationsRanking, type RecommendationOrigin } from '@/components/research/RecommendationsRanking';
import { RecommendationsCacheWriter } from '@/components/research/RecommendationsCacheWriter';
import { RecommendationsCachedView } from '@/components/research/RecommendationsCachedView';
import { RecommendationsPendingRetry } from '@/components/research/RecommendationsPendingRetry';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getRecommendations, getRecommendationsHistory } from '@/lib/actions/recommendations.actions';
import { getTickerContext } from '@/lib/actions/ticker-context.actions';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import {
  RECOMMENDATIONS_HISTORY_DEADLINE_MS,
  RECOMMENDATIONS_PAGE_TIMEOUT_MS,
  RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS,
  RECOMMENDATIONS_SERVER_DEADLINE_MS,
  dedupeRankingItems,
  effectiveVerdict,
  rankingItem,
  recommendationFunnel,
  withRecommendationsDeadline,
} from '@/lib/research/recommendations';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('recommendations.page.title', 'recommendations.page.description');
}

type Translator = Awaited<ReturnType<typeof getT>>;

/**
 * Ranking de recomendaciones del cerebro (UX-4 + hueco P0 nº 4 de la
 * auditoría 3): qué estudiar hoy, con veredicto + puntuación + confianza
 * como cobertura de datos + hueco principal por ticker, sobre la cartera y
 * la watchlist del usuario, vía la API por lotes que ya existía.
 *
 * Primera carga (auditoría 4f): el shell (título, explicación e histórico)
 * pinta de inmediato y el ranking llega por streaming en su propio
 * Suspense. Antes la página entera esperaba al universo + el lote tras el
 * esqueleto de ruta, cuyo plazo (30 s, solo el lote) vencía antes que la
 * lectura completa (universo en frío hasta ~17 s + lote 30 s): error
 * declarado mientras seguía trabajando, o esqueleto percibido como eterno.
 * Ahora el esqueleto del ranking tiene el plazo completo de la página
 * (RECOMMENDATIONS_PAGE_TIMEOUT_MS) y al vencer ofrece reintento.
 * Solo lectura: no persiste nada ni ejecuta órdenes.
 */
export default async function RecomendacionesPage() {
  const t = await getT();
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
      <h1 className="flex items-center gap-1 text-xl font-semibold text-gray-50">{t('recommendations.page.title')}<InfoTip label={t('recommendations.page.title')}>
        <p>{t('recommendations.page.description')}</p>
        <p>{t('recommendations.page.propicksNote')}{' '}<Link href="/propicks" className="font-medium text-sky-300 hover:underline">{t('nav.items.propicks')}</Link></p>
        <p>{t('recommendations.page.disclaimer')}</p>
      </InfoTip></h1>
      <div className="mt-3">
        <PlainSummary>{t('nav.descriptionsPlain.recomendaciones')}</PlainSummary>
      </div>
      <Suspense fallback={<RankingSkeleton t={t} />}>
        <RankingStream t={t} />
      </Suspense>
      <Suspense fallback={null}>
        <HistoryPanelStream />
      </Suspense>
    </main>
  );
}

function RankingSkeleton({ t }: { t: Translator }) {
  return (
    <TimedFallback
      description={t('ui.system.timedOutBody', { seconds: RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS })}
      retryLabel={t('common.actions.retry')}
      timeoutMs={RECOMMENDATIONS_PAGE_TIMEOUT_MS}
      skeleton={
        <div aria-busy="true" data-testid="recommendations-loading">
          <p className="mt-2 text-sm text-gray-400">
            {t('recommendations.page.loading', { seconds: RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS })}
          </p>
          <div className="mt-4 space-y-3">
            {[0, 1, 2].map((i) => (
              <div key={i} className="rounded-lg border border-gray-800 bg-gray-900/60 p-4">
                <div className="h-5 w-24 animate-pulse rounded bg-gray-800" />
                <div className="mt-2 h-4 w-full animate-pulse rounded bg-gray-800" />
                <div className="mt-2 h-4 w-3/4 animate-pulse rounded bg-gray-800" />
                <div className="mt-3 h-2 w-full animate-pulse rounded-full bg-gray-800" />
              </div>
            ))}
          </div>
        </div>
      }
      title={t('ui.system.timedOutTitle')}
    />
  );
}

async function RankingStream({ t }: { t: Translator }) {
  // Clave de la copia guardada (por usuario). La sesión ya la resolvió el
  // layout (React cache), así que no añade lecturas; si aun así falla, sin
  // copia y con el error honesto de siempre, nunca una pantalla en blanco.
  const userId = await requireAuthenticatedUser().then(
    (user) => user.id,
    () => null,
  );
  // Plazo duro del servidor: si el universo o el lote se cuelgan (motor
  // caído, lecturas paginadas sin fin), el Suspense se sustituye por el
  // error visible con reintento aunque el temporizador cliente del
  // esqueleto no llegue a hidratar. Nada de esqueleto infinito hasta
  // recargar a mano.
  const outcome = await withRecommendationsDeadline(
    () => RankingContent({ t, userId }),
    RECOMMENDATIONS_SERVER_DEADLINE_MS,
  );
  if (outcome.status !== 'ok') {
    if (outcome.status === 'error') console.error('RankingStream error:', outcome.error);
    // Motor caído o plazo vencido: el ranking guardado con su fecha antes
    // que el error a secas; sin copia, el DegradedState de siempre. Ambos
    // con reintento manual y automático con espera creciente.
    return (
      <RecommendationsCachedView
        userId={userId}
        fallback={
          <div className="mt-4" data-testid="recommendations-unavailable">
            <DegradedState
              description={t('recommendations.page.unavailableHint')}
              retryLabel={t('common.actions.retry')}
              title={t('recommendations.page.unavailable')}
            />
          </div>
        }
      />
    );
  }
  return outcome.value;
}

async function RankingContent({ t, userId }: { t: Translator; userId: string | null }) {
  const ctx = await getTickerContext();
  // La API por lotes admite 60 tickers como máximo: si el universo es mayor
  // se recorta aquí y se dice en pantalla. Es un aviso distinto del de
  // fuentes caídas (universeIncomplete): uno es un tope de la consulta, el
  // otro un fallo de lectura.
  // Universo normalizado y sin duplicados: «aapl» en cartera y «AAPL» en
  // watchlist es una empresa, no dos consultadas ni dos filas.
  const normalize = (list: string[]) =>
    [...new Set(list.map((ticker) => ticker.trim().toUpperCase()).filter(Boolean))];
  const portfolioTickers = normalize(ctx.portfolioTickers);
  const watchlistTickers = normalize(ctx.watchlistTickers);
  const universe = [...new Set([...portfolioTickers, ...watchlistTickers])];
  const tickers = universe.slice(0, 60);
  const truncatedOut = universe.length - tickers.length;
  const batch = await getRecommendations(tickers);
  const requested = new Set(tickers);
  const rankedItems = dedupeRankingItems(
    Object.values(batch.items)
      .map(rankingItem)
      .filter((item) => requested.has(item.ticker.trim().toUpperCase()))
      .map((item) => ({ ...item, ticker: item.ticker.trim().toUpperCase() })),
  );
  const items = rankedItems;
  // Ausentes recalculados contra lo devuelto: ni duplicados ni una
  // empresa a la vez en el ranking y en «sin recomendación».
  const returned = new Set(rankedItems.map((item) => item.ticker));
  const missing = tickers.filter((ticker) => !returned.has(ticker));
  const origins: Record<string, RecommendationOrigin> = {};
  for (const ticker of tickers) {
    const inPortfolio = portfolioTickers.includes(ticker);
    const inWatchlist = watchlistTickers.includes(ticker);
    origins[ticker] = inPortfolio && inWatchlist ? 'both' : inPortfolio ? 'portfolio' : 'watchlist';
  }
  // Conteos con el veredicto coherente (puerta + puntuación decisoria),
  // no el crudo de una respuesta antigua: resumen, embudo y fila cuentan
  // lo mismo.
  const counts = {
    estudiar: rankedItems.filter((r) => effectiveVerdict(r) === 'estudiar').length,
    vigilar: rankedItems.filter((r) => effectiveVerdict(r) === 'vigilar').length,
    no_prioritaria: rankedItems.filter((r) => effectiveVerdict(r) === 'no_prioritaria').length,
    sin_base: rankedItems.filter((r) => effectiveVerdict(r) === 'sin_base').length,
  };
  const incompleteSources = [
    ...(ctx.availability.portfolio ? [] : [t('recommendations.page.sourcePortfolio')]),
    ...(ctx.availability.watchlist ? [] : [t('recommendations.page.sourceWatchlist')]),
  ];
  // Conteos del universo para explicar cualquier cero (sin empresas, sin
  // respuesta o sin «estudiar») sin que el usuario tenga que adivinar qué
  // filtro lo dejó fuera.
  const universeCounts = t('recommendations.page.universeCounts', {
    portfolio: portfolioTickers.length,
    watchlist: watchlistTickers.length,
    universe: universe.length,
    requested: tickers.length,
    returned: items.length,
    missing: missing.length,
  });
  const funnel = recommendationFunnel(rankedItems);
  return (
    <>
      {incompleteSources.length > 0 ? (
        <p role="status" className="mt-2 text-sm text-gray-300">
          {t('recommendations.page.universeIncomplete')}: {incompleteSources.join(' / ')}
        </p>
      ) : null}
      {truncatedOut > 0 ? (
        <p role="status" className="mt-2 text-sm text-gray-300" data-testid="recommendations-truncated">
          {t('recommendations.page.universeTruncated', { shown: tickers.length, total: universe.length })}
        </p>
      ) : null}
      {batch.pending && items.length === 0 ? (
        // Frío sin parcial todavía: el motor calcula en fondo y responde
        // al instante. Copia guardada fechada si la hay; si no, aviso de
        // «preparando» con reintento automático corto, nunca «el motor no
        // responde» en la primera pasada ni esqueleto de 50 s.
        <RecommendationsCachedView
          userId={userId}
          fallback={
            <div className="mt-4" data-testid="recommendations-preparing">
              <DegradedState
                description={`${t('recommendations.page.preparingHint')} ${universeCounts}`}
                retryLabel={t('common.actions.retry')}
                title={t('recommendations.page.preparing')}
              />
              <div className="mt-2">
                <RecommendationsPendingRetry />
              </div>
            </div>
          }
        />
      ) : batch.unavailable && items.length === 0 ? (
        <RecommendationsCachedView
          userId={userId}
          fallback={
            <div className="mt-4" data-testid="recommendations-unavailable">
              <DegradedState
                description={`${t('recommendations.page.unavailableHint')} ${universeCounts}`}
                retryLabel={t('common.actions.retry')}
                title={t('recommendations.page.unavailable')}
              />
            </div>
          }
        />
      ) : tickers.length === 0 || items.length === 0 ? (
        <div className="mt-4 rounded-lg border border-gray-800 bg-gray-900/60 p-4">
          {/* Vacío honesto: «no sigues empresas» solo si cartera y watchlist
              se leyeron bien y están vacías. Si una fuente cayó o el motor
              no conoce los tickers seguidos, decirlo así, no culpar al
              usuario de no seguir a nadie. */}
          <p className="text-sm font-medium text-gray-50">
            {tickers.length > 0
              ? t('recommendations.page.emptyNoRecommendations')
              : incompleteSources.length > 0
                ? t('recommendations.page.emptyIncomplete')
                : t('recommendations.page.empty')}
          </p>
          <p className="mt-1 text-sm text-gray-400">
            {tickers.length > 0
              ? t('recommendations.page.missingTickers', { tickers: (missing.length > 0 ? missing : tickers).join(', ') })
              : incompleteSources.length > 0
                ? t('recommendations.page.emptyIncompleteHint')
                : t('recommendations.page.emptyHint')}
          </p>
          <p className="mt-1 text-sm text-gray-400" data-testid="recommendations-universe-counts">
            {universeCounts}
          </p>
          <p className="mt-2 text-sm">
            <Link href="/portfolio" className="inline-flex min-h-11 items-center font-medium text-sky-300 hover:underline">
              {t('nav.portfolio')}
            </Link>
            {' · '}
            <Link href="/watchlist" className="inline-flex min-h-11 items-center font-medium text-sky-300 hover:underline">
              {t('nav.items.watchlist')}
            </Link>
          </p>
        </div>
      ) : (
        <>
          <p className="mt-4 text-sm text-gray-400" data-testid="recommendations-summary">
            {counts.estudiar} {t('recommendations.page.summaryStudy')} · {counts.vigilar}{' '}
            {t('recommendations.page.summaryWatch')} · {counts.no_prioritaria}{' '}
            {t('recommendations.page.summaryLow')} · {counts.sin_base}{' '}
            {t('recommendations.page.summaryNoBase')}
          </p>
          {/* Conteos del universo también con ranking: sin esta línea, 57
              consultadas frente a 55 en el resumen/paginador parecía un
              descuadre en vez de 2 sin empresa en el motor. */}
          <p className="mt-1 text-sm text-gray-400" data-testid="recommendations-universe-counts">
            {universeCounts}
          </p>
          {missing.length > 0 ? (
            <p className="mt-1 text-sm text-gray-400">
              {t('recommendations.page.missingTickers', { tickers: missing.join(', ') })}
            </p>
          ) : null}
          {counts.estudiar === 0 ? (
            <>
              <p className="mt-2 text-base leading-7 text-gray-200" data-testid="recommendations-plain-zero">
                {t('recommendations.page.plainZero')}
              </p>
              <details className="mt-1">
                <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-sky-300">
                  {t('recommendations.page.funnelToggle')}
                </summary>
                <p className="pb-2 text-sm leading-6 text-gray-400" data-testid="recommendations-funnel-zero">
                  {t('recommendations.page.funnelZero', {
                    evaluated: funnel.evaluated,
                    publishable: funnel.publishable,
                    fresh: funnel.fresh,
                    plausible: funnel.plausible,
                    upside: funnel.upside,
                    score: funnel.score,
                    confidence: funnel.confidence,
                    study: funnel.study,
                  })}
                </p>
              </details>
            </>
          ) : (
            <p className="mt-2 text-base leading-7 text-gray-200" data-testid="recommendations-plain-next">
              {t('recommendations.page.plainNext', { study: counts.estudiar })}
            </p>
          )}
          {batch.pending ? (
            <div className="mt-4" data-testid="recommendations-partial">
              <p role="status" className="text-sm text-gray-300">
                {t('recommendations.page.partial', {
                  computed: items.length,
                  total: tickers.length,
                })}
              </p>
              <div className="mt-1">
                <RecommendationsPendingRetry />
              </div>
            </div>
          ) : batch.stale && batch.asOf ? (
            // Copia completa fechada del motor mientras refresca en
            // fondo: se dice su fecha, no se disfraza de lectura de ahora.
            <div className="mt-4" data-testid="recommendations-stale-batch">
              <p role="status" className="text-sm text-gray-300">
                {t('recommendations.page.staleBatch', { date: batch.asOf.slice(0, 10) })}
              </p>
              <div className="mt-1">
                <RecommendationsPendingRetry />
              </div>
            </div>
          ) : null}
          {/* Solo la lectura completa y fresca pisa la copia guardada: una
              parcial (fuente caída, empresas sin respuesta, universo
              recortado a 60 o lote en cálculo) o fechada dejaría el
              fallback peor que el anterior. */}
          {incompleteSources.length === 0 && missing.length === 0 && truncatedOut === 0 &&
          !batch.pending && !batch.stale ? (
            <RecommendationsCacheWriter
              userId={userId}
              snapshot={{
                items: rankedItems,
                origins,
                missing,
                fetchedAt: new Date().toISOString(),
              }}
            />
          ) : null}
          <RecommendationsRanking items={rankedItems} origins={origins} />
        </>
      )}
    </>
  );
}

async function HistoryPanelStream() {
  const outcome = await withRecommendationsDeadline(
    () => getRecommendationsHistory(),
    RECOMMENDATIONS_HISTORY_DEADLINE_MS,
  );
  const historyResult =
    outcome.status === 'ok' ? outcome.value : { history: null, unavailable: true };
  return (
    <RecommendationsHistoryPanel
      history={historyResult.history}
      unavailable={historyResult.unavailable}
    />
  );
}

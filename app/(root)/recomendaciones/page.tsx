import type { Metadata } from 'next';
import { Suspense } from 'react';
import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';

import { RecommendationsHistoryPanel } from '@/components/research/RecommendationsHistoryPanel';
import { RecommendationsRanking, type RecommendationOrigin } from '@/components/research/RecommendationsRanking';
import { getRecommendations, getRecommendationsHistory } from '@/lib/actions/recommendations.actions';
import { getTickerContext } from '@/lib/actions/ticker-context.actions';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { rankingItem } from '@/lib/research/recommendations';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('recommendations.page.title', 'recommendations.page.description');
}

/**
 * Ranking de recomendaciones del cerebro (UX-4 + hueco P0 nº 4 de la
 * auditoría 3): qué estudiar hoy, con veredicto + puntuación + confianza
 * como cobertura de datos + hueco principal por ticker, sobre la cartera y
 * la watchlist del usuario, vía la API por lotes que ya existía.
 *
 * Antes esta ruta solo redirigía a Research (#7300): el motor
 * existía pero no tenía pantalla y `getRecommendation` no tenía llamadores.
 * Solo lectura: no persiste nada ni ejecuta órdenes. Sin verificación local:
 * lo verifica la CI.
 */
export default async function RecomendacionesPage() {
  const t = await getT();
  const ctx = await getTickerContext();
  // La API por lotes admite 60 tickers como máximo: si el universo es mayor
  // se recorta aquí y se dice en pantalla. Es un aviso distinto del de
  // fuentes caídas (universeIncomplete): uno es un tope de la consulta, el
  // otro un fallo de lectura.
  const universe = [...new Set([...ctx.portfolioTickers, ...ctx.watchlistTickers])];
  const tickers = universe.slice(0, 60);
  const truncatedOut = universe.length - tickers.length;
  // La validación histórica no bloquea el ranking: antes Promise.all
  // retenía toda la página (esqueleto) hasta que el histórico en frío
  // respondía, y solo al recargar —ya caliente— aparecía el ranking.
  // Ahora el histórico llega por streaming en su propio Suspense.
  const batch = await getRecommendations(tickers);
  const items = Object.values(batch.items);
  const origins: Record<string, RecommendationOrigin> = {};
  for (const ticker of tickers) {
    const inPortfolio = ctx.portfolioTickers.includes(ticker);
    const inWatchlist = ctx.watchlistTickers.includes(ticker);
    origins[ticker] = inPortfolio && inWatchlist ? 'both' : inPortfolio ? 'portfolio' : 'watchlist';
  }
  const counts = {
    estudiar: items.filter((r) => r.verdict === 'estudiar').length,
    vigilar: items.filter((r) => r.verdict === 'vigilar').length,
    no_prioritaria: items.filter((r) => r.verdict === 'no_prioritaria').length,
    sin_base: items.filter((r) => r.verdict === 'sin_base').length,
  };
  const incompleteSources = [
    ...(ctx.availability.portfolio ? [] : [t('recommendations.page.sourcePortfolio')]),
    ...(ctx.availability.watchlist ? [] : [t('recommendations.page.sourceWatchlist')]),
  ];
  const disclaimer = items.length > 0 ? items[0].disclaimer : t('recommendations.page.disclaimer');
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
      <h1 className="flex items-center gap-1 text-xl font-semibold text-gray-50">{t('recommendations.page.title')}<InfoTip label={t('recommendations.page.title')}>
        <p>{t('recommendations.page.description')}</p>
        <p>{t('recommendations.page.propicksNote')}{' '}<Link href="/propicks" className="font-medium text-sky-300 hover:underline">{t('nav.items.propicks')}</Link></p>
        <p>{disclaimer}</p>
      </InfoTip></h1>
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
      {batch.unavailable ? (
        <p role="alert" className="mt-4 text-sm text-red-300" data-testid="recommendations-unavailable">
          {t('recommendations.page.unavailable')}
        </p>
      ) : tickers.length === 0 || items.length === 0 ? (
        <div className="mt-4 rounded-lg border border-gray-800 bg-gray-900/60 p-4">
          <p className="text-sm font-medium text-gray-50">{t('recommendations.page.empty')}</p>
          <p className="mt-1 text-sm text-gray-400">
            {tickers.length === 0
              ? t('recommendations.page.emptyHint')
              : t('recommendations.page.missingTickers', { tickers: (batch.missing.length > 0 ? batch.missing : tickers).join(', ') })}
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
          <RecommendationsRanking items={items.map(rankingItem)} origins={origins} />
          {batch.missing.length > 0 ? (
            <p className="mt-4 text-sm text-gray-400">
              {t('recommendations.page.missingTickers', { tickers: batch.missing.join(', ') })}
            </p>
          ) : null}
        </>
      )}
      <Suspense fallback={null}>
        <HistoryPanelStream />
      </Suspense>
    </main>
  );
}

async function HistoryPanelStream() {
  const historyResult = await getRecommendationsHistory();
  return (
    <RecommendationsHistoryPanel
      history={historyResult.history}
      unavailable={historyResult.unavailable}
    />
  );
}

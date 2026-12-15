'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useEffect, useMemo, useRef } from 'react';

import { useFormat, useT } from '@/lib/i18n/client';
import type { RankingItem, Recommendation } from '@/lib/research/recommendations';
import { paginateItems } from '@/lib/ux/pagination';

/** Puntos máximos por bloque (docs/recomendaciones-motor.md): suman 100. */
export const SCORE_BLOCK_MAX: Record<string, number> = {
  valoracion: 35,
  tesis: 10,
  analistas: 10,
  screener: 10,
  catalizadores: 10,
  noticias: 5,
  insider: 5,
  institucional: 5,
  dca: 5,
  cartera: 5,
};

const SCORE_BLOCK_ORDER = [
  'valoracion',
  'tesis',
  'analistas',
  'screener',
  'catalizadores',
  'noticias',
  'insider',
  'institucional',
  'dca',
  'cartera',
] as const;

type ScoreBlock = (typeof SCORE_BLOCK_ORDER)[number];

/** Un color fijo por bloque; cada segmento lleva su etiqueta en la leyenda, la barra no depende solo del color. */
const SCORE_BLOCK_BAR: Record<ScoreBlock, string> = {
  valoracion: 'bg-emerald-400',
  tesis: 'bg-teal-300',
  analistas: 'bg-sky-400',
  screener: 'bg-indigo-400',
  catalizadores: 'bg-violet-400',
  noticias: 'bg-fuchsia-400',
  insider: 'bg-gray-500',
  institucional: 'bg-orange-400',
  dca: 'bg-lime-400',
  cartera: 'bg-cyan-300',
};

const VERDICT_BADGE: Record<Recommendation['verdict'], string> = {
  estudiar: 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/30',
  vigilar: 'bg-sky-500/15 text-sky-300 ring-sky-500/30',
  no_prioritaria: 'bg-gray-500/15 text-gray-300 ring-gray-500/30',
  sin_base: 'bg-gray-500/15 text-gray-400 ring-gray-500/30',
};

/** Valor justo no publicable: ni potencial ni puntos de valoración son
 *  señal decisoria (defensa frente a respuestas cacheadas del motor). */
export function valuationNotPublishable(
  rec: Pick<RankingItem, 'confidence_cap_reason' | 'fair_value'>,
): boolean {
  // Fail-closed: solo un publishable === true explícito habilita potencial
  // y los 35/35 de valoración. Sin valor justo (o respuesta antigua sin el
  // campo) tampoco hay señal de valoración que puntuar.
  return rec.confidence_cap_reason === 'not_publishable' || rec.fair_value?.publishable !== true;
}

/** Puntuación decisoria: sin los puntos de valoración si el valor justo
 *  no es publicable (el motor ya no los suma; esto corrige respuestas
 *  antiguas/cacheadas que aún traen el 35/35). */
export function decisionScore(rec: RankingItem): number | null {
  if (rec.score === null) return null;
  if (!valuationNotPublishable(rec)) return rec.score;
  return Math.max(0, rec.score - (rec.score_components?.valoracion ?? 0));
}

/** Ranking por puntuación decisoria; lo no publicable va tras lo
 *  publicable (orientación, no decisión), sin base al final. */
export function sortRecommendations(items: RankingItem[]): RankingItem[] {
  return [...items].sort(
    (a, b) =>
      Number(valuationNotPublishable(a)) - Number(valuationNotPublishable(b)) ||
      (decisionScore(b) ?? -1) - (decisionScore(a) ?? -1) ||
      b.confidence - a.confidence ||
      a.ticker.localeCompare(b.ticker),
  );
}

function stripMissingTag(entry: string): string {
  return entry.replace(/^(SIN_DATOS|NO_DATA):\s*/, '');
}

export type RecommendationOrigin = 'portfolio' | 'watchlist' | 'both';

/**
 * Ranking de recomendaciones de la cartera + la watchlist (UX-4/UX-5).
 *
 * Cada fila: veredicto + puntuación + confianza explicada como cobertura de
 * datos («7 de 10 bloques de datos», con el tope visible si el valor justo
 * está desactualizado o no es publicable) + barra de puntos por bloque +
 * hueco principal. El aviso «no es asesoramiento» va una sola vez, completo,
 * en la cabecera de la página: repetirlo en cada fila era ruido.
 */
export function RecommendationsRanking({
  items,
  origins,
}: {
  items: RankingItem[];
  origins: Record<string, RecommendationOrigin>;
}) {
  const t = useT();
  // Números con las reglas del locale de la request (nunca coma a fuego).
  const fmt = useFormat();
  // Claves literales: TranslationKey no admite claves dinámicas.
  const blockLabels: Record<ScoreBlock, string> = {
    valoracion: t('recommendations.scoreBlocks.valoracion'),
    tesis: t('recommendations.scoreBlocks.tesis'),
    analistas: t('recommendations.scoreBlocks.analistas'),
    screener: t('recommendations.scoreBlocks.screener'),
    catalizadores: t('recommendations.scoreBlocks.catalizadores'),
    noticias: t('recommendations.scoreBlocks.noticias'),
    insider: t('recommendations.scoreBlocks.insider'),
    institucional: t('recommendations.scoreBlocks.institucional'),
    dca: t('recommendations.scoreBlocks.dca'),
    cartera: t('recommendations.scoreBlocks.cartera'),
  };
  const search = useSearchParams();
  const ranked = useMemo(() => sortRecommendations(items), [items]);
  const slice = paginateItems(ranked, Number(search.get('page') ?? 1));
  const list = useRef<HTMLOListElement>(null);
  const focusOnChange = useRef(false);
  useEffect(() => {
    if (!focusOnChange.current) return;
    focusOnChange.current = false;
    list.current?.focus({ preventScroll: true });
    list.current?.scrollIntoView?.({ block: 'start' });
  }, [slice.page]);

  // La consulta ya contiene el ranking completo. La History API de Next
  // sincroniza useSearchParams y Atrás/Adelante sin volver a pedir el lote.
  function changePage(page: number) {
    const url = new URL(window.location.href);
    if (page === 1) url.searchParams.delete('page');
    else url.searchParams.set('page', String(page));
    focusOnChange.current = true;
    window.history.pushState(null, '', url);
  }

  const label = t('recommendations.page.title');
  const buttonClass = 'min-h-11 rounded-lg border border-gray-700 px-3 text-sm text-sky-300 hover:bg-gray-800 disabled:opacity-50';
  const pager = slice.pages > 1 ? (
    <nav aria-label={t('ui.pagination.aria', { label })} className="mt-4 flex flex-wrap items-center justify-between gap-2">
      <button type="button" className={buttonClass} aria-label={t('ui.pagination.prevAria', { label })}
        disabled={slice.page === 1} onClick={() => changePage(slice.page - 1)}>
        {t('ui.pagination.prev')}
      </button>
      <span className="text-sm tabular-nums text-gray-300" aria-current="page">
        {slice.from}–{slice.to} / {ranked.length}
      </span>
      <button type="button" className={buttonClass} aria-label={t('ui.pagination.nextAria', { label })}
        disabled={slice.page === slice.pages} onClick={() => changePage(slice.page + 1)}>
        {t('ui.pagination.next')}
      </button>
    </nav>
  ) : null;
  return (
    <>
    {pager}
    <ol ref={list} start={slice.from || 1} tabIndex={-1}
      aria-label={`${label}: ${slice.from}–${slice.to} / ${ranked.length}`}
      className="mt-4 scroll-mt-24 space-y-3">
      {slice.items.map((rec) => {
        const origin = origins[rec.ticker];
        const components = rec.score_components ?? {};
        const blocksPresent = rec.confidence_blocks_present;
        const blocksTotal = rec.confidence_blocks_total ?? 10;
        const capReason =
          rec.confidence_cap_reason === 'stale_fair_value'
            ? t('recommendations.row.capStale')
            : rec.confidence_cap_reason === 'not_publishable'
              ? t('recommendations.row.capNotPublishable')
              : null;
        const mainGap = rec.missing_data.length > 0 ? stripMissingTag(rec.missing_data[0]) : null;
        const notPublishable = valuationNotPublishable(rec);
        const shownScore = decisionScore(rec);
        return (
          <li
            key={rec.ticker}
            className="rounded-lg border border-gray-800 bg-gray-900/60 p-4"
            data-testid={`recommendation-${rec.ticker}`}
          >
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <Link
                href={`/research/${encodeURIComponent(rec.ticker)}`}
                className="inline-flex min-h-11 items-center text-base font-semibold text-gray-50 hover:underline"
              >
                {rec.ticker}
              </Link>
              <span
                className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${VERDICT_BADGE[rec.verdict]}`}
              >
                {rec.verdict_label}
              </span>
              {origin === 'portfolio' || origin === 'both' ? (
                <span className="text-xs text-gray-400">{t('recommendations.row.inPortfolio')}</span>
              ) : null}
              {origin === 'watchlist' || origin === 'both' ? (
                <span className="text-xs text-gray-400">{t('recommendations.row.inWatchlist')}</span>
              ) : null}
              <span className="ml-auto text-sm font-semibold text-gray-50">
                {shownScore !== null
                  ? t('recommendations.row.scoreLabel', { score: shownScore, max: rec.score_max })
                  : t('recommendations.row.noScore')}
              </span>
              {/* Potencial (V-P)/P solo dentro de la banda 0,2x-5x del
                  motor ([-80 %, +400 %]): un +2.606 % de una respuesta
                  antigua/cacheada no se pinta como señal. */}
              {!notPublishable && rec.upside_pct !== null && rec.upside_pct >= -0.8 && rec.upside_pct <= 4 ? (
                <span className="text-sm text-gray-300">
                  {fmt.formatPercent(rec.upside_pct, { digits: 1, signDisplay: 'always' })}{' '}
                  {t('recommendations.row.vsFairValue')}
                </span>
              ) : null}
            </div>
            <p className="mt-2 text-sm text-gray-300">{rec.what}</p>
            <p className="mt-1 text-sm text-gray-400">
              {blocksPresent !== undefined ? (
                <>
                  {t('recommendations.row.coverage', {
                    present: blocksPresent.length,
                    total: blocksTotal,
                  })}
                  {capReason !== null && rec.confidence_cap !== null && rec.confidence_cap !== undefined ? (
                    <>
                      {' · '}
                      {t('recommendations.row.capPrefix')}{' '}
                      {fmt.formatNumber(rec.confidence_cap, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}:{' '}
                      {capReason}
                    </>
                  ) : null}
                </>
              ) : (
                t('recommendations.row.coverageUnavailable')
              )}
            </p>
            {shownScore !== null && Object.keys(components).length > 0 ? (
              <div className="mt-3">
                <div
                  className="flex h-2 w-full overflow-hidden rounded-full bg-gray-800"
                  role="img"
                  aria-label={`${shownScore}/${rec.score_max}`}
                >
                  {SCORE_BLOCK_ORDER.map((block) => {
                    const points = notPublishable && block === 'valoracion' ? 0 : components[block] ?? 0;
                    if (points <= 0) return null;
                    return (
                      <span
                        key={block}
                        className={`h-full ${SCORE_BLOCK_BAR[block]}`}
                        style={{ width: `${points}%` }}
                        title={`${blockLabels[block]}: ${points}/${SCORE_BLOCK_MAX[block]}`}
                      />
                    );
                  })}
                </div>
                <p className="mt-1.5 flex flex-wrap gap-x-3 text-xs leading-relaxed text-gray-400">
                  {SCORE_BLOCK_ORDER.map((block) => (
                    <span key={block} className="whitespace-nowrap">
                      {blockLabels[block]}{' '}
                      {notPublishable && block === 'valoracion'
                        ? t('recommendations.row.valuationNotPublishable')
                        : `${components[block] ?? 0}/${SCORE_BLOCK_MAX[block]}`}
                    </span>
                  ))}
                </p>
              </div>
            ) : null}
            <p className="mt-2 text-sm text-gray-400">
              {mainGap !== null ? (
                <>
                  <span className="font-medium text-gray-300">
                    {t('recommendations.row.mainGap')}:{' '}
                  </span>
                  {mainGap}
                </>
              ) : (
                t('recommendations.row.fullCoverage')
              )}
            </p>
            <p className="mt-2 text-sm">
              <Link
                href={`/research/${encodeURIComponent(rec.ticker)}`}
                className="inline-flex min-h-11 items-center font-medium text-sky-300 underline"
              >
                {t('recommendations.row.viewCompany')}
              </Link>
              {rec.fair_value?.thesis_version !== null && rec.fair_value?.thesis_version !== undefined ? (
                <>
                  {' · '}
                  <Link
                    href={`/research/${encodeURIComponent(rec.ticker)}/tesis`}
                    className="inline-flex min-h-11 items-center font-medium text-sky-300 underline"
                  >
                    {t('recommendations.row.viewThesis')}
                  </Link>
                </>
              ) : null}
            </p>
          </li>
        );
      })}
    </ol>
    {pager}
    </>
  );
}

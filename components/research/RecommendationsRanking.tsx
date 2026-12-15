'use client';

import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useEffect, useMemo, useRef } from 'react';

import { useFormat, useT } from '@/lib/i18n/client';
import { cappedValuationPoints, coverageBlocks, declaredIsoDate, decisionScore, dedupeRankingItems, effectiveVerdict, isExtremeUpside, qualityCompleteness, SCORE_COMPONENT_MAX, studyBlocker, valuationDecisionGrade, type RankingItem, type Recommendation } from '@/lib/research/recommendations';
import { safetyMarginFromUpside } from '@/lib/research/fair-value-gap';
import { paginateItems } from '@/lib/ux/pagination';

/** Puntos máximos por bloque: la tabla única vive en lib/research/recommendations. */
export const SCORE_BLOCK_MAX: Record<string, number> = SCORE_COMPONENT_MAX;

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

/** Valor justo tras la puerta cerrada (no publicable, desactualizado o
 *  fuera de banda): ni potencial ni puntos de valoración son señal
 *  decisoria. La regla vive en lib/research/recommendations (puerta única
 *  compartida con la página y el motor); aquí solo se reexporta. */
export function valuationNotPublishable(
  rec: Pick<RankingItem, 'confidence_cap_reason' | 'fair_value' | 'upside_pct'>,
): boolean {
  return !valuationDecisionGrade(rec);
}

export { decisionScore };

/** Ranking por puntuación decisoria; lo que no pasa la puerta va tras lo
 *  publicable y vigente (orientación, no decisión), sin base al final. */
export function sortRecommendations(items: RankingItem[]): RankingItem[] {
  const confidence = (r: RankingItem) =>
    Number.isFinite(r.confidence) ? Math.min(1, Math.max(0, r.confidence)) : -1;
  return dedupeRankingItems(items).sort(
    (a, b) =>
      Number(valuationNotPublishable(a)) - Number(valuationNotPublishable(b)) ||
      (decisionScore(b) ?? -1) - (decisionScore(a) ?? -1) ||
      confidence(b) - confidence(a) ||
      a.ticker.localeCompare(b.ticker),
  );
}

/** Puntos de un bloque acotados a su máximo: ni negativos ni 999 %. */
function blockPoints(rec: RankingItem, block: ScoreBlock): number {
  if (block === 'valoracion') return cappedValuationPoints(rec);
  const raw = rec.score_components?.[block] ?? 0;
  return Number.isFinite(raw) ? Math.min(SCORE_BLOCK_MAX[block], Math.max(0, raw)) : 0;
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
  const originByTicker = useMemo(() => {
    const map = new Map<string, RecommendationOrigin>();
    for (const [ticker, origin] of Object.entries(origins ?? {})) {
      const key = ticker.trim().toUpperCase();
      if (key && !map.has(key)) map.set(key, origin);
    }
    return map;
  }, [origins]);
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
        const ticker = rec.ticker.trim().toUpperCase();
        const origin = originByTicker.get(ticker);
        const components = rec.score_components ?? {};
        // Cobertura solo con bloques canónicos, sin duplicados ni nombres
        // inventados; el total nunca recorta por debajo de los presentes.
        const coverage = coverageBlocks(rec);
        // Calidad de señal y completitud separadas: el total mezclaba
        // «hay datos» con «la señal es buena» y la cobertura se leía
        // como probabilidad de acierto.
        const { quality, completeness } = qualityCompleteness(rec);
        const capReason =
          rec.confidence_cap_reason === 'stale_fair_value'
            ? t('recommendations.row.capStale')
            : rec.confidence_cap_reason === 'not_publishable'
              ? t('recommendations.row.capNotPublishable')
              : rec.confidence_cap_reason === 'fair_value_not_plausible'
                ? t('recommendations.row.capNotPlausible')
                : rec.confidence_cap_reason === 'model_discrepancy'
                  ? t('recommendations.row.capModelDiscrepancy')
                  : rec.confidence_cap_reason === 'wide_scenario_range'
                    ? t('recommendations.row.capWideRange')
                    : rec.confidence_cap_reason === 'model_warnings'
                      ? t('recommendations.row.capModelWarnings')
                      : rec.confidence_cap_reason === 'estimated_inputs'
                        ? t('recommendations.row.capEstimatedInputs')
                        : rec.confidence_cap_reason === 'extreme_upside'
                          ? t('recommendations.row.capExtreme')
                        : rec.confidence_cap_reason
                          ? t('recommendations.row.capUnknown')
                          : null;
        const verdict = effectiveVerdict(rec);
        const blocker = studyBlocker(rec);
        const blockerText = blocker === 'no_fair_value'
          ? t('recommendations.row.blockerNoFairValue')
          : blocker === 'currency_mismatch'
            ? t('recommendations.row.blockerCurrencyMismatch')
            : blocker === 'extreme_upside'
              ? t('recommendations.row.blockerExtreme')
            : blocker === 'not_publishable'
              ? t('recommendations.row.blockerNotPublishable')
              : blocker === 'stale'
                ? t('recommendations.row.blockerStale')
                : blocker === 'not_plausible' || blocker === 'upside_out_of_band'
                  ? t('recommendations.row.blockerNotPlausible')
                  : blocker === 'model_discrepancy'
                    ? t('recommendations.row.blockerModelDiscrepancy')
                    : blocker === 'upside_below_15'
                      ? t('recommendations.row.blockerUpside')
                      : blocker === 'score_below_threshold'
                        ? t('recommendations.row.blockerScore', { score: decisionScore(rec) ?? 0 })
                        : blocker === 'confidence_below_50'
                          ? t('recommendations.row.blockerConfidence')
                          : blocker === 'incoherent'
                            ? t('recommendations.row.blockerIncoherent')
                            : null;
        // Solo fechas reales y no futuras se enseñan; una imposible se
        // lee como no declarada, no se pinta tal cual.
        const fairDate = declaredIsoDate(rec.fair_value?.as_of);
        const priceDate = declaredIsoDate(rec.price_as_of);
        const thesisDate = declaredIsoDate(rec.thesis_as_of);
        const what = typeof rec.what === 'string' ? rec.what.trim() : '';
        const rawGap = rec.missing_data.length > 0 ? stripMissingTag(rec.missing_data[0]).trim() : '';
        // Hueco vacío o repetido tal cual en el texto principal: no se
        // pinta dos veces ni se deja «Hueco principal:» sin nada detrás.
        const mainGap = rawGap && rawGap.toLowerCase() !== what.toLowerCase() ? rawGap : null;
        const hasMissingData = rec.missing_data.some((entry) => stripMissingTag(entry).trim().length > 0);
        const notPublishable = valuationNotPublishable(rec);
        // Margen equivalente del MISMO V/P (conversión canónica
        // lib/research/fair-value-gap): es la cifra que el screener
        // publica como margen de seguridad (V−P)/V. Sin él, +196,8 %
        // aquí y +66,3 % allí se leían como cifras contradictorias.
        const marginEquivalent = notPublishable ? null : safetyMarginFromUpside(rec.upside_pct);
        const shownScore = decisionScore(rec);
        // Leyenda sin bloques a cero: diez etiquetas por fila, la mayoría
        // «0/5», era ruido; la cobertura y el hueco principal ya dicen lo
        // que falta. La valoración tras la puerta cerrada sí se nombra.
        const legendBlocks = SCORE_BLOCK_ORDER.filter(
          (block) => blockPoints(rec, block) > 0 || (notPublishable && block === 'valoracion'),
        );
        return (
          <li
            key={ticker}
            className="rounded-lg border border-gray-800 bg-gray-900/60 p-4"
            data-testid={`recommendation-${ticker}`}
          >
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <Link
                href={`/research/${encodeURIComponent(ticker)}`}
                className="inline-flex min-h-11 items-center text-base font-semibold text-gray-50 hover:underline"
              >
                {ticker}
              </Link>
              <span
                className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${VERDICT_BADGE[verdict]}`}
              >
                {/* Etiqueta canónica del veredicto efectivo: el texto
                    libre de una respuesta antigua («Comprar ya» junto a
                    vigilar) no manda sobre la insignia. */}
                {verdict === 'estudiar'
                  ? t('recommendations.history.verdictEstudiar')
                  : verdict === 'vigilar'
                    ? t('recommendations.row.verdictWatch')
                    : verdict === 'no_prioritaria'
                      ? t('recommendations.history.verdictNoPrioritaria')
                      : t('recommendations.history.verdictSinBase')}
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
              {/* Potencial (V-P)/P solo tras la puerta completa: valor
                  publicable/vigente/plausible explícitos y dentro de la
                  banda de cordura 0,2x-5x ([-80 %, +400 %]). */}
              {!notPublishable && rec.upside_pct !== null ? (
                <span className="text-sm text-gray-300">
                  {fmt.formatPercent(rec.upside_pct, { digits: 1, signDisplay: 'always' })}{' '}
                  {t('recommendations.row.vsFairValue')}
                  {marginEquivalent !== null ? (
                    <span className="text-gray-400">
                      {' · '}
                      {t('recommendations.row.marginOfSafety', {
                        value: `${marginEquivalent < -1 ? '≤ ' : ''}${fmt.formatPercent(Math.max(marginEquivalent, -1), { digits: 1, signDisplay: 'always' })}`,
                      })}
                    </span>
                  ) : null}
                </span>
              ) : null}
            </div>
            {blockerText !== null ? (
              <p className="mt-2 rounded-lg border border-gray-700/60 bg-gray-800/30 p-3 text-sm leading-6 text-gray-200" data-testid={`recommendation-blocker-${ticker}`}>
                {blockerText}
              </p>
            ) : null}
            {what ? <p className="mt-2 text-sm text-gray-300">{what}</p> : null}
            <p className="mt-1 text-sm text-gray-400">
              {coverage !== null ? (
                <>
                  {t('recommendations.row.coverage', {
                    present: coverage.present,
                    total: coverage.total,
                  })}
                  {capReason !== null && rec.confidence_cap !== null && rec.confidence_cap !== undefined &&
                   Number.isFinite(rec.confidence_cap) && rec.confidence_cap >= 0 && rec.confidence_cap <= 1 ? (
                    <>
                      {' · '}
                      {t('recommendations.row.capPrefix')}{' '}
                      {fmt.formatPercent(rec.confidence_cap, { digits: 0 })}:{' '}
                      {capReason}
                    </>
                  ) : null}
                </>
              ) : (
                t('recommendations.row.coverageUnavailable')
              )}
              {quality !== null && completeness !== null ? (
                <>
                  {' · '}
                  <span data-testid={`recommendation-quality-${ticker}`}>
                    {t('recommendations.row.qualityCompleteness', { quality, completeness })}
                  </span>
                </>
              ) : null}
            </p>
            <p className="mt-1 text-sm text-gray-400" data-testid={`recommendation-dates-${ticker}`}>
              {fairDate !== null
                ? t('recommendations.row.fairValueAsOf', { date: fairDate })
                : t('recommendations.row.fairValueDateMissing')}
              {' · '}
              {priceDate !== null
                ? t('recommendations.row.priceAsOf', { date: priceDate })
                : t('recommendations.row.priceDateMissing')}
              {' · '}
              {thesisDate !== null
                ? t('recommendations.row.thesisAsOf', { date: thesisDate })
                : t('recommendations.row.thesisDateMissing')}
            </p>
            {shownScore !== null && Object.keys(components).length > 0 && legendBlocks.length > 0 ? (
              <div className="mt-3">
                <div
                  className="flex h-2 w-full overflow-hidden rounded-full bg-gray-800"
                  role="img"
                  aria-label={`${shownScore}/${rec.score_max}`}
                >
                  {SCORE_BLOCK_ORDER.map((block) => {
                    const points = blockPoints(rec, block);
                    if (points <= 0) return null;
                    return (
                      <span
                        key={block}
                        className={`h-full ${SCORE_BLOCK_BAR[block]}`}
                        style={{ width: `${Math.min(100, (points / rec.score_max) * 100)}%` }}
                        title={`${blockLabels[block]}: ${points}/${SCORE_BLOCK_MAX[block]}`}
                      />
                    );
                  })}
                </div>
                <p className="mt-1.5 flex flex-wrap gap-x-3 text-xs leading-relaxed text-gray-400">
                  {legendBlocks.map((block) => (
                    <span key={block} className="min-w-0 [overflow-wrap:anywhere]">
                      {blockLabels[block]}{' '}
                      {notPublishable && block === 'valoracion'
                        ? isExtremeUpside(rec) || rec.confidence_cap_reason === 'extreme_upside'
                          ? t('recommendations.row.valuationExtreme')
                          : rec.fair_value?.publishable === true && rec.fair_value.stale === true
                            ? t('recommendations.row.valuationStale')
                            : rec.fair_value?.publishable === true && rec.fair_value.stale === false
                              ? t('recommendations.row.valuationNotPlausible')
                              : t('recommendations.row.valuationNotPublishable')
                        : `${blockPoints(rec, block)}/${SCORE_BLOCK_MAX[block]}`}
                    </span>
                  ))}
                </p>
              </div>
            ) : null}
            {mainGap !== null || (!hasMissingData && coverage !== null && coverage.present >= coverage.total) ? (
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
            ) : null}
            <p className="mt-2 text-sm">
              <Link
                href={`/research/${encodeURIComponent(ticker)}`}
                className="inline-flex min-h-11 items-center font-medium text-sky-300 underline"
              >
                {t('recommendations.row.viewCompany')}
              </Link>
              {Number.isInteger(rec.fair_value?.thesis_version) && (rec.fair_value?.thesis_version as number) > 0 ? (
                <>
                  {' · '}
                  <Link
                    href={`/research/${encodeURIComponent(ticker)}/tesis`}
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

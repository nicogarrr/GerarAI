import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';

import { generateEnhancedProPicksWithRun, type ProPick } from '@/lib/actions/proPicks.actions';
import { reasonDisplayText } from '@/components/proPicks/monthlyRebalance';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { todayLocal } from '@/lib/format';
import { isValidRunDate } from '@/lib/propicks/run-date';
import { companyDisplayName } from '@/lib/company-display';

/**
 * «Recomendaciones»: el Top 5 de ProPicks dentro de Descubrir (auditoría 5
 * §4). Misma fuente y mismos parámetros que /propicks: la vista no toca la
 * lógica del ranking, solo la ubica donde el usuario la busca. Descubrir es
 * un hub: cinco filas y enlace a /propicks para la selección completa;
 * veinte filas convertían la página en un scroll sin fin antes del mercado. Cada fila: el
 * primer motivo y nivel de la señal. El corte del embudo es común a todas.
 * Si el embudo falla o no hay selección, se declara y se enlaza a /propicks:
 * nunca un skeleton atascado ni una lista inventada.
 */
const CONFIDENCE_KEYS = {
    Alta: 'discover.recommendations.confidence.high',
    Media: 'discover.recommendations.confidence.medium',
    Baja: 'discover.recommendations.confidence.low',
} as const satisfies Record<NonNullable<ProPick['confidenceLevel']>, string>;

export default async function DiscoverRecommendations() {
    const [t, fmt, locale] = await Promise.all([getT(), getFormat(), getLocale()]);
    let picks: ProPick[];
    let runAsOf: string | null;
    let shared = false;
    try {
        const result = await generateEnhancedProPicksWithRun(
            { timePeriod: 'month', limit: 5, minScore: 70, sector: 'all', sortBy: 'score' },
            { includeSignalOverlays: false },
        );
        picks = result.picks;
        runAsOf = result.runAsOf;
        shared = result.shared;
        // La fecha de cada pick es el corte del embudo, no la fecha de
        // publicación de sus cuentas. No comparar notas de cortes distintos.
        if (picks.length || runAsOf !== null) {
            if (!isValidRunDate(runAsOf)) throw new Error('PROPICKS_INVALID_CUTOFF');
            const cutoff = Date.parse(runAsOf);
            if (picks.some((pick) => !isValidRunDate(pick.asOf) || Date.parse(pick.asOf) !== cutoff)) {
                throw new Error('PROPICKS_INCONSISTENT_RUN');
            }
        }
    } catch {
        return (
            <section aria-labelledby="discover-recommendations-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4">
                <h2 id="discover-recommendations-title" className="text-xl font-semibold tracking-tight text-gray-100">{t('propicks.page.title')}</h2>
                <p className="mt-2 text-sm text-gray-500">
                    <span>{t('discover.ideas.unavailable')}</span>{' '}
                    <Link className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200" href="/propicks">{t('discover.recommendations.open')}</Link>
                </p>
            </section>
        );
    }

    // /propicks muestra el instante de ejecución en la zona del usuario.
    const previous = runAsOf !== null && todayLocal(new Date(runAsOf)) < todayLocal();
    return (
        <section aria-labelledby="discover-recommendations-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-4">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <div className="min-w-0">
                    <h2 id="discover-recommendations-title" className="flex items-center gap-1 text-xl font-semibold tracking-tight text-gray-100">{t('propicks.page.title')}<InfoTip label={t('propicks.page.title')}><p>{t('discover.recommendations.scoreExplain')}</p><p>{t('propicks.content.researchLine')}</p></InfoTip></h2>
                    {picks.length > 0 ? (
                        <>
                            <p className="mt-1 text-sm text-gray-400">{t('propicks.content.top', { count: fmt.formatNumber(picks.length, { maximumFractionDigits: 0 }) })}</p>
                        </>
                    ) : null}
                </div>
                <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href="/propicks">
                    {t('discover.recommendations.open')}
                </Link>
            </div>

            {runAsOf ? (
                <time dateTime={runAsOf} className={`mb-3 block text-sm ${previous ? 'font-medium text-warn' : 'text-gray-400'}`}>
                    {t(previous ? 'discover.recommendations.previousAsOf' : 'propicks.content.dataAsOf', {
                        date: fmt.formatUserDate(runAsOf),
                    })}
                </time>
            ) : null}

            {shared ? (
                <p role="status" className="mb-3 rounded-lg border border-gray-700/50 bg-gray-800/20 p-3 text-sm text-gray-300">
                    {t('propicks.page.sharedSelection')}
                </p>
            ) : null}

            {picks.length === 0 ? (
                <p className="text-sm text-gray-500">{t('discover.recommendations.empty')}</p>
            ) : (
                <ol className="divide-y divide-gray-700/40">
                    {picks.map((pick) => {
                        const why = pick.confidenceReasons[0];
                        // Fuerza de la señal y puntuación del embudo son métricas
                        // distintas: la segunda no completa una fuerza ausente.
                        const confidence = typeof pick.confidence === 'number' && Number.isFinite(pick.confidence) && pick.confidence >= 0 && pick.confidence <= 100 && pick.confidenceLevel != null
                            ? `${t(CONFIDENCE_KEYS[pick.confidenceLevel])} (${fmt.formatNumber(pick.confidence, { maximumFractionDigits: 0 })}/100)`
                            : null;
                        return (
                            <li key={pick.symbol} className="py-2.5 [content-visibility:auto] [contain-intrinsic-size:auto_96px]">
                                <Link href={`/research/${encodeURIComponent(pick.symbol)}`} className="group grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-1">
                                    <span className="min-w-0">
                                        <span className="block wrap-anywhere text-base font-semibold text-teal-300 group-hover:text-teal-200">{pick.symbol}</span>
                                        {/* Nombre entero en movil (retest 19-dic: truncado
                                            junto a la puntuacion): envuelve en vez de
                                            cortarse con puntos suspensivos. */}
                                        <span className="block wrap-anywhere text-sm text-gray-400" title={companyDisplayName(pick.company, pick.symbol, locale)}>{companyDisplayName(pick.company, pick.symbol, locale)}</span>
                                    </span>
                                    <span className="shrink-0 rounded-lg border border-teal-500/20 bg-teal-500/10 px-2.5 py-1 text-right">
                                        <span className="block text-2xl font-bold tabular-nums text-teal-300">{Number.isFinite(pick.score) && pick.score >= 0 && pick.score <= 100 ? fmt.formatNumber(pick.score, { maximumFractionDigits: 1 }) : fmt.na}</span>
                                        <span className="block text-sm text-gray-400">{t('discover.recommendations.scoreLabel')} · {pick.grade}</span>
                                    </span>
                                    {/* Motivo y confianza a ancho completo bajo
                                        nombre+puntuacion en movil: en la columna
                                        estrecha junto a la nota el texto quedaba
                                        en ~55% del ancho (retest 19-dic). Desde sm
                                        vuelve a la columna del nombre, como antes. */}
                                    {why || confidence !== null ? (
                                        <span className="col-span-2 min-w-0 sm:col-span-1">
                                            {why ? (
                                                <span className="block whitespace-normal wrap-anywhere text-sm leading-relaxed text-gray-300">{reasonDisplayText(why.text, locale)}</span>
                                            ) : null}
                                            {confidence !== null ? (
                                                <span className="mt-1 block text-sm text-gray-400">
                                                    {t('propicks.content.confidence')} {confidence}
                                                </span>
                                            ) : null}
                                        </span>
                                    ) : null}
                                </Link>
                            </li>
                        );
                    })}
                </ol>
            )}
        </section>
    );
}

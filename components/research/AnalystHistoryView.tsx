'use client';
import { useState } from 'react';
import type { AnalystFirmScore, AnalystHistory, AnalystHistoryHorizon } from '@/lib/research/analyst-history';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { useFormat, useT } from '@/lib/i18n/client';

type Horizon = AnalystHistoryHorizon['horizon'];

function FirmList({ firms, title, testId }: { firms: AnalystFirmScore[]; title: string; testId: string }) {
    const t = useT();
    const fmt = useFormat();
    if (firms.length === 0) return null;
    const pct = (value: number) => fmt.formatPercent(value, { fromRatio: false, digits: 0 });
    return (
        <div className="min-w-0" data-testid={testId}>
            <h3 className="text-xs font-medium uppercase tracking-wide text-gray-500">{title}</h3>
            <ol className="mt-1 divide-y divide-gray-800">
                {firms.map((firm) => {
                    const error = firm.relative_error;
                    const magnitude = typeof error === 'number' && Number.isFinite(error) ? Math.abs(error) : null;
                    return (
                        <li className="min-w-0 py-1.5" key={firm.firm}>
                            <span className="min-w-0 break-words text-sm font-medium text-gray-100">{firm.firm}</span>
                            <p className="mt-0.5 text-xs tabular-nums text-gray-400">
                                {t('research.analystHistory.firmLine', { count: firm.samples, error: pct(firm.median_abs_error_pct), hit: pct(firm.direction_hit_rate * 100) })}
                            </p>
                            {magnitude !== null && typeof error === 'number' ? (
                                <p className="mt-0.5 text-xs tabular-nums text-gray-400" title={t('research.analystHistory.relativeTitle')}>
                                    {magnitude < 0.05 ? t('research.analystHistory.relativeEqual') : t(
                                        error < 0 ? 'research.analystHistory.relativeLess' : 'research.analystHistory.relativeMore',
                                        { value: fmt.formatNumber(magnitude, { maximumFractionDigits: 1 }) },
                                    )}
                                </p>
                            ) : null}
                        </li>);
                })}
            </ol>
        </div>
    );
}

export function AnalystHistorySkeleton() {
    const t = useT();
    return (
        <section aria-busy="true" className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="analyst-history-loading">
            <p className="text-sm text-gray-400" role="status">{t('research.analystHistory.loading')}</p>
            <div aria-hidden="true" className="mt-3 space-y-2">
                <div className="h-3 w-2/3 animate-pulse rounded bg-gray-800" />
                <div className="h-3 w-1/2 animate-pulse rounded bg-gray-800" />
            </div>
        </section>
    );
}

export function AnalystHistoryView({ data }: { data: AnalystHistory | null; headerQuote?: ExtendedQuote | null }) {
    const t = useT();
    const fmt = useFormat();
    const [chosen, setChosen] = useState<Horizon | null>(null);
    const horizons = data?.horizons ?? [];
    const best = data?.best_horizon ?? null;
    const active = horizons.find((h) => h.horizon === (chosen ?? best ?? '12m')) ?? horizons[horizons.length - 1] ?? null;
    const pct = (value: number | null | undefined) =>
        value === null || value === undefined ? fmt.na : fmt.formatPercent(value, { fromRatio: false, digits: 0 });
    const horizonLabel = (h: Horizon) => (h === '6m' ? t('research.analystHistory.horizon6m') : t('research.analystHistory.horizon12m'));
    const emptyText =
        data?.note_code === 'not_equity' ? t('research.analystHistory.notEquity') : t('research.analystHistory.empty');
    const bestSummary = horizons.find((h) => h.horizon === best);
    const changes = data?.rating_changes;
    return (
        <section aria-labelledby="analyst-history-title" className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="analyst-history">
            <h2 className="sr-only text-base font-semibold text-gray-100 md:not-sr-only" id="analyst-history-title">{t('research.analystHistory.title')}</h2>
            {!data || data.status === 'unavailable' ? (
                <p className="mt-2 text-sm text-gray-400" role="status">{t('research.analystHistory.unavailable')}</p>
            ) : data.status === 'empty' ? (
                <p className="mt-2 text-sm text-gray-400" data-testid="analyst-history-empty" role="status">{emptyText}</p>
            ) : (
                <>
                    <p className="mt-1 text-xs text-gray-400">{t('research.analystHistory.subtitle')}</p>
                    {data.note_code === 'no_matured' || !active ? (
                        <p className="mt-2 text-sm text-gray-400" role="status">{t('research.analystHistory.noMatured')}</p>
                    ) : (
                        <>
                            <div aria-label={t('research.analystHistory.horizonAria')} className="mt-3 flex flex-wrap gap-2" role="group">
                                {horizons.map((h) => (
                                    <button
                                        aria-pressed={h.horizon === active.horizon}
                                        className={`min-h-[44px] rounded-lg border px-3 text-sm ${h.horizon === active.horizon ? 'border-gray-500 bg-gray-800 text-gray-100' : 'border-gray-800 text-gray-400 hover:text-gray-200'}`}
                                        key={h.horizon}
                                        onClick={() => setChosen(h.horizon)}
                                        type="button"
                                    >
                                        {horizonLabel(h.horizon)}
                                        {h.horizon === best ? <span className="ml-1.5 rounded bg-gray-700 px-1.5 py-0.5 text-xs text-gray-200">{t('research.analystHistory.bestBadge')}</span> : null}
                                    </button>
                                ))}
                            </div>
                            <p className="mt-2 text-xs text-gray-400" data-testid="analyst-history-best">
                                {best && bestSummary
                                    ? t('research.analystHistory.bestHorizon', { horizon: horizonLabel(best), error: pct(bestSummary.median_abs_error_pct) })
                                    : t('research.analystHistory.noBestHorizon')}
                            </p>
                            <div className="mt-3 grid grid-cols-2 gap-2 rounded-lg border border-gray-800 bg-gray-900/40 p-3 min-[480px]:grid-cols-3" data-testid="analyst-history-stats">
                                {([
                                    [t('research.analystHistory.statDirection'), pct(active.direction_hit_rate === null || active.direction_hit_rate === undefined ? null : active.direction_hit_rate * 100)],
                                    [t('research.analystHistory.statError'), pct(active.median_abs_error_pct)],
                                    [t('research.analystHistory.statTargets'), fmt.formatNumber(active.matured_targets)],
                                ] as const).map(([label, value]) => (
                                    <div className="min-w-0" key={label}>
                                        <p className="text-lg font-semibold tabular-nums leading-6 text-gray-100">{value}</p>
                                        <p className="mt-0.5 text-xs uppercase leading-3 tracking-wide text-gray-500">{label}</p>
                                    </div>
                                ))}
                            </div>
                            {(active.ranked_firms ?? 0) === 0 ? (
                                <p className="mt-2 text-sm text-gray-400" data-testid="analyst-history-no-ranked">{t('research.analystHistory.noRanked', { min: data.min_samples ?? 5 })}</p>
                            ) : (
                                <div className="mt-3 grid min-w-0 gap-4 sm:grid-cols-2">
                                    <FirmList firms={active.top ?? []} testId="analyst-history-top" title={t('research.analystHistory.topTitle')} />
                                    <FirmList firms={active.bottom ?? []} testId="analyst-history-bottom" title={t('research.analystHistory.bottomTitle')} />
                                </div>
                            )}
                            {(active.small_sample_firms ?? 0) > 0 ? (
                                <p className="mt-2 text-xs text-gray-500" data-testid="analyst-history-small-sample">{t('research.analystHistory.smallSample', { count: active.small_sample_firms ?? 0, min: data.min_samples ?? 5 })}</p>
                            ) : null}
                        </>
                    )}
                    {/* Sin media propia: el único objetivo de analistas de la
                        ficha es la media del consenso canónico (Vistazo y
                        panel de objetivos, misma fuente). La media simple
                        del historial era una segunda cifra para la misma
                        métrica (BRK.B: 564 frente a 628) aunque llevara
                        rótulo propio; este panel es el historial de
                        acierto, no otro consenso. */}
                    {changes && (changes.upgrades ?? 0) + (changes.downgrades ?? 0) > 0 ? (
                        <p className="mt-2 text-xs text-gray-400" data-testid="analyst-history-rating-note">
                            {t('research.analystHistory.ratingChanges', { days: changes.window_days ?? 90, up: changes.upgrades ?? 0, down: changes.downgrades ?? 0 })} {t('research.analystHistory.contrarianNote')}
                        </p>
                    ) : null}
                    <p className="mt-2 break-words text-xs text-gray-500">
                        {t('research.analystHistory.dataQuality')}
                    </p>
                </>
            )}
        </section>
    );
}

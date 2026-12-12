import Link from 'next/link';
import { EmptyLink, EmptyState } from '@/components/ui/empty-state';

import { getUnifiedProPicks } from '@/lib/actions/propicks-unified.actions';
import { deriveUnifiedViewState, toOpportunityRow, type OpportunityRow } from '@/lib/propicks/unified';
import { getFormat, getT } from '@/lib/i18n/server';

const MAIN_ELIGIBILITY = new Set<OpportunityRow['eligibility']>(['investigate', 'quality_waiting_price']);

function compareIdeas(left: OpportunityRow, right: OpportunityRow): number {
    const leftMargin = left.marginOfSafety ?? Number.NEGATIVE_INFINITY;
    const rightMargin = right.marginOfSafety ?? Number.NEGATIVE_INFINITY;
    if (leftMargin !== rightMargin) return rightMargin - leftMargin;
    const leftQuality = left.qualityScore ?? Number.NEGATIVE_INFINITY;
    const rightQuality = right.qualityScore ?? Number.NEGATIVE_INFINITY;
    if (leftQuality !== rightQuality) return rightQuality - leftQuality;
    return left.ticker.localeCompare(right.ticker, 'es');
}

/**
 * «Ideas»: Top 5 de ProPicks con el contrato unificado. Solo entran las
 * oportunidades de la selección principal; una cifra no declarada se pinta
 * como ausente, nunca como 0.
 */
export default async function DiscoverIdeasBlock() {
    const [t, fmt, fetch] = await Promise.all([getT(), getFormat(), getUnifiedProPicks()]);

    if (!fetch.ok) {
        return (
            <section aria-labelledby="discover-ideas-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
                <h2 id="discover-ideas-title" className="text-lg font-semibold tracking-tight text-gray-100">{t('discover.ideas.title')}</h2>
                <p className="mt-2 text-sm text-gray-500">
                    <span>{t('discover.ideas.unavailable')}</span>{' '}
                    <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200" href="/discover">{t('discover.ideas.retry')}</a>
                </p>
            </section>
        );
    }

    const view = deriveUnifiedViewState(fetch.result);
    if (view.state === 'error') {
        return (
            <section aria-labelledby="discover-ideas-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
                <h2 id="discover-ideas-title" className="text-lg font-semibold tracking-tight text-gray-100">{t('discover.ideas.title')}</h2>
                <p className="mt-2 text-sm text-gray-500">
                    <span>{t('discover.ideas.unavailable')}</span>{' '}
                    <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200" href="/discover">{t('discover.ideas.retry')}</a>
                </p>
            </section>
        );
    }
    const rows = fetch.result.items
        .map(toOpportunityRow)
        .filter((row) => MAIN_ELIGIBILITY.has(row.eligibility))
        .sort(compareIdeas)
        .slice(0, 5);
    const partial = view.state === 'partial';

    return (
        <section aria-labelledby="discover-ideas-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
            <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <div className="min-w-0">
                    <h2 id="discover-ideas-title" className="text-lg font-semibold tracking-tight text-gray-100">{t('discover.ideas.title')}</h2>
                    <p className="mt-1 text-sm text-gray-400">{t('discover.ideas.subtitle')}</p>
                    <p className="mt-1 text-xs text-gray-400">{t('discover.ideas.explain')}</p>
                </div>
                <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href="/propicks">
                    {t('discover.ideas.open')}
                </Link>
            </div>

            {rows.length > 0 ? (
                <p className="mb-3 text-xs text-gray-400">
                    {t('discover.ideas.followHint')}{' '}
                    <Link href="/watchlist" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2">
                        {t('discover.ideas.openWatchlist')}
                    </Link>
                </p>
            ) : null}

            {partial ? <p className="mb-3 text-xs text-warn">{t('discover.ideas.partial')}</p> : null}

            {rows.length === 0 ? (
                <EmptyState
                    action={<EmptyLink href="/propicks">{t('discover.ideas.open')}</EmptyLink>}
                    description={t('discover.ideas.empty')}
                    title={t('discover.ideas.title')}
                />
            ) : (
                <ol className="divide-y divide-gray-700/40">
                    {rows.map((row, index) => (
                        <li key={row.instrumentId} className="flex items-start justify-between gap-3 py-2.5">
                            <div className="flex min-w-0 items-start gap-2">
                                <span aria-hidden="true" className="mt-0.5 w-4 shrink-0 text-xs text-gray-500">{index + 1}</span>
                                <div className="min-w-0">
                                    <Link className="relative text-sm font-semibold text-teal-300 hover:text-teal-200 before:absolute before:-inset-3.5 before:content-['']" href={`/research/${encodeURIComponent(row.ticker)}`}>
                                        {row.ticker}
                                    </Link>
                                    {row.name && row.name.trim().toUpperCase() !== row.ticker.toUpperCase() ? (
                                        <p className="truncate text-xs text-gray-500" title={row.name}>{row.name}</p>
                                    ) : null}
                                </div>
                            </div>
                            <div className="shrink-0 text-right text-xs">
                                <p className="text-gray-300">
                                    {row.marginOfSafety === null
                                        ? t('discover.ideas.missing')
                                        : t('discover.ideas.margin', { pct: fmt.formatPercent(row.marginOfSafety, { digits: 1, signDisplay: 'always' }) })}
                                </p>
                                <p className="mt-0.5 text-gray-500">
                                    {row.qualityScore === null
                                        ? t('discover.ideas.missing')
                                        : t('discover.ideas.quality', { score: fmt.formatNumber(row.qualityScore, { maximumFractionDigits: 0 }) })}
                                </p>
                            </div>
                        </li>
                    ))}
                </ol>
            )}

            <p className="mt-3 text-xs text-gray-500">{t('discover.ideas.asOf', { date: fmt.formatMarketDate(fetch.result.asOf) })}</p>
        </section>
    );
}

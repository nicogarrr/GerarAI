'use client';

import Link from 'next/link';
import { useMemo, useState } from 'react';

import type { PublicDealListRow } from '@/lib/actions/public-deals.actions';
import { useFormat, useT } from '@/lib/i18n/client';

type Sort = 'spread' | 'annualized' | 'announced';

const SORTS: { id: Sort; labelKey: 'discover.deals.sortSpread' | 'discover.deals.sortAnnualized' | 'discover.deals.sortAnnounced' }[] = [
    { id: 'spread', labelKey: 'discover.deals.sortSpread' },
    { id: 'annualized', labelKey: 'discover.deals.sortAnnualized' },
    { id: 'announced', labelKey: 'discover.deals.sortAnnounced' },
];

function sortValue(deal: PublicDealListRow, sort: Sort): number {
    if (sort === 'spread') return deal.math.spread_gross_pct ?? Number.NEGATIVE_INFINITY;
    if (sort === 'annualized') return deal.math.spread_annualized_pct ?? Number.NEGATIVE_INFINITY;
    return deal.announced_on ? Date.parse(deal.announced_on) : Number.NEGATIVE_INFINITY;
}

/** Lista de deals cash ordenable; móvil primero, botones con aria-pressed. */
export function DealsList({ deals }: { deals: PublicDealListRow[] }) {
    const t = useT();
    const f = useFormat();
    const [sort, setSort] = useState<Sort>('spread');
    const ordered = useMemo(
        () => [...deals].sort((a, b) => sortValue(b, sort) - sortValue(a, sort)),
        [deals, sort],
    );
    return (
        <div>
            <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t('discover.deals.sortLabel')}>
                <span className="text-sm text-gray-400">{t('discover.deals.sortLabel')}</span>
                {SORTS.map(({ id, labelKey }) => (
                    <button
                        key={id}
                        type="button"
                        aria-pressed={sort === id}
                        onClick={() => setSort(id)}
                        className={`min-h-11 rounded-full border px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 ${
                            sort === id
                                ? 'border-gray-100 bg-gray-100 font-medium text-gray-900'
                                : 'border-gray-700 text-gray-200'
                        }`}
                    >
                        {t(labelKey)}
                    </button>
                ))}
            </div>
            <ul className="mt-4 flex flex-col divide-y divide-gray-800 rounded-xl border border-gray-800">
                {ordered.map((deal) => (
                    <li key={deal.id}>
                        <Link
                            href={`/deals/${deal.id}`}
                            className="flex flex-col gap-1 px-4 py-3 focus-visible:outline-2 focus-visible:outline-offset-2"
                        >
                            <span className="flex flex-wrap items-baseline gap-x-3">
                                <span className="text-base font-medium text-gray-100">
                                    {deal.target_name ?? deal.target_ticker}
                                    {deal.target_ticker ? ` (${deal.target_ticker})` : ''}
                                </span>
                                {deal.math.spread_gross_pct !== null ? (
                                    <span className="text-lg font-semibold text-emerald-300">
                                        <span className="sr-only">{t('discover.deals.spread')}: </span>
                                        {f.formatPercent(deal.math.spread_gross_pct, { fromRatio: false, digits: 2 })}
                                    </span>
                                ) : null}
                            </span>
                            <span className="text-sm text-gray-400">
                                {t('discover.deals.buyer')}: {deal.buyer_name ?? '—'} ·{' '}
                                {t('discover.deals.cashPrice')}:{' '}
                                {deal.cash_price !== null ? f.formatPrice(deal.cash_price, deal.currency) : '—'}
                                {deal.current_price
                                    ? ` · ${t('discover.deals.currentPrice')}: ${f.formatPrice(deal.current_price.price, deal.current_price.currency)} · ${t('discover.deals.currentAsOf', { date: f.formatDate(deal.current_price.as_of), source: deal.current_price.source })}`
                                    : ` · ${t('discover.deals.noPrice')}`}
                            </span>
                            {deal.math.spread_annualized_pct !== null ? (
                                <span className="text-sm text-gray-400">
                                    {t('discover.deals.annualized')}:{' '}
                                    {f.formatPercent(deal.math.spread_annualized_pct, { fromRatio: false, digits: 2 })}
                                </span>
                            ) : null}
                        </Link>
                    </li>
                ))}
            </ul>
        </div>
    );
}

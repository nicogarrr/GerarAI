import type { Metadata } from 'next';
import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import { notFound } from 'next/navigation';

import { getPublicDeal, type DealCondition } from '@/lib/actions/public-deals.actions';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { getFormat, getT } from '@/lib/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('discover.deals.metaTitle', 'discover.deals.intro');
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

const CONDITION_KEYS = {
    accionistas: 'discover.deals.conditionAccionistas',
    regulatorio: 'discover.deals.conditionRegulatorio',
    financiacion: 'discover.deals.conditionFinanciacion',
    minimo_oferta: 'discover.deals.conditionMinimoOferta',
    otras: 'discover.deals.conditionOtras',
} as const;

const CONDITION_STATUS_KEYS = {
    pendiente: 'discover.deals.statusPendiente',
    cumplida: 'discover.deals.statusCumplida',
    no_aplica: 'discover.deals.statusNoAplica',
    desconocida: 'discover.deals.statusDesconocida',
} as const;

const DEAL_STATUS_KEYS = {
    anunciado: 'discover.deals.statusAnunciado',
    cerrado: 'discover.deals.statusCerrado',
    roto: 'discover.deals.statusRoto',
} as const;

/** Ficha principiante: cuánto gano, qué debe pasar y qué puede salir mal. */
export default async function DealPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = await params;
    const dealId = Number(id);
    if (!Number.isInteger(dealId) || dealId <= 0) notFound();
    const [t, f, result] = await Promise.all([getT(), getFormat(), getPublicDeal(dealId)]);
    if (result.status === 'not_found') notFound();
    if (result.status === 'unavailable') {
        return (
            <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
                <Link href="/deals" className="inline-flex min-h-11 items-center text-sm text-gray-300 underline focus-visible:outline-2">
                    {t('discover.deals.back')}
                </Link>
                <h1 className="mt-3 text-2xl font-semibold text-gray-100">{t('discover.deals.title')}</h1>
                <p role="status" className="mt-3 text-sm text-gray-300">
                    {t('ui.system.unavailable', { feature: t('discover.deals.metaTitle') })}
                </p>
                <a href={`/deals/${dealId}`} className="mt-2 inline-flex min-h-11 items-center text-sm font-medium text-teal-300 underline underline-offset-2 focus-visible:outline-2 hover:text-teal-200">
                    {t('common.actions.retry')}
                </a>
            </main>
        );
    }
    const { deal } = result;
    const pct = (value: number) => f.formatPercent(value, { fromRatio: false, digits: 2 });
    const conditionLine = (condition: DealCondition) =>
        condition.kind === 'financiacion' && condition.status === 'no_aplica'
            ? t('discover.deals.financingNo')
            : `${t(CONDITION_KEYS[condition.kind])} (${t(CONDITION_STATUS_KEYS[condition.status])})`;
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
            <Link href="/deals" className="text-sm text-gray-300 underline focus-visible:outline-2">
                {t('discover.deals.back')}
            </Link>
            <h1 className="mt-3 flex items-center gap-1 text-2xl font-semibold text-gray-100">
                {deal.target_name ?? deal.target_ticker}
                {deal.target_ticker ? ` (${deal.target_ticker})` : ''}
                <InfoTip label={t('discover.deals.title')}><p>{t('discover.deals.disclaimer')}</p></InfoTip>
            </h1>
            <p className="mt-1 text-sm text-gray-400">
                {t('discover.deals.buyer')}: {deal.buyer_name ?? '—'} · {t(DEAL_STATUS_KEYS[deal.status])}
                {deal.announced_on ? ` · ${t('discover.deals.announced', { date: f.formatDate(deal.announced_on) })}` : ''}
            </p>
            <dl className="mt-5 grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
                <div>
                    <dt className="text-xs text-gray-400">{t('discover.deals.cashPrice')}</dt>
                    <dd className="text-lg font-semibold text-gray-100">
                        {deal.cash_price !== null ? f.formatPrice(deal.cash_price, deal.currency) : '—'}
                    </dd>
                </div>
                <div>
                    <dt className="text-xs text-gray-400">{t('discover.deals.currentPrice')}</dt>
                    <dd className="text-lg font-semibold text-gray-100">
                        {deal.current_price
                            ? f.formatPrice(deal.current_price.price, deal.current_price.currency)
                            : '—'}
                    </dd>
                    {deal.current_price ? (
                        <dd className="text-xs text-gray-500">
                            {t('discover.deals.currentAsOf', {
                                date: f.formatDate(deal.current_price.as_of),
                                source: deal.current_price.source,
                            })}
                        </dd>
                    ) : null}
                </div>
            </dl>
            {deal.outside_date ? (
                <p className="mt-3 text-sm text-gray-300">
                    {t('discover.deals.outsideDate', { date: f.formatDate(deal.outside_date) })}
                </p>
            ) : null}
            {deal.expected_close_text ? (
                <p className="mt-1 text-sm text-gray-300">
                    {t('discover.deals.expectedClose', { text: deal.expected_close_text })}
                </p>
            ) : null}

            <section aria-labelledby="deal-q1" className="mt-8">
                <h2 id="deal-q1" className="text-lg font-semibold text-gray-100">{t('discover.deals.q1')}</h2>
                {deal.current_price && deal.cash_price !== null && deal.math.gain_per_share !== null ? (
                    <>
                        <p className="mt-2 text-sm text-gray-200">
                            {t('discover.deals.gainExplain', {
                                current: f.formatPrice(deal.current_price.price, deal.current_price.currency),
                                cash: f.formatPrice(deal.cash_price, deal.currency),
                                perShare: f.formatPrice(deal.math.gain_per_share, deal.currency),
                                per1000: deal.math.gain_per_1000 !== null ? f.formatNumber(deal.math.gain_per_1000) : '—',
                            })}
                            {deal.math.spread_gross_pct !== null ? ` (${pct(deal.math.spread_gross_pct)})` : ''}
                        </p>
                        <p className="mt-2 text-sm text-gray-300">
                            {deal.math.spread_annualized_pct !== null && deal.estimated_close_on
                                ? t('discover.deals.annualizedExplain', {
                                      date: f.formatDate(deal.estimated_close_on),
                                      pct: pct(deal.math.spread_annualized_pct),
                                  })
                                : t('discover.deals.noAnnualized')}
                        </p>
                        {deal.math.implied_probability_pct !== null ? (
                            <p className="mt-2 text-sm text-gray-300">
                                {t('discover.deals.implied', { pct: pct(deal.math.implied_probability_pct) })}
                            </p>
                        ) : null}
                    </>
                ) : (
                    <p className="mt-2 text-sm text-gray-300">{t('discover.deals.noPrice')}</p>
                )}
            </section>

            <section aria-labelledby="deal-q2" className="mt-8">
                <h2 id="deal-q2" className="text-lg font-semibold text-gray-100">{t('discover.deals.q2')}</h2>
                {deal.conditions.length > 0 ? (
                    <>
                        <p className="mt-2 text-sm text-gray-200">{t('discover.deals.conditionsIntro')}</p>
                        <ul className="mt-2 list-disc flex-col gap-1 pl-5 text-sm text-gray-200">
                            {deal.conditions.map((condition, index) => (
                                <li key={`${condition.kind}-${index}`} className="mt-1">{conditionLine(condition)}</li>
                            ))}
                        </ul>
                    </>
                ) : (
                    <p className="mt-2 text-sm text-gray-300">{t('discover.deals.conditionsNone')}</p>
                )}
            </section>

            <section aria-labelledby="deal-q3" className="mt-8">
                <h2 id="deal-q3" className="text-lg font-semibold text-gray-100">{t('discover.deals.q3')}</h2>
                <p className="mt-2 text-sm text-gray-200">
                    {deal.pre_announcement_price !== null && deal.math.loss_per_1000 !== null && deal.math.loss_if_broken_pct !== null
                        ? t('discover.deals.riskBroken', {
                              pre: f.formatPrice(deal.pre_announcement_price, deal.currency),
                              source: deal.pre_announcement_source ?? '—',
                              per1000: f.formatNumber(Math.abs(deal.math.loss_per_1000)),
                              pct: pct(deal.math.loss_if_broken_pct),
                          })
                        : t('discover.deals.riskNoPre')}
                </p>
                <p className="mt-2 text-sm text-gray-300">{t('discover.deals.riskGeneric')}</p>
            </section>

            <section aria-labelledby="deal-sources" className="mt-8">
                <h2 id="deal-sources" className="text-lg font-semibold text-gray-100">{t('discover.deals.sources')}</h2>
                <ul className="mt-2 flex flex-col gap-3 text-sm">
                    {deal.sources.map((source) => (
                        <li key={source.accession}>
                            <a
                                href={source.url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-gray-100 underline focus-visible:outline-2"
                            >
                                {source.form ?? 'SEC'} · {source.accession}
                                {source.filed_on ? ` · ${f.formatDate(source.filed_on)}` : ''}
                            </a>
                            {source.quote ? (
                                <blockquote className="mt-1 border-l-2 border-gray-700 pl-3 text-gray-400">
                                    <span className="sr-only">{t('discover.deals.sourceQuote')}: </span>
                                    {source.quote}
                                </blockquote>
                            ) : null}
                        </li>
                    ))}
                </ul>
            </section>
        </main>
    );
}

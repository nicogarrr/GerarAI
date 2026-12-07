import Link from 'next/link';
import { frameworkTerm } from '@/lib/research/framework-terms';
import { metricLabel } from '@/lib/research/metric-labels';
import type { CashBurnEvidence } from '@/lib/research/cash-burn';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

/**
 * Veredicto «sin valoración: quema de caja». El dato reportado, la fórmula y la
 * fuente van a la vista; no hay rango de valoración ni lista de datos pendientes.
 * Solo presenta lo que el motor persistió: no calcula ni sustituye cifras.
 */
const termLabel = (raw: string, locale: Locale) => frameworkTerm(raw, locale) ?? metricLabel(raw, locale);

export default function CashBurnVerdict({ evidence, ticker, locale = 'es', headingAs: Heading = 'h2' }: { evidence: CashBurnEvidence; ticker: string; locale?: Locale; headingAs?: 'h2' | 'h3' }) {
    const t = createTranslator(locale);
    const href = (view: string) => `/research/${encodeURIComponent(ticker)}?view=${view}`;
    const engine = evidence.engine ? termLabel(evidence.engine, locale) : null;
    const method = evidence.method ? termLabel(evidence.method, locale) : null;
    return (
        <section aria-label={t('research.cashBurn.ariaLabel')} className="space-y-3 rounded-lg border border-rose-900/60 bg-rose-950/15 p-4 text-sm text-gray-200">
            <Heading className="text-base font-semibold text-rose-100">{t('research.cashBurn.title')}</Heading>
            <p>{t('research.cashBurn.lead')}</p>
            {evidence.reason ? (
                <div>
                    <p className="text-xs uppercase tracking-wide text-gray-400">{locale === 'es' ? t('research.cashBurn.reportedLabel') : t('research.cashBurn.reportedLabelEngine')}</p>
                    <p className="mt-1 text-gray-100">{evidence.reason}</p>
                </div>
            ) : null}
            <div>
                <p className="text-xs uppercase tracking-wide text-gray-400">{t('research.cashBurn.formulaLabel')}</p>
                <p className="mt-1 text-gray-300">{t('research.cashBurn.formula')}</p>
            </div>
            <div>
                <p className="text-xs uppercase tracking-wide text-gray-400">{t('research.cashBurn.sourceLabel')}</p>
                <p className="mt-1 text-xs leading-5 text-gray-300">
                    {engine ? `${t('research.cashBurn.engine', { engine })}${method ? ` · ${t('research.cashBurn.method', { method })}` : ''}. ` : ''}
                    {t('research.blockedValuation.periods', { periods: evidence.periods.length ? evidence.periods.map(([metric, period]) => `${termLabel(metric, locale)}: ${period}`).join(' · ') : t('research.blockedValuation.periodsNone') })}
                    {evidence.factIds.length ? ` ${t('research.blockedValuation.facts', { facts: evidence.factIds.map(([metric, id]) => `${termLabel(metric, locale)} #${id}`).join(' · ') })}` : null}
                </p>
            </div>
            <p className="text-gray-400">{t('research.cashBurn.next')}</p>
            {ticker ? <nav aria-label={t('research.cashBurn.navAria')} className="flex flex-wrap gap-x-4 gap-y-1">
                <Link className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href('financials')}>{t('research.blockedValuation.reviewData')}</Link>
                <Link className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href('model')}>{t('research.blockedValuation.viewModel')}</Link>
            </nav> : null}
        </section>
    );
}

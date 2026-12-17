import Link from 'next/link';
import type { ResearchValuation } from '@/lib/actions/research.actions';
import { termLabel } from '@/components/research/FundamentalModelPanels';
import { sourceDisplay } from '@/lib/research/source-display';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { blockerLabel, isUnassignedModel, valuationBlockerReasons } from '@/lib/research/valuation-display';

/** Solo presenta el bloqueo persistido. No sustituye datos ni ajusta márgenes. */
export default function BlockedValuation({ valuation, ticker, locale = 'es' }: { valuation: ResearchValuation; ticker: string; locale?: Locale }) {
    const t = createTranslator(locale);
    const term = (raw: string) => termLabel(raw, locale);
    // Motivos de todas las copias (nivel superior y traza): antes solo se
    // leía missing_inputs superior y salía «el motor no especifica» habiendo
    // bloqueos/notas registrados en la corrida.
    const reasons = valuationBlockerReasons(valuation);
    const missing = reasons.missingInputs;
    const negativeFcf = missing.includes('non_negative_fcf_margin');
    const reasonParts = [
        ...reasons.blockers.map((id) => blockerLabel(id, locale)),
        ...reasons.notes,
    ];
    const periods = Object.entries(valuation.trace?.periods ?? {}).filter(([, period]) => period);
    const source = valuation.trace?.input_source;
    const href = (view: string) => `/research/${encodeURIComponent(ticker)}?view=${view}`;
    return (
        <section className="space-y-2 rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm leading-6 text-gray-300" aria-label={t('research.blockedValuation.ariaLabel')}>
            <h2 className="font-semibold text-gray-100">{isUnassignedModel(valuation.model_type)
                ? t('research.blockedValuation.titleNoModel')
                : t('research.blockedValuation.title', { model: term(valuation.model_type) })}</h2>
            <p>{negativeFcf
                ? t('research.blockedValuation.negativeFcf')
                : t('research.blockedValuation.missingInputs', { inputs: [...missing.map((item) => term(item)), ...reasonParts].join(', ') || t('research.blockedValuation.missingUnspecified') })}</p>
            {/* Procedencia y periodos a un toque; los ids internos de hechos
                no se pintan: no dicen nada a quien decide. */}
            <details>
                <summary className="inline-flex min-h-11 cursor-pointer items-center font-medium text-teal-300">{t('research.blockedValuation.detailSummary')}</summary>
                <p className="text-gray-400">{t('research.blockedValuation.inputSource', { source: source && source !== 'insufficient_data' ? sourceDisplay(source, t) : t('research.blockedValuation.sourceUnspecified') })}
                    {' '}{t('research.blockedValuation.periods', { periods: periods.length ? periods.map(([metric, period]) => `${term(metric)}: ${period}`).join(' · ') : t('research.blockedValuation.periodsNone') })}
                </p>
            </details>
            <nav aria-label={t('research.blockedValuation.navAria')} className="flex flex-wrap gap-x-4 gap-y-1">
                <Link className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href('financials')}>{t('research.blockedValuation.reviewData')}</Link>
                <Link className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href('supuestos')}>{t('research.blockedValuation.reviewAssumptions')}</Link>
                <Link className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href('model')}>{t('research.blockedValuation.viewModel')}</Link>
            </nav>
        </section>
    );
}

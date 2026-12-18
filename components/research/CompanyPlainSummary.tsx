import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { plainSummary, plainSummaryPrice, plainSummaryWorthShowing, type PlainSummaryThesis } from '@/lib/research/plain-summary';
import { canShowThesisFigures, canShowThesisText, isReadableDraftThesis, type ThesisTextVersion } from '@/components/research/ThesisSummary';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

type ThesisModel = { publishable: boolean; status?: string | null } | null | undefined;

/**
 * «En llano», arriba del Resumen de la ficha: qué hace la empresa, cómo
 * gana dinero y qué puede salir mal, con el texto de la tesis vigente.
 * La ficha era larguísima y empezaba por cifras; esto orienta antes de
 * bajar. Misma puerta de lectura que ThesisSummary: si el texto de la
 * tesis se retiene, este resumen tampoco se pinta.
 *
 * La prosa puede citar el precio de cuando se escribió la tesis; junto al
 * título va el precio vigente de la misma cotización canónica de la
 * cabecera, fechado y sin truncar, para que la cifra que manda sea la de
 * hoy y no la instantánea del texto. Sin cotización fresca y fechada no
 * se pinta línea de precio (nunca uno viejo ni sin fecha).
 */
export function CompanyPlainSummary({ thesis, model, quote, identityText, locale = DEFAULT_LOCALE }: {
    thesis: ThesisTextVersion & PlainSummaryThesis;
    model: ThesisModel;
    quote?: ExtendedQuote | null;
    /** Nombre + clasificación sector/industria ya existentes, en frase. */
    identityText?: string | null;
    locale?: Locale;
}) {
    if (!canShowThesisText(thesis, model)) return null;
    const summary = plainSummary(thesis, identityText);
    // Borrador legible en primera pantalla: etiquetado y fuera de la
    // decisión, igual que en la tarjeta «Última tesis» de debajo. Sin la
    // etiqueta, «En llano» presentaba el borrador como análisis vigente.
    const draft = isReadableDraftThesis(thesis) && !canShowThesisFigures(thesis, model);
    if (!plainSummaryWorthShowing(summary)) return null;
    const t = createTranslator(locale);
    const price = plainSummaryPrice(quote, locale);
    const answers = [
        { key: 'what', question: t('research.plainSummary.what'), answer: summary.what },
        { key: 'how', question: t('research.plainSummary.how'), answer: summary.how },
        { key: 'risks', question: t('research.plainSummary.risks'), answer: summary.risks },
    ].filter((row) => row.answer);
    return (
        <section aria-label={t('research.plainSummary.title')} className="rounded-xl border border-gray-700/60 bg-surface-1 p-4 sm:p-5" data-testid="company-plain-summary">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h3 className="text-base font-semibold text-gray-100">{t('research.plainSummary.title')}</h3>
                {price ? (
                    <p className="text-sm text-gray-400" data-testid="company-plain-summary-price">
                        {t('research.thesisDecision.price')}{' '}
                        <span className="font-medium tabular-nums text-gray-100">{price.priceText}</span>
                        {' · '}{price.observation}
                    </p>
                ) : null}
            </div>
            {draft ? (
                <p role="note" className="mt-2 text-sm leading-6 text-gray-400" data-testid="company-plain-summary-draft">
                    {t('research.thesisWithheld.draftPlain', { version: thesis.version })}{' '}
                    {t('research.fichaSintesis.draftOutsideDecision')}
                </p>
            ) : null}
            <dl className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-3">
                {answers.map((row) => (
                    <div key={row.key}>
                        <dt className="text-sm font-medium text-teal-300">{row.question}</dt>
                        <dd className="mt-1 text-sm leading-6 text-gray-300">{row.answer}</dd>
                    </div>
                ))}
            </dl>
            <p className="mt-3 text-sm text-gray-500">
                <a className="inline-flex min-h-11 items-center underline decoration-gray-700 underline-offset-4 hover:text-teal-200 sm:min-h-0" href="#tesis-actual">
                    {summary.whatSource === 'identity' ? t('research.fichaSintesis.sourceIdentity') : t('research.plainSummary.source')}
                </a>
            </p>
        </section>
    );
}

import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';
import { ArrowRight } from 'lucide-react';

import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { publicDemoPath } from '@/lib/public/public-pages';
import type { TranslationKey } from '@/lib/i18n/t';
import { MSFT_DEMO_COMPANY, MSFT_DEMO_FIGURES } from '@/lib/demo/msft-example';

/** Clave del dato -> clave i18n completa (tipada: una etiqueta sin traducción falla en typecheck). */
const PREVIEW_LABEL_KEYS: Record<string, TranslationKey> = {
    revenue: 'landing.demoExample.figures.revenue',
    netIncome: 'landing.demoExample.figures.netIncome',
    operatingCashFlow: 'landing.demoExample.figures.operatingCashFlow',
};

/**
 * Vista previa del ejemplo público de Research (`/ejemplo`) para la landing.
 *
 * Es el ÚNICO punto de integración del carril de demo en la portada: una
 * tarjeta server-rendered con tres cifras reales del 10-K (fuente y fecha
 * visibles), el aviso honesto de lo que la demo no muestra y el enlace a la
 * ficha completa. No sustituye a `LandingMockup` (maqueta multi-dispositivo
 * pedida por Nico el 31-oct-2026): lo complementa con la muestra navegable
 * que pedía la revisión QA del 15-dic-2026.
 *
 * Las cifras vienen de `lib/demo/msft-example.ts` (SEC EDGAR, foto revisada
 * el 2026-12-15): aquí no se hardcodea ningún número.
 */
export default async function LandingResearchPreview() {
    const [t, f, locale] = await Promise.all([getT(), getFormat(), getLocale()]);
    const company = MSFT_DEMO_COMPANY;
    const headline = MSFT_DEMO_FIGURES.filter((figure) =>
        ['revenue', 'netIncome', 'operatingCashFlow'].includes(figure.labelKey),
    );
    const filed = f.formatUserDate(MSFT_DEMO_FIGURES[0].filed, { dateStyle: 'long' }, f.na);

    return (
        <section
            aria-label={t('landing.demoExample.previewKicker')}
            className="mx-auto mt-10 max-w-3xl text-left"
            data-testid="landing-research-preview"
        >
            <div className="rounded-2xl border border-teal-400/20 bg-teal-400/5 p-4 sm:p-6">
                <p className="text-base font-semibold text-teal-300">{t('landing.demoExample.previewKicker')}</p>
                <h2 className="mt-2 text-2xl font-semibold tracking-tight text-gray-100 sm:text-3xl">
                    {t('landing.demoExample.previewTitle')}
                </h2>
                <p className="mt-3 max-w-2xl text-base leading-7 text-gray-400">
                    {t('landing.demoExample.previewBody')}
                </p>

                <LocaleBoundaryLink
                    className="mt-2 inline-flex min-h-11 items-center gap-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                    href={publicDemoPath(locale)}
                >
                    {t('landing.demoExample.previewCta')}
                    <ArrowRight aria-hidden="true" className="h-4 w-4" />
                </LocaleBoundaryLink>

                <div className="mt-3 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <p className="text-base font-semibold text-gray-100">
                            {company.name} <span className="font-mono text-sm font-normal text-gray-400">{company.ticker}</span>
                        </p>
                        <p className="text-sm text-gray-400">{t('landing.demoExample.previewFiled', { date: filed })}</p>
                    </div>
                    <dl className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                        {headline.map((figure) => (
                            <div className="rounded-lg border border-gray-800/80 bg-black/20 p-3" key={figure.labelKey}>
                                <dt className="text-sm font-medium text-gray-400">
                                    {t(PREVIEW_LABEL_KEYS[figure.labelKey])}
                                </dt>
                                <dd className="mt-1 text-lg font-semibold tabular-nums text-gray-100">
                                    {f.formatMoneyCompact(figure.value, company.currency, undefined, f.na)}
                                </dd>
                            </div>
                        ))}
                    </dl>
                    <p className="mt-3 text-sm leading-6 text-gray-400">
                        <span className="mr-2 inline-flex items-center rounded-full border border-gray-700 bg-surface-2/80 px-2 py-0.5 text-sm font-semibold text-gray-400">
                            {t('landing.demoExample.noDataTag')}
                        </span>
                        {t('landing.demoExample.previewNoData')}
                    </p>
                </div>


            </div>
        </section>
    );
}

import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, ArrowRight, ExternalLink, FileText } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { InfoTip } from '@/components/ui/info-tip';
import { buttonVariants } from '@/components/ui/button';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { publicPageMetadata, resolvePublicCta } from '@/lib/public/public-pages';
import { cookies, headers } from 'next/headers';
import { readSessionWhenCookies } from '@/lib/anonymous-session';
import { getAuth } from '@/lib/better-auth/auth';
import type { TranslationKey } from '@/lib/i18n/t';
import {
    MSFT_DEMO_10Q_FILED,
    MSFT_DEMO_10Q_URL,
    MSFT_DEMO_COMPANY,
    MSFT_DEMO_DERIVED,
    MSFT_DEMO_DILUTED_SHARES,
    MSFT_DEMO_FIGURES,
    MSFT_DEMO_FILING_INDEX_URL,
    MSFT_DEMO_SHARES,
} from '@/lib/demo/msft-example';
import { cn } from '@/lib/utils';
import PublicReadingPrefs from '@/components/landing/PublicReadingPrefs';
import { EXPERIENCE_MODE_COOKIE, resolveExperienceMode } from '@/lib/ui/experience-mode';
import { resolveTextSize, TEXT_SIZE_COOKIE } from '@/lib/ui/text-size';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    // Ejemplo público y estable: indexable, como /metodologia.
    return publicPageMetadata({
        title: t('landing.demoExample.metaTitle'),
        description: t('landing.demoExample.metaDescription'),
        path: '/ejemplo',
        locale,
    });
}

const OFFICIAL_CHIP = 'border-teal-800/70 bg-teal-950/40 text-teal-300';
const CALCULATED_CHIP = 'border-sky-800/70 bg-sky-950/40 text-sky-300';

/** Clave del dato -> clave i18n completa (tipada: una etiqueta sin traducción falla en typecheck). */
const FIGURE_LABEL_KEYS: Record<string, TranslationKey> = {
    revenue: 'landing.demoExample.figures.revenue',
    grossProfit: 'landing.demoExample.figures.grossProfit',
    operatingIncome: 'landing.demoExample.figures.operatingIncome',
    netIncome: 'landing.demoExample.figures.netIncome',
    operatingCashFlow: 'landing.demoExample.figures.operatingCashFlow',
    capex: 'landing.demoExample.figures.capex',
    assets: 'landing.demoExample.figures.assets',
};

export default async function PublicExamplePage() {
    const [t, f] = await Promise.all([getT(), getFormat()]);
    // Misma detección que el shell público y Ayuda: con sesión el CTA final
    // lleva al panel, no a crear la cuenta que ya existe. Sin cookie no se
    // paga la validación; si la base de datos falla, el ejemplo se sigue
    // leyendo como público.
    const browserTestBypass =
        process.env.E2E_AUTH_BYPASS === '1' && process.env.NODE_ENV !== 'production';
    let signedIn = false;
    if (!browserTestBypass) {
        const requestHeaders = await headers();
        const session = await readSessionWhenCookies(requestHeaders, async () => {
            const auth = await getAuth().catch(() => null);
            return auth ? auth.api.getSession({ headers: requestHeaders }).catch(() => null) : null;
        });
        signedIn = Boolean(session?.user);
    }
    const cta = resolvePublicCta({ signedIn, signUpOpen: isPublicSignUpOpen() });
    // Nivel y letra sin cuenta, igual que en la portada: el ejemplo se
    // lee a la manera elegida y la elección queda en este navegador.
    const jar = await cookies();
    const initialMode = resolveExperienceMode(null, jar.get(EXPERIENCE_MODE_COOKIE)?.value);
    const initialTextSize = resolveTextSize(null, jar.get(TEXT_SIZE_COOKIE)?.value);
    const company = MSFT_DEMO_COMPANY;

    const filed10k = f.formatUserDate(MSFT_DEMO_FIGURES[0].filed, { dateStyle: 'long' }, f.na);
    const fyEnd = f.formatUserDate(MSFT_DEMO_FIGURES[0].periodEnd, { dateStyle: 'long' }, f.na);

    const unavailable = [
        {
            key: 'price',
            title: t('landing.demoExample.unavailable.price.title'),
            body: t('landing.demoExample.unavailable.price.body'),
        },
        {
            key: 'valuation',
            title: t('landing.demoExample.unavailable.valuation.title'),
            body: t('landing.demoExample.unavailable.valuation.body'),
        },
        {
            key: 'thesis',
            title: t('landing.demoExample.unavailable.thesis.title'),
            body: t('landing.demoExample.unavailable.thesis.body'),
        },
    ];

    const derived = MSFT_DEMO_DERIVED;
    const figureByKey = (labelKey: string) => MSFT_DEMO_FIGURES.find((figure) => figure.labelKey === labelKey);
    const margins = [
        { key: 'gross', label: t('landing.demoExample.marginGross'), value: derived.margins.gross },
        { key: 'operating', label: t('landing.demoExample.marginOperating'), value: derived.margins.operating },
        { key: 'net', label: t('landing.demoExample.marginNet'), value: derived.margins.net },
        { key: 'freeCashFlow', label: t('landing.demoExample.marginFreeCashFlow'), value: derived.margins.freeCashFlow },
    ];

    // Lectura Simple: las mismas cifras oficiales, en llano y legibles
    // (miles de millones, barras sobre ingresos). Nada nuevo se inventa:
    // cada número sale de MSFT_DEMO_FIGURES / MSFT_DEMO_DERIVED.
    const revenueValue = figureByKey('revenue')?.value ?? 0;
    const billions = (value: number) =>
        t('landing.demoExample.simple.billions', {
            value: f.formatNumber(value / 1_000_000_000, { maximumFractionDigits: 1 }, f.na),
        });
    const perHundred = (margin: number) =>
        f.formatNumber(margin * 100, { maximumFractionDigits: 0 }, f.na);
    const chartBars = [
        { key: 'revenue', label: t('landing.demoExample.figures.revenue'), value: revenueValue },
        { key: 'grossProfit', label: t('landing.demoExample.figures.grossProfit'), value: figureByKey('grossProfit')?.value ?? 0 },
        { key: 'operatingIncome', label: t('landing.demoExample.figures.operatingIncome'), value: figureByKey('operatingIncome')?.value ?? 0 },
        { key: 'netIncome', label: t('landing.demoExample.figures.netIncome'), value: figureByKey('netIncome')?.value ?? 0 },
        { key: 'freeCashFlow', label: t('landing.demoExample.freeCashFlow'), value: derived.freeCashFlow },
    ];
    const scenarios = [
        { key: 'down', label: t('landing.demoExample.simple.scenarioDown'), factor: 0.8 },
        { key: 'base', label: t('landing.demoExample.simple.scenarioBase'), factor: 1 },
        { key: 'up', label: t('landing.demoExample.simple.scenarioUp'), factor: 1.2 },
    ];

    return (
        <main id="content" tabIndex={-1} className="w-full">
            <article className="container mx-auto py-8 sm:py-12">
                <Link
                    className="inline-flex min-h-11 items-center gap-2 text-sm font-medium text-gray-400 hover:text-gray-200"
                    href="/"
                >
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                    {t('landing.demoExample.backToLanding')}
                </Link>

                <PublicReadingPrefs initialMode={initialMode} initialTextSize={initialTextSize} className="mt-6" />

                <header className="mt-6 border-b border-gray-800 pb-6">
                    <div className="flex flex-wrap items-center gap-2">
                        <Badge className="border-teal-700/60 text-teal-200" variant="outline">
                            {t('landing.demoExample.badge')}
                        </Badge>
                        <span
                            className={cn(
                                'inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide',
                                OFFICIAL_CHIP,
                            )}
                        >
                            {t('landing.demoExample.officialTag')}
                        </span>
                        <span className="text-sm text-gray-400">
                            {t('landing.demoExample.headerSource', { date: filed10k })}
                        </span>
                    </div>
                    <h1 className="mt-3 text-3xl font-semibold tracking-tight text-gray-50 sm:text-4xl">
                        {company.name}
                    </h1>
                    <p className="mt-1 font-mono text-sm text-gray-400">
                        {t('landing.demoExample.tickerLine')}
                    </p>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-300">
                        {t('landing.demoExample.intro')}
                    </p>
                </header>

                {/* Nivel Simple primero: qué vende, cómo gana y cómo leer
                    las cifras, antes de la tabla oficial completa. */}
                <section aria-label={t('landing.demoExample.simple.title')} className="mt-8">
                    <h2 className="flex items-center gap-1 text-xl font-semibold text-gray-100">
                        {t('landing.demoExample.simple.title')}
                        <InfoTip label={t('landing.demoExample.simple.title')}>
                            <p>{t('landing.demoExample.simple.valuationInfo')}</p>
                        </InfoTip>
                    </h2>
                    <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <h3 className="font-semibold text-gray-100">{t('landing.demoExample.simple.sellsTitle')}</h3>
                            <p className="mt-2 text-base leading-7 text-gray-300">{t('landing.demoExample.simple.sellsBody')}</p>
                        </div>
                        <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <h3 className="font-semibold text-gray-100">{t('landing.demoExample.simple.earnsTitle')}</h3>
                            <p className="mt-2 text-base leading-7 text-gray-300">{t('landing.demoExample.simple.earnsBody')}</p>
                        </div>
                    </div>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-300">
                        <span className="font-semibold text-gray-100">{t('landing.demoExample.simple.readingTitle')}. </span>
                        {t('landing.demoExample.simple.readingBody', {
                            net: perHundred(derived.margins.net),
                            fcf: perHundred(derived.margins.freeCashFlow),
                            capex: perHundred((figureByKey('capex')?.value ?? 0) / revenueValue),
                        })}
                    </p>
                    <p className="mt-2 text-sm leading-6 text-gray-400">
                        {t('landing.demoExample.simple.freshness', { end: fyEnd, filed: filed10k })}
                    </p>

                    <h3 className="mt-8 text-base font-semibold text-gray-100">{t('landing.demoExample.simple.chartTitle')}</h3>
                    <ul className="mt-3 space-y-3">
                        {chartBars.map((bar) => (
                            <li data-demo-bar={bar.key} key={bar.key}>
                                <div className="flex flex-wrap items-baseline justify-between gap-2">
                                    <span className="text-sm font-medium text-gray-300">{bar.label}</span>
                                    <span className="text-sm font-semibold tabular-nums text-gray-100">
                                        {billions(bar.value)} · {f.formatPercent(revenueValue ? bar.value / revenueValue : 0, { digits: 0 }, f.na)}
                                    </span>
                                </div>
                                <div aria-hidden="true" className="mt-1 h-3 overflow-hidden rounded-full bg-gray-800">
                                    <div
                                        className="h-full rounded-full bg-teal-500"
                                        style={{ width: `${revenueValue ? Math.min(100, (bar.value / revenueValue) * 100) : 0}%` }}
                                    />
                                </div>
                            </li>
                        ))}
                    </ul>
                    <p className="mt-2 text-sm leading-6 text-gray-400">{t('landing.demoExample.simple.chartNote')}</p>

                    <h3 className="mt-8 text-base font-semibold text-gray-100">{t('landing.demoExample.simple.scenarioTitle')}</h3>
                    <p className="mt-2 max-w-2xl text-sm leading-6 text-gray-400">{t('landing.demoExample.simple.scenarioIntro')}</p>
                    <ul className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                        {scenarios.map((scenario) => (
                            <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-demo-scenario={scenario.key} key={scenario.key}>
                                <p className="text-sm font-medium text-gray-400">{scenario.label}</p>
                                <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100">
                                    {f.formatMoney(derived.freeCashFlowPerDilutedShare * scenario.factor, company.currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 }, f.na)}
                                </p>
                            </li>
                        ))}
                    </ul>
                </section>

                <section aria-label={t('landing.demoExample.figuresTitle', { end: fyEnd })} className="mt-8">
                    <h2 className="text-xl font-semibold text-gray-100">
                        {t('landing.demoExample.figuresTitle', { end: fyEnd })}
                    </h2>
                    <ul className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        {MSFT_DEMO_FIGURES.map((figure) => {
                            const period =
                                figure.periodKind === 'duration'
                                    ? t('landing.demoExample.periodDuration', {
                                          start: f.formatUserDate(figure.periodStart ?? '', { dateStyle: 'medium' }, f.na),
                                          end: f.formatUserDate(figure.periodEnd, { dateStyle: 'medium' }, f.na),
                                      })
                                    : t('landing.demoExample.periodInstant', {
                                          end: f.formatUserDate(figure.periodEnd, { dateStyle: 'medium' }, f.na),
                                      });
                            return (
                                <li
                                    className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                    data-demo-figure={figure.labelKey}
                                    data-demo-concept={figure.concept}
                                    key={figure.labelKey}
                                >
                                    <div className="flex items-start justify-between gap-3">
                                        <p className="text-sm font-medium text-gray-400">
                                            {t(FIGURE_LABEL_KEYS[figure.labelKey])}
                                        </p>
                                        <span
                                            className={cn(
                                                'inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide',
                                                OFFICIAL_CHIP,
                                            )}
                                        >
                                            {t('landing.demoExample.officialTag')}
                                        </span>
                                    </div>
                                    <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                        {f.formatMoney(figure.value, company.currency, { maximumFractionDigits: 0 }, f.na)}
                                    </p>
                                    <p className="mt-1 text-sm text-gray-400">{period}</p>
                                    <p className="mt-1 text-sm text-gray-400">
                                        {t('landing.demoExample.filedLine', {
                                            form: figure.form,
                                            date: f.formatUserDate(figure.filed, { dateStyle: 'long' }, f.na),
                                        })}
                                    </p>
                                    <details className="mt-1">
                                        <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm font-medium text-gray-400 hover:text-gray-200">
                                            {t('landing.demoExample.conceptDetails')}
                                        </summary>
                                        <p className="break-all font-mono text-sm text-gray-400">
                                            {t('landing.demoExample.conceptLabel', { concept: figure.concept })}
                                        </p>
                                    </details>
                                    <a
                                        className="mt-2 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-teal-300 hover:text-teal-200"
                                        href={figure.sourceUrl}
                                        rel="noopener noreferrer"
                                        target="_blank"
                                    >
                                        {t('landing.demoExample.sourceLink')}
                                        <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                                    </a>
                                </li>
                            );
                        })}
                        <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-demo-figure="dilutedShares">
                            <div className="flex items-start justify-between gap-3">
                                <p className="text-sm font-medium text-gray-400">
                                    {t('landing.demoExample.dilutedSharesTitle')}
                                </p>
                                <span
                                    className={cn(
                                        'inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide',
                                        OFFICIAL_CHIP,
                                    )}
                                >
                                    {t('landing.demoExample.officialTag')}
                                </span>
                            </div>
                            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                {t('landing.demoExample.dilutedSharesValue', {
                                    value: f.formatNumber(MSFT_DEMO_DILUTED_SHARES.valueMillions, { useGrouping: 'always', maximumFractionDigits: 0 }, f.na),
                                })}
                            </p>
                            <p className="mt-1 text-sm text-gray-400">
                                {t('landing.demoExample.dilutedSharesNote', {
                                    date: f.formatUserDate(MSFT_DEMO_DILUTED_SHARES.filed, { dateStyle: 'long' }, f.na),
                                    start: f.formatUserDate(MSFT_DEMO_DILUTED_SHARES.periodStart, { dateStyle: 'medium' }, f.na),
                                    end: f.formatUserDate(MSFT_DEMO_DILUTED_SHARES.periodEnd, { dateStyle: 'medium' }, f.na),
                                })}
                            </p>
                            <details className="mt-1">
                                <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm font-medium text-gray-400 hover:text-gray-200">
                                    {t('landing.demoExample.conceptDetails')}
                                </summary>
                                <p className="break-all font-mono text-sm text-gray-400">
                                    {t('landing.demoExample.conceptLabel', { concept: MSFT_DEMO_DILUTED_SHARES.concept })}
                                </p>
                            </details>
                            <a
                                className="mt-2 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-teal-300 hover:text-teal-200"
                                href={MSFT_DEMO_DILUTED_SHARES.sourceUrl}
                                rel="noopener noreferrer"
                                target="_blank"
                            >
                                {t('landing.demoExample.sourceLink')}
                                <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                            </a>
                        </li>
                        <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-demo-figure="shares">
                            <div className="flex items-start justify-between gap-3">
                                <p className="text-sm font-medium text-gray-400">
                                    {t('landing.demoExample.sharesTitle')}
                                </p>
                                <span
                                    className={cn(
                                        'inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide',
                                        OFFICIAL_CHIP,
                                    )}
                                >
                                    {t('landing.demoExample.officialTag')}
                                </span>
                            </div>
                            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                {t('landing.demoExample.sharesValue', {
                                    value: f.formatNumber(MSFT_DEMO_SHARES.value, { useGrouping: 'always', maximumFractionDigits: 0 }, f.na),
                                })}
                            </p>
                            <p className="mt-1 text-sm text-gray-400">
                                {t('landing.demoExample.sharesNote', {
                                    date: f.formatUserDate(MSFT_DEMO_SHARES.filed, { dateStyle: 'long' }, f.na),
                                    asOf: f.formatUserDate(MSFT_DEMO_SHARES.asOf, { dateStyle: 'long' }, f.na),
                                    millions: f.formatNumber(MSFT_DEMO_SHARES.value / 1_000_000, { maximumFractionDigits: 1 }, f.na),
                                })}
                            </p>
                            <details className="mt-1">
                                <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm font-medium text-gray-400 hover:text-gray-200">
                                    {t('landing.demoExample.conceptDetails')}
                                </summary>
                                <p className="break-all font-mono text-sm text-gray-400">
                                    {t('landing.demoExample.conceptLabel', { concept: MSFT_DEMO_SHARES.concept })}
                                </p>
                            </details>
                            <a
                                className="mt-2 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-teal-300 hover:text-teal-200"
                                href={MSFT_DEMO_SHARES.sourceUrl}
                                rel="noopener noreferrer"
                                target="_blank"
                            >
                                {t('landing.demoExample.sourceLink')}
                                <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                            </a>
                        </li>
                    </ul>
                </section>

                <section aria-label={t('landing.demoExample.derivedTitle')} className="mt-10">
                    <h2 className="text-xl font-semibold text-gray-100">
                        {t('landing.demoExample.derivedTitle')}
                    </h2>
                    <p className="mt-2 max-w-2xl text-sm leading-6 text-gray-400">
                        {t('landing.demoExample.derivedIntro')}
                    </p>
                    <ul className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-demo-derived="freeCashFlow">
                            <div className="flex items-start justify-between gap-3">
                                <p className="text-sm font-medium text-gray-400">
                                    {t('landing.demoExample.freeCashFlow')}
                                </p>
                                <span
                                    className={cn(
                                        'inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide',
                                        CALCULATED_CHIP,
                                    )}
                                >
                                    {t('landing.demoExample.calculatedTag')}
                                </span>
                            </div>
                            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                {f.formatMoney(derived.freeCashFlow, company.currency, { maximumFractionDigits: 0 }, f.na)}
                            </p>
                            <p className="mt-1 text-sm leading-6 text-gray-400">
                                {t('landing.demoExample.freeCashFlowFormula', {
                                    operatingCashFlow: f.formatMoney(figureByKey('operatingCashFlow')?.value, company.currency, { maximumFractionDigits: 0 }, f.na),
                                    capex: f.formatMoney(figureByKey('capex')?.value, company.currency, { maximumFractionDigits: 0 }, f.na),
                                    start: f.formatUserDate(derived.periodStart, { dateStyle: 'medium' }, f.na),
                                    end: f.formatUserDate(derived.periodEnd, { dateStyle: 'medium' }, f.na),
                                })}
                            </p>
                        </li>
                        <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-demo-derived="freeCashFlowPerDilutedShare">
                            <div className="flex items-start justify-between gap-3">
                                <p className="text-sm font-medium text-gray-400">
                                    {t('landing.demoExample.freeCashFlowPerDilutedShare')}
                                </p>
                                <span
                                    className={cn(
                                        'inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide',
                                        CALCULATED_CHIP,
                                    )}
                                >
                                    {t('landing.demoExample.calculatedTag')}
                                </span>
                            </div>
                            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                {f.formatMoney(derived.freeCashFlowPerDilutedShare, company.currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 }, f.na)}
                            </p>
                            <p className="mt-1 text-sm leading-6 text-gray-400">
                                {t('landing.demoExample.perDilutedShareNote')}
                            </p>
                        </li>
                    </ul>
                    <h3 className="mt-6 text-base font-semibold text-gray-100">
                        {t('landing.demoExample.marginsTitle')}
                    </h3>
                    <ul className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                        {margins.map((margin) => (
                            <li
                                className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                data-demo-margin={margin.key}
                                key={margin.key}
                            >
                                <p className="text-sm font-medium text-gray-400">{margin.label}</p>
                                <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100">
                                    {f.formatPercent(margin.value, { digits: 1 }, f.na)}
                                </p>
                            </li>
                        ))}
                    </ul>
                    <p className="mt-3 text-sm leading-6 text-gray-400">
                        {t('landing.demoExample.marginsNote')}
                    </p>
                    <p className="mt-2 text-sm leading-6 text-gray-400">
                        {t('landing.demoExample.dcfNote')}
                    </p>
                </section>

                {/* Lo que el ejemplo no incluye, tras la (i): tres tarjetas
                    «Sin datos» ocupaban una sección entera sin aportar cifra. */}
                <section aria-label={t('landing.demoExample.unavailableTitle')} className="mt-10">
                    <h2 className="flex items-center gap-1 text-xl font-semibold text-gray-100">
                        {t('landing.demoExample.unavailableTitle')}
                        <InfoTip label={t('landing.demoExample.unavailableTitle')}>
                            {unavailable.map((item) => (
                                <div data-demo-unavailable={item.key} key={item.key}>
                                    <p className="font-semibold text-gray-100">
                                        {item.title} · {t('landing.demoExample.noDataTag')}
                                    </p>
                                    <p>{item.body}</p>
                                </div>
                            ))}
                        </InfoTip>
                    </h2>
                </section>

                <section aria-label={t('landing.demoExample.sourcesTitle')} className="mt-10">
                    <h2 className="flex items-center gap-1 text-xl font-semibold text-gray-100">
                        {t('landing.demoExample.sourcesTitle')}
                        <InfoTip label={t('landing.demoExample.sourcesTitle')}>
                            <p>{t('landing.demoExample.disclaimer')}</p>
                        </InfoTip>
                    </h2>
                    <ul className="mt-4 space-y-3">
                        <li className="flex items-start gap-3 rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <FileText aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-teal-300" />
                            <div>
                                <p className="text-sm text-gray-200">
                                    {t('landing.demoExample.sources10k', { date: filed10k })}
                                </p>
                                <a
                                    className="mt-1 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-teal-300 hover:text-teal-200"
                                    href={MSFT_DEMO_FIGURES[0].sourceUrl}
                                    rel="noopener noreferrer"
                                    target="_blank"
                                >
                                    {t('landing.demoExample.sourcesOpenSec')}
                                    <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                                </a>
                            </div>
                        </li>
                        <li className="flex items-start gap-3 rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <FileText aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-teal-300" />
                            <div>
                                <p className="text-sm text-gray-200">
                                    {t('landing.demoExample.sources10q', {
                                        date: f.formatUserDate(MSFT_DEMO_10Q_FILED, { dateStyle: 'long' }, f.na),
                                    })}
                                </p>
                                <a
                                    className="mt-1 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-teal-300 hover:text-teal-200"
                                    href={MSFT_DEMO_10Q_URL}
                                    rel="noopener noreferrer"
                                    target="_blank"
                                >
                                    {t('landing.demoExample.sourcesOpenSec')}
                                    <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                                </a>
                            </div>
                        </li>
                        <li className="flex items-start gap-3 rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <FileText aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-teal-300" />
                            <div>
                                <p className="text-sm text-gray-200">{t('landing.demoExample.sourcesIndex')}</p>
                                <a
                                    className="mt-1 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-teal-300 hover:text-teal-200"
                                    href={MSFT_DEMO_FILING_INDEX_URL}
                                    rel="noopener noreferrer"
                                    target="_blank"
                                >
                                    {t('landing.demoExample.sourcesOpenSec')}
                                    <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                                </a>
                            </div>
                        </li>
                    </ul>
                </section>


                <div className="mt-8 flex flex-col items-stretch gap-3 sm:flex-row sm:items-center">
                    <Link
                        className={cn(buttonVariants({ size: 'lg' }), 'bg-primary text-primary-foreground hover:bg-primary/90')}
                        href={cta.href}
                    >
                        {t(cta.labelKey)}
                        <ArrowRight aria-hidden="true" className="ml-2 h-4 w-4" />
                    </Link>
                    <Link
                        className="inline-flex min-h-11 items-center justify-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                        href="/metodologia"
                    >
                        {t('landing.demoExample.ctaMethodology')}
                    </Link>
                </div>
            </article>
        </main>
    );
}

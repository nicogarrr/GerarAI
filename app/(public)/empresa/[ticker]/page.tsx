import type { Metadata } from 'next';
import Link from 'next/link';
import { headers } from 'next/headers';
import { notFound } from 'next/navigation';

import { Badge } from '@/components/ui/badge';
import { InfoTip } from '@/components/ui/info-tip';
import { buttonVariants } from '@/components/ui/button';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import { isPublicSignedIn } from '@/lib/auth/public-session';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { MSFT_DEMO_DERIVED, MSFT_DEMO_FIGURES } from '@/lib/demo/msft-example';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import type { TranslationKey } from '@/lib/i18n/t';
import {
    findPublicCompany,
    PUBLIC_COMPANIES,
    publicCompanyPath,
} from '@/lib/public/public-companies';
import { publicNavHref, publicPageMetadata, resolvePublicCta } from '@/lib/public/public-pages';
import { cn } from '@/lib/utils';

/**
 * Ficha pública de empresa (`/empresa/[ticker]`), indexable sin sesión.
 *
 * Solo existe para el subconjunto curado de `lib/public/public-companies.ts`:
 * cualquier otro ticker es un 404 público, no una página fina generada en
 * masa ni una puerta a `/research/[ticker]`, que sigue tras sesión.
 *
 * Sin prerender de parámetros: con el layout
 * público dinámico (sesión e i18n por petición), el shell estático del
 * ticker desconocido salía vacío en el HTML inicial (retest 2026-12-15,
 * /empresa/XXXX). Renderizando por petición, el `notFound()` de abajo
 * sirve el límite (public)/not-found con su contenido en SSR.
 *
 * Sustancia específica por compañía (qué vende, cómo gana, qué vigilar,
 * en `landing.publicCompany.companies.*`): antes las cinco fichas eran la
 * misma plantilla con el nombre cambiado (auditoría 2026-12-16). Solo
 * MSFT muestra cifras, las del ejemplo SEC ya verificado; cotización,
 * valoración y tesis exigen fuente, fecha y supuestos, y esta página no
 * los publica sin cuenta: ese límite va tras la (i), no como sección.
 * La metadata (canónico y tarjeta social de ESTA ficha) sale de
 * `publicPageMetadata`, como el resto de páginas públicas; el origen
 * absoluto lo pone `metadataBase` (gerarai.es en producción).
 */

export const dynamic = 'force-dynamic';

type PageProps = { params: Promise<{ ticker: string }> };

/** Copia específica de cada ficha curada (tipada: sin traducción, no compila). */
const COMPANY_COPY_KEYS: Record<
    string,
    { sells: TranslationKey; earns: TranslationKey; watch: TranslationKey }
> = {
    MSFT: {
        sells: 'landing.publicCompany.companies.MSFT.sells',
        earns: 'landing.publicCompany.companies.MSFT.earns',
        watch: 'landing.publicCompany.companies.MSFT.watch',
    },
    UBER: {
        sells: 'landing.publicCompany.companies.UBER.sells',
        earns: 'landing.publicCompany.companies.UBER.earns',
        watch: 'landing.publicCompany.companies.UBER.watch',
    },
    ASTS: {
        sells: 'landing.publicCompany.companies.ASTS.sells',
        earns: 'landing.publicCompany.companies.ASTS.earns',
        watch: 'landing.publicCompany.companies.ASTS.watch',
    },
    NVDA: {
        sells: 'landing.publicCompany.companies.NVDA.sells',
        earns: 'landing.publicCompany.companies.NVDA.earns',
        watch: 'landing.publicCompany.companies.NVDA.watch',
    },
    BN: {
        sells: 'landing.publicCompany.companies.BN.sells',
        earns: 'landing.publicCompany.companies.BN.earns',
        watch: 'landing.publicCompany.companies.BN.watch',
    },
};

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
    const { ticker } = await params;
    const company = findPublicCompany(ticker);
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    if (!company) {
        return { robots: { index: false, follow: false } };
    }
    return publicPageMetadata({
        title: t('landing.publicCompany.metaTitle', {
            name: company.name,
            ticker: company.ticker,
        }),
        description: t('landing.publicCompany.metaDescription', {
            name: company.name,
            ticker: company.ticker,
            sells: t(COMPANY_COPY_KEYS[company.ticker].sells),
        }),
        path: publicCompanyPath(company.ticker),
        locale,
    });
}

export default async function PublicCompanyPage({ params }: PageProps) {
    const { ticker } = await params;
    const company = findPublicCompany(ticker);
    if (!company) notFound();

    const [t, f, signedIn, locale, requestHeaders] = await Promise.all([getT(), getFormat(), isPublicSignedIn(), getLocale(), headers()]);
    const requested = requestHeaders.get(REQUESTED_PATH_HEADER) ?? '';
    const navHref = (href: string) => publicNavHref(href, locale, requested);
    const copy = COMPANY_COPY_KEYS[company.ticker];
    const cta = resolvePublicCta({ signedIn, signUpOpen: isPublicSignUpOpen() });
    const others = PUBLIC_COMPANIES.filter((other) => other.ticker !== company.ticker);

    const analysis = [
        {
            key: 'moat',
            title: t('landing.publicCompany.moatTitle'),
            body: t('landing.publicCompany.moatBody'),
        },
        {
            key: 'valuation',
            title: t('landing.publicCompany.valuationTitle'),
            body: t('landing.publicCompany.valuationBody'),
        },
        {
            key: 'sources',
            title: t('landing.publicCompany.sourcesTitle'),
            body: t('landing.publicCompany.sourcesBody'),
        },
        {
            key: 'risks',
            title: t('landing.publicCompany.risksTitle'),
            body: t('landing.publicCompany.risksBody'),
        },
    ];

    return (
        <main id="content" tabIndex={-1} className="w-full">
            <article className="container mx-auto max-w-3xl py-8 sm:py-12">
                <header className="border-b border-gray-800 pb-6">
                    <Badge className="border-teal-700/60 text-teal-200" variant="outline">
                        {t('landing.publicCompany.badge')}
                    </Badge>
                    <h1 className="mt-3 text-3xl font-semibold tracking-tight text-gray-50 sm:text-4xl">
                        {company.name}
                    </h1>
                    <p className="mt-1 font-mono text-sm text-gray-400">{company.ticker}</p>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-300">
                        {t('landing.publicCompany.intro', { sells: t(copy.sells) })}
                    </p>
                </header>

                <section aria-label={t('landing.publicCompany.businessTitle', { name: company.name })} className="mt-8">
                    <h2 className="text-xl font-semibold text-gray-100">
                        {t('landing.publicCompany.businessTitle', { name: company.name })}
                    </h2>
                    <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        {[
                            { key: 'earns', title: t('landing.publicCompany.earnsTitle'), body: t(copy.earns) },
                            { key: 'watch', title: t('landing.publicCompany.watchTitle'), body: t(copy.watch) },
                        ].map((item) => (
                            <div className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-company-copy={item.key} key={item.key}>
                                <h3 className="font-semibold text-gray-100">{item.title}</h3>
                                <p className="mt-2 text-base leading-7 text-gray-300">{item.body}</p>
                            </div>
                        ))}
                    </div>
                </section>

                {company.hasPublicExample ? (
                    <section aria-label={t('landing.publicCompany.figuresTitle')} className="mt-10">
                        <h2 className="text-xl font-semibold text-gray-100">
                            {t('landing.publicCompany.figuresTitle')}
                        </h2>
                        <p className="mt-2 text-sm leading-6 text-gray-400">
                            {t('landing.publicCompany.figuresBody', {
                                end: f.formatUserDate(MSFT_DEMO_FIGURES[0].periodEnd, { dateStyle: 'long' }, f.na),
                                filed: f.formatUserDate(MSFT_DEMO_FIGURES[0].filed, { dateStyle: 'long' }, f.na),
                            })}
                        </p>
                        <ul className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
                            {[
                                {
                                    key: 'revenue',
                                    label: t('landing.publicCompany.figureRevenue'),
                                    value: t('landing.publicCompany.billions', {
                                        value: f.formatNumber((MSFT_DEMO_FIGURES.find((figure) => figure.labelKey === 'revenue')?.value ?? 0) / 1_000_000_000, { maximumFractionDigits: 1 }, f.na),
                                    }),
                                },
                                {
                                    key: 'netIncome',
                                    label: t('landing.publicCompany.figureNet'),
                                    value: t('landing.publicCompany.billions', {
                                        value: f.formatNumber((MSFT_DEMO_FIGURES.find((figure) => figure.labelKey === 'netIncome')?.value ?? 0) / 1_000_000_000, { maximumFractionDigits: 1 }, f.na),
                                    }),
                                },
                                {
                                    key: 'freeCashFlow',
                                    label: t('landing.publicCompany.figureFcf'),
                                    value: t('landing.publicCompany.billions', {
                                        value: f.formatNumber(MSFT_DEMO_DERIVED.freeCashFlow / 1_000_000_000, { maximumFractionDigits: 1 }, f.na),
                                    }),
                                },
                                {
                                    key: 'freeCashFlowPerShare',
                                    label: t('landing.publicCompany.figureFcfPerShare'),
                                    value: f.formatMoney(MSFT_DEMO_DERIVED.freeCashFlowPerDilutedShare, MSFT_DEMO_DERIVED.currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 }, f.na),
                                },
                            ].map((figure) => (
                                <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-company-figure={figure.key} key={figure.key}>
                                    <p className="text-sm font-medium text-gray-400">{figure.label}</p>
                                    <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100">{figure.value}</p>
                                </li>
                            ))}
                        </ul>
                    </section>
                ) : null}

                <section aria-label={t('landing.publicCompany.analysisTitle')} className="mt-10">
                    <h2 className="flex items-center gap-1 text-xl font-semibold text-gray-100">
                        {t('landing.publicCompany.analysisTitle')}
                        <InfoTip label={t('landing.publicCompany.scopeTitle')}>
                            <p className="font-semibold text-gray-100">{t('landing.publicCompany.scopeTitle')}</p>
                            <p>{t('landing.publicCompany.scopeBody', { ticker: company.ticker })}</p>
                        </InfoTip>
                    </h2>
                    <ul className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        {analysis.map((item) => (
                            <li
                                className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                key={item.key}
                            >
                                <h3 className="font-semibold text-gray-100">{item.title}</h3>
                                <p className="mt-2 text-sm leading-6 text-gray-300">{item.body}</p>
                            </li>
                        ))}
                    </ul>
                </section>

                <section aria-label={t('landing.publicCompany.exampleTitle')} className="mt-10">
                    <h2 className="text-xl font-semibold text-gray-100">
                        {t('landing.publicCompany.exampleTitle')}
                    </h2>
                    <p className="mt-3 max-w-2xl leading-7 text-gray-300">
                        {company.hasPublicExample
                            ? t('landing.publicCompany.exampleBodyOwn')
                            : t('landing.publicCompany.exampleBody')}
                    </p>
                    <div className="mt-4 flex flex-wrap gap-3">
                        <Link className={cn(buttonVariants({ size: 'lg' }), 'min-h-11')} href={navHref('/ejemplo')}>
                            {t('landing.publicCompany.exampleCta')}
                        </Link>
                        <Link
                            className={cn(buttonVariants({ size: 'lg', variant: 'outline' }), 'min-h-11')}
                            href={navHref('/metodologia')}
                        >
                            {t('landing.demoExample.ctaMethodology')}
                        </Link>
                    </div>
                </section>

                <section aria-label={t('landing.publicCompany.othersTitle')} className="mt-10">
                    <h2 className="text-xl font-semibold text-gray-100">
                        {t('landing.publicCompany.othersTitle')}
                    </h2>
                    <ul className="mt-4 flex flex-wrap gap-2">
                        {others.map((other) => (
                            <li key={other.ticker}>
                                <Link
                                    className="inline-flex min-h-11 items-center rounded-full border border-gray-700 px-4 text-sm font-medium text-gray-200 hover:border-teal-700 hover:text-teal-200"
                                    href={navHref(publicCompanyPath(other.ticker))}
                                >
                                    {other.name} ({other.ticker})
                                </Link>
                            </li>
                        ))}
                    </ul>
                </section>

                <footer className="mt-10 border-t border-gray-800 pt-6">
                    <p className="max-w-2xl leading-7 text-gray-300">
                        {t('landing.publicCompany.ctaBody', { ticker: company.ticker })}
                    </p>
                    <div className="mt-4 flex flex-wrap gap-3">
                        <Link className={cn(buttonVariants({ size: 'lg' }), 'min-h-11')} href={signedIn ? cta.href : navHref(cta.href)}>
                            {t(cta.labelKey)}
                        </Link>
                        {!signedIn ? (
                            <Link
                                className={cn(buttonVariants({ size: 'lg', variant: 'outline' }), 'min-h-11')}
                                href={navHref('/sign-in')}
                            >
                                {t('landing.header.signIn')}
                            </Link>
                        ) : null}
                    </div>
                    <p className="mt-6 text-sm text-gray-400">
                        {t('landing.publicCompany.disclaimer')}
                    </p>
                </footer>
            </article>
        </main>
    );
}

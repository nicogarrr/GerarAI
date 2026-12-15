import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';

import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { isPublicSignedIn } from '@/lib/auth/public-session';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { getLocale, getT } from '@/lib/i18n/server';
import {
    findPublicCompany,
    PUBLIC_COMPANIES,
    publicCompanyPath,
} from '@/lib/public/public-companies';
import { publicPageMetadata, resolvePublicCta } from '@/lib/public/public-pages';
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
 * Sin cifras propias: cotización, valoración y tesis exigen fuente, fecha
 * y supuestos, y esta página no los publica sin cuenta. Lo que sí hace es
 * declarar qué analiza GerarAI (foso, valoración por escenarios, fuentes,
 * riesgos) y enlazar la metodología y el ejemplo público con datos SEC.
 * La metadata (canónico y tarjeta social de ESTA ficha) sale de
 * `publicPageMetadata`, como el resto de páginas públicas; el origen
 * absoluto lo pone `metadataBase` (gerarai.es en producción).
 */

export const dynamic = 'force-dynamic';

type PageProps = { params: Promise<{ ticker: string }> };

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
        }),
        path: publicCompanyPath(company.ticker),
        locale,
    });
}

export default async function PublicCompanyPage({ params }: PageProps) {
    const { ticker } = await params;
    const company = findPublicCompany(ticker);
    if (!company) notFound();

    const [t, signedIn] = await Promise.all([getT(), isPublicSignedIn()]);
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
                        {t('landing.publicCompany.intro', {
                            name: company.name,
                            ticker: company.ticker,
                        })}
                    </p>
                </header>

                <section aria-label={t('landing.publicCompany.scopeTitle')} className="mt-8">
                    <h2 className="text-xl font-semibold text-gray-100">
                        {t('landing.publicCompany.scopeTitle')}
                    </h2>
                    <p className="mt-3 max-w-2xl leading-7 text-gray-300">
                        {t('landing.publicCompany.scopeBody', { ticker: company.ticker })}
                    </p>
                </section>

                <section aria-label={t('landing.publicCompany.analysisTitle')} className="mt-10">
                    <h2 className="text-xl font-semibold text-gray-100">
                        {t('landing.publicCompany.analysisTitle')}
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
                        <Link className={cn(buttonVariants({ size: 'lg' }), 'min-h-11')} href="/ejemplo">
                            {t('landing.publicCompany.exampleCta')}
                        </Link>
                        <Link
                            className={cn(buttonVariants({ size: 'lg', variant: 'outline' }), 'min-h-11')}
                            href="/metodologia"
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
                                    href={publicCompanyPath(other.ticker)}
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
                        <Link className={cn(buttonVariants({ size: 'lg' }), 'min-h-11')} href={cta.href}>
                            {t(cta.labelKey)}
                        </Link>
                        {!signedIn ? (
                            <Link
                                className={cn(buttonVariants({ size: 'lg', variant: 'outline' }), 'min-h-11')}
                                href="/sign-in"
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

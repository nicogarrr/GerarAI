import Link from 'next/link';
import type { Metadata } from 'next';
import { ArrowRight, BellRing, Briefcase, Compass, FileSearch, Library, ShieldCheck, Target } from 'lucide-react';

import LandingMockup from '@/components/landing/LandingMockup';
import { Button } from '@/components/ui/button';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { getLocale, getT } from '@/lib/i18n/server';

/**
 * Metadatos de la landing.
 *
 * Viven aquí y la página los reexporta: `app/(public)/page.tsx` es
 * `export { default, metadata } from '@/components/landing/PublicLanding'`.
 * El título no incluye la marca porque la plantilla de `app/layout.tsx` ya
 * añade «| GerarAI».
 */
export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    const locale = await getLocale();
    return {
        title: t('landing.hero.metaTitle'),
        description: t('landing.hero.metaDescription'),
        alternates: { canonical: '/' },
        openGraph: {
            type: 'website',
            locale: locale === 'en' ? 'en_US' : 'es_ES',
            siteName: 'GerarAI',
            title: t('landing.hero.ogTitle'),
            description: t('landing.hero.ogDescription'),
        },
    };
}

export default async function PublicLanding() {
    const t = await getT();
    const signUpOpen = isPublicSignUpOpen();
    const features = [
        { icon: FileSearch, title: t('landing.product.features.research.title'), body: t('landing.product.features.research.body') },
        { icon: Briefcase, title: t('landing.product.features.portfolio.title'), body: t('landing.product.features.portfolio.body') },
        { icon: Target, title: t('landing.product.features.plan.title'), body: t('landing.product.features.plan.body') },
        { icon: BellRing, title: t('landing.product.features.alerts.title'), body: t('landing.product.features.alerts.body') },
        { icon: Compass, title: t('landing.product.features.discovery.title'), body: t('landing.product.features.discovery.body') },
        { icon: Library, title: t('landing.product.features.library.title'), body: t('landing.product.features.library.body') },
    ];

    return (
        <main id="content" tabIndex={-1} className="w-full overflow-x-clip">
            <section className="container pb-16 pt-10 text-left sm:pb-28 sm:pt-20 sm:text-center">
                <p className="inline-flex max-w-full items-center gap-2 rounded-full border border-teal-400/30 bg-teal-400/10 px-4 py-2 text-xs font-semibold uppercase leading-5 tracking-[0.16em] text-teal-300 sm:tracking-[0.2em]">
                    {t('landing.hero.kicker')}
                </p>
                <h1 className="mx-auto mt-4 max-w-3xl text-balance text-[clamp(2.5rem,5.5vw,4.25rem)] font-semibold leading-[1.08] tracking-[-0.02em] text-gray-100 sm:mt-6">
                    {t('landing.hero.titlePre')}<span className="italic text-teal-300" style={{ fontFamily: "var(--font-editorial), Georgia, serif" }}>{t('landing.hero.titleHighlight')}</span>{t('landing.hero.titlePost')}
                </h1>
                <p className="mx-auto mt-5 max-w-2xl text-base leading-7 text-gray-500 sm:mt-6 sm:text-balance sm:text-lg sm:leading-8">
                    {t('landing.hero.subtitle')}
                </p>
                <div className="mt-7 flex flex-col items-stretch gap-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-center">
                    {signUpOpen ? (
                        <Button asChild size="lg">
                            <Link href="/sign-up">
                                {t('landing.hero.ctaStart')}
                                <ArrowRight aria-hidden="true" />
                            </Link>
                        </Button>
                    ) : (
                        <Button asChild size="lg">
                            <Link href="/sign-up">
                                {t('landing.hero.ctaAccess')}
                                <ArrowRight aria-hidden="true" />
                            </Link>
                        </Button>
                    )}
                    <Button asChild size="lg" variant="outline">
                        <Link href="/metodologia">{t('landing.hero.ctaMethodology')}</Link>
                    </Button>
                </div>

                <LandingMockup />

                <p className="mx-auto mt-16 max-w-xl text-xs text-gray-500">
                    {t('landing.hero.caption')}
                </p>
            </section>

            <section className="border-y border-gray-800/60 bg-surface-1/40 py-16 sm:py-24">
                <div className="container">
                    <p className="text-xs font-semibold uppercase tracking-[0.16em] text-teal-300">{t('landing.product.kicker')}</p>
                    <h2 className="mt-3 max-w-3xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">
                        {t('landing.product.title')}
                    </h2>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.subtitle')}</p>
                    <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                        {features.map(({ icon: Icon, title, body }) => (
                            <article className="rounded-2xl border border-gray-800 bg-black/20 p-5" key={title}>
                                <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-teal-400/20 bg-teal-400/10 text-teal-300">
                                    <Icon aria-hidden="true" className="h-5 w-5" />
                                </span>
                                <h3 className="mt-4 text-lg font-semibold text-gray-100">{title}</h3>
                                <p className="mt-2 text-sm leading-6 text-gray-400">{body}</p>
                            </article>
                        ))}
                    </div>
                </div>
            </section>

            <section className="py-16 sm:py-24">
                <div className="container grid gap-8 lg:grid-cols-[1.1fr_1fr] lg:items-start">
                    <div>
                        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-teal-300">{t('landing.product.transparency.kicker')}</p>
                        <h2 className="mt-3 max-w-2xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">{t('landing.product.transparency.title')}</h2>
                        <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.transparency.body')}</p>
                        <Link className="mt-6 inline-flex min-h-11 items-center gap-2 text-sm font-medium text-teal-300 hover:text-teal-200" href="/metodologia">
                            {t('landing.product.transparency.cta')} <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </Link>
                    </div>
                    <div className="grid gap-3">
                        <div className="rounded-2xl border border-gray-800 bg-black/20 p-5">
                            <span className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-teal-300"><ShieldCheck aria-hidden="true" className="h-4 w-4" />OFICIAL</span>
                            <p className="mt-2 text-sm leading-6 text-gray-400">{t('landing.product.transparency.official')}</p>
                        </div>
                        <div className="rounded-2xl border border-gray-800 bg-black/20 p-5">
                            <span className="text-xs font-semibold uppercase tracking-[0.14em] text-amber-300">INFERIDO</span>
                            <p className="mt-2 text-sm leading-6 text-gray-400">{t('landing.product.transparency.inferred')}</p>
                        </div>
                        <div className="rounded-2xl border border-gray-800 bg-black/20 p-5">
                            <span className="text-xs font-semibold uppercase tracking-[0.14em] text-gray-400">SIN_DATOS</span>
                            <p className="mt-2 text-sm leading-6 text-gray-400">{t('landing.product.transparency.missing')}</p>
                        </div>
                    </div>
                </div>
            </section>

            <section className="border-t border-gray-800/60 py-16 sm:py-24">
                <div className="container rounded-3xl border border-teal-400/20 bg-teal-400/5 p-6 text-center sm:p-10">
                    <p className="text-xs font-semibold uppercase tracking-[0.16em] text-teal-300">{t('landing.product.access.kicker')}</p>
                    <h2 className="mx-auto mt-3 max-w-2xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">{t('landing.product.access.title')}</h2>
                    <p className="mx-auto mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.access.body')}</p>
                    <div className="mt-7 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:flex-wrap sm:items-center">
                        <Button asChild size="lg">
                            <Link href="/sign-up">{signUpOpen ? t('landing.hero.ctaStart') : t('landing.hero.ctaAccess')}<ArrowRight aria-hidden="true" /></Link>
                        </Button>
                        <Button asChild size="lg" variant="outline">
                            <Link href="/metodologia">{t('landing.product.access.methodology')}</Link>
                        </Button>
                    </div>
                    <p className="mx-auto mt-5 max-w-2xl text-xs leading-5 text-gray-500">{t('landing.product.access.note')}</p>
                </div>
            </section>
        </main>
    );
}

import Link from 'next/link';
import type { Metadata } from 'next';
import { ArrowRight, BellRing, Briefcase, Compass, FileSearch, Library, Target } from 'lucide-react';

import LandingMockup from '@/components/landing/LandingMockup';
import { LandingGlassBadge, LandingGlassButton, LandingGlassCard } from '@/components/landing/LandingGlass';
import { isPricingPageEnabled } from '@/lib/config/pricing';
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

/**
 * Acentos Liquid Glass (piloto, dic-2026): el cristal vive solo en los
 * controles y las tarjetas de esta landing pública — CTAs (GlassButton),
 * tarjetas de características y de transparencia (GlassCard) y las
 * etiquetas cortas OFICIAL/INFERIDO/SIN_DATOS (GlassBadge). Los archivos de
 * `components/liquid-glass/` son verbatim del registro (MIT): se tocan solo
 * props y className. Sin WebGL2 todo cae a CSS plano, que es el diseño base.
 * A18: el cristal se carga diferido (LandingGlass); la primera carga pinta
 * ese CSS plano y el motor WebGL (66,3 KB gzip) ya no viaja en la portada.
 */
export default async function PublicLanding() {
    const t = await getT();
    const signUpOpen = isPublicSignUpOpen();
    const showPricing = isPricingPageEnabled();
    const features = [
        { icon: FileSearch, title: t('landing.product.features.research.title'), body: t('landing.product.features.research.body') },
        { icon: Briefcase, title: t('landing.product.features.portfolio.title'), body: t('landing.product.features.portfolio.body') },
        { icon: Target, title: t('landing.product.features.plan.title'), body: t('landing.product.features.plan.body') },
        { icon: BellRing, title: t('landing.product.features.alerts.title'), body: t('landing.product.features.alerts.body') },
        { icon: Compass, title: t('landing.product.features.discovery.title'), body: t('landing.product.features.discovery.body') },
        { icon: Library, title: t('landing.product.features.library.title'), body: t('landing.product.features.library.body') },
    ];
    const journeySteps = [
        { title: t('landing.journey.steps.s1.title'), body: t('landing.journey.steps.s1.body') },
        { title: t('landing.journey.steps.s2.title'), body: t('landing.journey.steps.s2.body') },
        { title: t('landing.journey.steps.s3.title'), body: t('landing.journey.steps.s3.body') },
        { title: t('landing.journey.steps.s4.title'), body: t('landing.journey.steps.s4.body') },
    ];
    const ctaLabel = signUpOpen ? t('landing.hero.ctaStart') : t('landing.hero.ctaAccess');
    const transparency = [
        { tag: t('landing.product.transparency.tagOfficial'), badgeClass: 'text-teal-300', body: t('landing.product.transparency.official') },
        { tag: t('landing.product.transparency.tagEstimated'), badgeClass: 'text-amber-300', body: t('landing.product.transparency.inferred') },
        { tag: t('landing.product.transparency.tagMissing'), badgeClass: 'text-gray-400', body: t('landing.product.transparency.missing') },
    ];

    return (
        <main id="content" tabIndex={-1} className="w-full overflow-x-clip">
            <section className="container pb-16 pt-10 text-left sm:pb-28 sm:pt-20 sm:text-center">
                <p className="inline-flex max-w-full items-center gap-2 rounded-full border border-teal-400/30 bg-teal-400/10 px-4 py-2 text-sm font-semibold leading-6 text-teal-300">
                    {t('landing.hero.kicker')}
                </p>
                <h1 className="mx-auto mt-4 max-w-3xl text-balance text-[clamp(2.5rem,5.5vw,4.25rem)] font-semibold leading-[1.08] tracking-[-0.02em] text-gray-100 sm:mt-6">
                    {t('landing.hero.titlePre')}<span className="italic text-teal-300" style={{ fontFamily: "var(--font-editorial), Georgia, serif" }}>{t('landing.hero.titleHighlight')}</span>{t('landing.hero.titlePost')}
                </h1>
                <p className="mx-auto mt-6 max-w-2xl text-lg leading-8 text-gray-400 sm:mt-7 sm:text-balance sm:text-xl sm:leading-9">
                    {t('landing.hero.subtitle')}
                </p>
                <div className="mt-7 flex flex-col items-stretch gap-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-center">
                    <LandingGlassButton asChild className="bg-primary text-primary-foreground hover:bg-primary/90" icon={<ArrowRight aria-hidden="true" />} material="tinted" size="lg">
                        <Link href="/sign-up">{ctaLabel}</Link>
                    </LandingGlassButton>
                    <LandingGlassButton asChild material="clear" size="lg">
                        <Link href="/metodologia">{t('landing.hero.ctaMethodology')}</Link>
                    </LandingGlassButton>
                </div>
                {/* En el primer pantallazo, no solo en el pie: qué NO es esto
                    (bróker/asesoramiento) antes de pedir la cuenta. */}
                <p className="mx-auto mt-5 max-w-2xl rounded-xl border border-gray-700/60 bg-surface-1 px-5 py-4 text-base font-medium leading-7 text-gray-200">
                    {t('landing.hero.notBroker')}
                </p>

                <nav aria-labelledby="landing-tour-title" className="mx-auto mb-6 mt-10 max-w-3xl rounded-2xl border border-gray-800 bg-surface-1 px-4 py-4 sm:px-6">
                    <h2 id="landing-tour-title" className="text-base font-semibold text-gray-100">{t('landing.tour.title')}</h2>
                    <ul className={`mt-1 grid gap-x-4 ${showPricing ? 'sm:grid-cols-4' : 'sm:grid-cols-3'}`}>
                        <li><a className="inline-flex min-h-11 items-center text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href="#landing-product">{t('landing.tour.product')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href="#landing-journey">{t('landing.tour.journey')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href="#landing-transparency">{t('landing.tour.transparency')}</a></li>
                        {showPricing && (
                            <li><Link className="inline-flex min-h-11 items-center text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href="/precios" prefetch={false}>{t('landing.tour.pricing')}</Link></li>
                        )}
                    </ul>
                </nav>

                <LandingMockup />

                <p className="mx-auto mt-16 max-w-xl text-sm leading-6 text-gray-400">
                    {t('landing.hero.caption')}
                </p>
            </section>

            <section id="landing-product" className="scroll-mt-24 border-y border-gray-800/60 bg-surface-1/40 py-16 sm:py-24">
                <div className="container">
                    <p className="text-base font-semibold text-teal-300">{t('landing.product.kicker')}</p>
                    <h2 className="mt-3 max-w-3xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">
                        {t('landing.product.title')}
                    </h2>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.subtitle')}</p>
                    <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                        {features.map(({ icon: Icon, title, body }) => (
                            <LandingGlassCard className="rounded-2xl border-gray-800 bg-black/20 p-6" key={title} material="tinted">
                                <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-teal-400/20 bg-teal-400/10 text-teal-300">
                                    <Icon aria-hidden="true" className="h-5 w-5" />
                                </span>
                                <h3 className="mt-4 text-lg font-semibold text-gray-100">{title}</h3>
                                <p className="mt-2 text-base leading-7 text-gray-400">{body}</p>
                            </LandingGlassCard>
                        ))}
                    </div>
                </div>
            </section>

            <section id="landing-journey" className="scroll-mt-24 py-16 sm:py-24">
                <div className="container">
                    <p className="text-base font-semibold text-teal-300">{t('landing.journey.kicker')}</p>
                    <h2 className="mt-3 max-w-3xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">
                        {t('landing.journey.title')}
                    </h2>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.journey.subtitle')}</p>
                    <ol className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                        {journeySteps.map(({ title, body }) => (
                            <li key={title}>
                                <LandingGlassCard className="h-full rounded-2xl border-gray-800 bg-black/20 p-6" material="tinted">
                                    <h3 className="text-base font-semibold text-gray-100">{title}</h3>
                                    <p className="mt-2 text-base leading-7 text-gray-400">{body}</p>
                                </LandingGlassCard>
                            </li>
                        ))}
                    </ol>
                    <div className="mt-6 rounded-2xl border border-teal-400/20 bg-teal-400/5 p-5 sm:p-6">
                        <h3 className="text-lg font-semibold text-gray-100">{t('landing.journey.portfolioTitle')}</h3>
                        <p className="mt-2 max-w-3xl text-base leading-7 text-gray-400">{t('landing.journey.portfolioBody')}</p>
                    </div>
                    <p className="mt-5 max-w-2xl text-sm leading-6 text-gray-400">{t('landing.journey.note')}</p>
                </div>
            </section>

            <section id="landing-transparency" className="scroll-mt-24 py-16 sm:py-24">
                <div className="container grid gap-8 lg:grid-cols-[1.1fr_1fr] lg:items-start">
                    <div>
                        <p className="text-base font-semibold text-teal-300">{t('landing.product.transparency.kicker')}</p>
                        <h2 className="mt-3 max-w-2xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">{t('landing.product.transparency.title')}</h2>
                        <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.transparency.body')}</p>
                        <Link className="mt-6 inline-flex min-h-11 items-center gap-2 text-base font-medium text-teal-300 hover:text-teal-200" href="/metodologia">
                            {t('landing.product.transparency.cta')} <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </Link>
                    </div>
                    <div className="grid gap-4 pt-2">
                        {transparency.map(({ tag, badgeClass, body }) => (
                            <LandingGlassCard className="relative rounded-2xl border-gray-800 bg-black/20 p-6" key={tag} material="tinted">
                                <LandingGlassBadge className={`absolute -top-2.5 right-4 w-24 bg-transparent ${badgeClass}`}>{tag}</LandingGlassBadge>
                                <p className="mt-2 text-base leading-7 text-gray-400">{body}</p>
                            </LandingGlassCard>
                        ))}
                    </div>
                </div>
            </section>

            <section className="border-t border-gray-800/60 py-16 sm:py-24">
                <div className="container rounded-3xl border border-teal-400/20 bg-teal-400/5 p-6 text-center sm:p-10">
                    <p className="text-base font-semibold text-teal-300">{t('landing.product.access.kicker')}</p>
                    <h2 className="mx-auto mt-3 max-w-2xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">{t('landing.product.access.title')}</h2>
                    <p className="mx-auto mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.access.body')}</p>
                    <div className="mt-7 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:flex-wrap sm:items-center">
                        <LandingGlassButton asChild className="bg-primary text-primary-foreground hover:bg-primary/90" icon={<ArrowRight aria-hidden="true" />} material="tinted" size="lg">
                            <Link href="/sign-up">{ctaLabel}</Link>
                        </LandingGlassButton>
                        <LandingGlassButton asChild material="clear" size="lg">
                            <Link href="/metodologia">{t('landing.product.access.methodology')}</Link>
                        </LandingGlassButton>
                    </div>
                    <p className="mx-auto mt-5 max-w-2xl text-sm leading-6 text-gray-400">{t('landing.product.access.note')}</p>
                </div>
            </section>
        </main>
    );
}

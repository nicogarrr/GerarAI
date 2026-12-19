import Link from 'next/link';
import { cookies } from 'next/headers';
import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';
import type { Metadata } from 'next';
import { ArrowRight, BellRing, Brain, Briefcase, Compass, Eye, FileSearch, Library, SlidersHorizontal, Target, Terminal, Users, Wallet, type LucideIcon } from 'lucide-react';

import LandingMockup from '@/components/landing/LandingMockup';
import PublicReadingPrefs from '@/components/landing/PublicReadingPrefs';
import { EXPERIENCE_MODE_COOKIE, resolveExperienceMode } from '@/lib/ui/experience-mode';
import { resolveTextSize, TEXT_SIZE_COOKIE } from '@/lib/ui/text-size';
import LandingResearchPreview from '@/components/landing/LandingResearchPreview';
import { LandingGlassButton, LandingGlassCard } from '@/components/landing/LandingGlass';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicEditorialItalic } from '@/lib/public-fonts-editorial-italic';
import { publicDemoPath, publicNavHref } from '@/lib/public/public-pages';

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
        // La portada en inglés (?lang=en o cookie) es la misma página que
        // /en: canónico a /en y hreflang cruzado, no canónico español.
        alternates: {
            canonical: locale === 'en' ? '/en' : '/',
            languages: { es: '/', en: '/en', 'x-default': '/' },
        },
        openGraph: {
            type: 'website',
            locale: locale === 'en' ? 'en_US' : 'es_ES',
            siteName: 'GerarAI',
            url: locale === 'en' ? '/en' : '/',
            title: t('landing.hero.ogTitle'),
            description: t('landing.hero.ogDescription'),
            images: [{ url: '/assets/og/cover.png', width: 1200, height: 630, alt: 'GerarAI' }],
        },
        twitter: {
            card: 'summary_large_image',
            title: t('landing.hero.ogTitle'),
            description: t('landing.hero.ogDescription'),
            images: ['/assets/og/cover.png'],
        },
    };
}

/**
 * Acentos Liquid Glass (piloto, dic-2026): el cristal vive solo en los
 * controles y las tarjetas de esta landing pública — CTAs (GlassButton),
 * tarjetas de características y de transparencia (GlassCard). Las etiquetas
 * de procedencia son texto fijo, no un efecto decorativo. Los archivos de
 * `components/liquid-glass/` son verbatim del registro (MIT): se tocan solo
 * props y className. Sin WebGL2 todo cae a CSS plano, que es el diseño base.
 * A18: el cristal se carga diferido (LandingGlass); la primera carga pinta
 * ese CSS plano y el motor WebGL (66,3 KB gzip) ya no viaja en la portada.
 */
export default async function PublicLanding({ requestedPath = '' }: { requestedPath?: string } = {}) {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    const methodologyHref = publicNavHref('/metodologia', locale, requestedPath);
    // La demo en el idioma de la portada: en español, /ejemplo; /demo es
    // la versión inglesa de idioma fijo y no debe recibir al visitante es.
    const demoPath = publicDemoPath(locale);
    const signUpOpen = isPublicSignUpOpen();
    // Nivel y letra elegidos sin cuenta (cookies de este navegador): el
    // selector del hero nace marcado con lo que ya se está pintando.
    const jar = await cookies();
    const initialMode = resolveExperienceMode(null, jar.get(EXPERIENCE_MODE_COOKIE)?.value);
    const initialTextSize = resolveTextSize(null, jar.get(TEXT_SIZE_COOKIE)?.value);
    const features = [
        { icon: FileSearch, title: t('landing.product.features.research.title'), body: t('landing.product.features.research.body') },
        { icon: Briefcase, title: t('landing.product.features.portfolio.title'), body: t('landing.product.features.portfolio.body') },
        { icon: Target, title: t('landing.product.features.plan.title'), body: t('landing.product.features.plan.body') },
        { icon: BellRing, title: t('landing.product.features.alerts.title'), body: t('landing.product.features.alerts.body') },
        { icon: Compass, title: t('landing.product.features.discovery.title'), body: t('landing.product.features.discovery.body') },
        { icon: Library, title: t('landing.product.features.library.title'), body: t('landing.product.features.library.body') },
    ];
    const newFeatures: Array<{ icon: LucideIcon; title: string; body: string; href?: string; cta?: string }> = [
        { icon: Users, title: t('landing.whatsNew.features.community.title'), body: t('landing.whatsNew.features.community.body'), href: publicNavHref('/comunidad-de-tesis', locale), cta: t('landing.whatsNew.features.community.cta') },
        { icon: Wallet, title: t('landing.whatsNew.features.publicPortfolio.title'), body: t('landing.whatsNew.features.publicPortfolio.body') },
        { icon: SlidersHorizontal, title: t('landing.whatsNew.features.levels.title'), body: t('landing.whatsNew.features.levels.body') },
        { icon: Brain, title: t('landing.whatsNew.features.brain.title'), body: t('landing.whatsNew.features.brain.body') },
        { icon: Terminal, title: t('landing.whatsNew.features.developers.title'), body: t('landing.whatsNew.features.developers.body'), href: '/developers', cta: t('landing.whatsNew.features.developers.cta') },
        { icon: Eye, title: t('landing.whatsNew.features.demo.title'), body: t('landing.whatsNew.features.demo.body'), href: demoPath, cta: t('landing.whatsNew.features.demo.cta') },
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
        { tag: t('landing.product.transparency.tagEstimated'), badgeClass: 'text-gray-400', body: t('landing.product.transparency.inferred') },
        { tag: t('landing.product.transparency.tagMissing'), badgeClass: 'text-gray-400', body: t('landing.product.transparency.missing') },
    ];

    return (
        <main id="content" tabIndex={-1} className="w-full overflow-x-clip">
            <section className="container pb-10 pt-8 text-left sm:pb-28 sm:pt-20 sm:text-center">
                <p className="inline-flex max-w-full items-center gap-2 rounded-full border border-teal-400/30 bg-teal-400/10 px-4 py-2 text-sm font-semibold leading-6 text-teal-300">
                    {t('landing.hero.kicker')}
                </p>
                <h1 className="mx-auto mt-4 max-w-3xl text-balance text-[clamp(2.5rem,5.5vw,4.25rem)] font-semibold leading-[1.08] tracking-[-0.02em] text-gray-100 sm:mt-6">
                    {t('landing.hero.titlePre')}<span className={`italic text-teal-300 ${publicEditorialItalic.variable}`} style={{ fontFamily: "var(--font-editorial-italic), Georgia, serif" }}>{t('landing.hero.titleHighlight')}</span>{t('landing.hero.titlePost')}
                </h1>
                <p className="mx-auto mt-6 max-w-2xl text-lg leading-8 text-gray-300 sm:mt-7 sm:text-balance sm:text-xl sm:leading-9">
                    {t('landing.hero.subtitle')}
                </p>
                {/* Dos caminos según el punto de partida (auditoría
                    principiante/50 años): quien nunca ha invertido entra
                    por el ejemplo guiado sin cuenta; quien ya invierte,
                    por el alta. API/MCP/CLI quedan en Novedades, fuera
                    del primer pantallazo. */}
                <div className="mx-auto mt-8 grid max-w-3xl gap-3 text-left sm:grid-cols-2">
                    <LocaleBoundaryLink href={demoPath} className="rounded-2xl border border-teal-400/40 bg-teal-400/10 p-5 transition-colors hover:border-teal-300/60">
                        <span className="block text-lg font-semibold text-gray-100">{t('landing.hero.paths.beginner.title')}</span>
                        <span className="mt-2 block text-base leading-7 text-gray-300">{t('landing.hero.paths.beginner.body')}</span>
                        <span className="mt-3 inline-flex min-h-11 items-center gap-2 text-base font-semibold text-teal-200">
                            {t('landing.hero.paths.beginner.cta')} <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </span>
                    </LocaleBoundaryLink>
                    <Link href="/sign-up" className="rounded-2xl border border-gray-700/60 bg-surface-1 p-5 transition-colors hover:border-gray-500">
                        <span className="block text-lg font-semibold text-gray-100">{t('landing.hero.paths.investor.title')}</span>
                        <span className="mt-2 block text-base leading-7 text-gray-300">{t('landing.hero.paths.investor.body')}</span>
                        <span className="mt-3 inline-flex min-h-11 items-center gap-2 text-base font-semibold text-teal-200">
                            {ctaLabel} <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </span>
                    </Link>
                </div>
                <PublicReadingPrefs initialMode={initialMode} initialTextSize={initialTextSize} className="mx-auto mt-4 max-w-3xl" />
                <div className="mt-5 flex flex-col items-stretch gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:justify-center">
                    <Link className="inline-flex min-h-11 items-center justify-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href={methodologyHref}>{t('landing.hero.ctaMethodology')}</Link>
                </div>
                <p className="mx-auto mt-3 max-w-2xl text-sm leading-6 text-gray-400">{t('landing.hero.accessNote')}</p>
                {/* En el primer pantallazo, no solo en el pie: qué NO es esto
                    (bróker/asesoramiento) antes de pedir la cuenta. */}
                <p className="mx-auto mt-5 max-w-2xl rounded-xl border border-gray-700/60 bg-surface-1 px-5 py-4 text-base font-medium leading-7 text-gray-200">
                    {t('landing.hero.notBroker')}
                </p>

                <LandingResearchPreview />
                <LandingMockup />

                <p className="mx-auto mt-8 max-w-xl sm:mt-16 text-base leading-7 text-gray-300">
                    {t('landing.hero.caption')}
                </p>
            </section>

            <section id="landing-product" className="scroll-mt-24 border-y border-gray-800/60 bg-surface-1/40 py-10 sm:py-24">
                <div className="container">
                    <p className="text-base font-semibold text-teal-300">{t('landing.product.kicker')}</p>
                    <h2 className="mt-3 max-w-3xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">
                        {t('landing.product.title')}
                    </h2>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.subtitle')}</p>
                    <div className="mt-6 grid gap-4 sm:mt-10 sm:grid-cols-2 lg:grid-cols-3">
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

            <section id="landing-whats-new" className="scroll-mt-24 py-10 sm:py-24">
                <div className="container">
                    <p className="text-base font-semibold text-teal-300">{t('landing.whatsNew.kicker')}</p>
                    <h2 className="mt-3 max-w-3xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">
                        {t('landing.whatsNew.title')}
                    </h2>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.whatsNew.subtitle')}</p>
                    <div className="mt-6 grid gap-4 sm:mt-10 sm:grid-cols-2 lg:grid-cols-3">
                        {newFeatures.map(({ icon: Icon, title, body, href, cta }) => (
                            <LandingGlassCard className="rounded-2xl border-gray-800 bg-black/20 p-6" key={title} material="tinted">
                                <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-teal-400/20 bg-teal-400/10 text-teal-300">
                                    <Icon aria-hidden="true" className="h-5 w-5" />
                                </span>
                                <h3 className="mt-4 text-lg font-semibold text-gray-100">{title}</h3>
                                <p className="mt-2 text-base leading-7 text-gray-400">{body}</p>
                                {href && cta ? (
                                    <LocaleBoundaryLink className="mt-3 inline-flex min-h-11 items-center gap-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href={href}>
                                        {cta} <ArrowRight aria-hidden="true" className="h-4 w-4" />
                                    </LocaleBoundaryLink>
                                ) : null}
                            </LandingGlassCard>
                        ))}
                    </div>
                </div>
            </section>

            <section id="landing-journey" className="scroll-mt-24 py-10 sm:py-24">
                <div className="container">
                    <p className="text-base font-semibold text-teal-300">{t('landing.journey.kicker')}</p>
                    <h2 className="mt-3 max-w-3xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">
                        {t('landing.journey.title')}
                    </h2>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.journey.subtitle')}</p>
                    <ol className="mt-6 grid gap-4 sm:mt-10 sm:grid-cols-2 lg:grid-cols-4">
                        {journeySteps.map(({ title, body }, index) => (
                            <li key={title}>
                                <LandingGlassCard className="h-full rounded-2xl border-gray-800 bg-black/20 p-6" material="tinted">
                                    <div aria-hidden="true" className="mb-4 h-1 overflow-hidden rounded-full bg-gray-800"><div className="h-full rounded-full bg-teal-400" style={{ width: `${(index + 1) * 25}%` }} /></div>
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
                </div>
            </section>

            <section id="landing-transparency" className="scroll-mt-24 py-10 sm:py-24">
                <div className="container grid gap-8 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:items-start">
                    <div>
                        <p className="text-base font-semibold text-teal-300">{t('landing.product.transparency.kicker')}</p>
                        <h2 className="mt-3 max-w-2xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">{t('landing.product.transparency.title')}</h2>
                        <p className="mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.transparency.body')}</p>
                        <Link className="mt-6 inline-flex min-h-11 items-center gap-2 text-base font-medium text-teal-300 hover:text-teal-200" href={methodologyHref}>
                            {t('landing.product.transparency.cta')} <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </Link>
                    </div>
                    <div className="grid min-w-0 gap-4">
                        {transparency.map(({ tag, badgeClass, body }) => (
                            <LandingGlassCard className="relative min-w-0 rounded-2xl border-gray-800 bg-black/20 p-6" key={tag} material="tinted">
                                <span className={`inline-block max-w-full rounded-full border border-current px-2.5 py-1 text-sm font-semibold [overflow-wrap:anywhere] ${badgeClass}`}>{tag}</span>
                                <p className="mt-2 text-base leading-7 text-gray-400">{body}</p>
                            </LandingGlassCard>
                        ))}
                    </div>
                </div>
                {/* Acceso dentro de la misma sección: la landing se queda en
                    cinco secciones (hero, producto, novedades, recorrido, transparencia). */}
                <div className="container mt-10 rounded-3xl sm:mt-16 border border-teal-400/20 bg-teal-400/5 p-6 text-center sm:p-10">
                    <p className="text-base font-semibold text-teal-300">{t('landing.product.access.kicker')}</p>
                    <h3 className="mx-auto mt-3 max-w-2xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">{t('landing.product.access.title')}</h3>
                    <p className="mx-auto mt-4 max-w-2xl text-base leading-7 text-gray-400">{t('landing.product.access.body')}</p>
                    <div className="mt-7 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:flex-wrap sm:items-center">
                        <LandingGlassButton asChild className="bg-primary text-primary-foreground hover:bg-primary/90" icon={<ArrowRight aria-hidden="true" />} material="tinted" size="lg">
                            <Link href="/sign-up">{ctaLabel}</Link>
                        </LandingGlassButton>
                        <Link className="inline-flex min-h-11 items-center justify-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href={methodologyHref}>{t('landing.product.access.methodology')}</Link>
                    </div>
                    {/* La nota de alta manual ya va junto al CTA del hero: repetirla aquí era el mismo aviso dos veces. */}
                </div>
            </section>
        </main>
    );
}

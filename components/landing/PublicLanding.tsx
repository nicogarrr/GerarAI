import type { Metadata } from 'next';
import { ArrowRight } from 'lucide-react';

import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';
import { buttonVariants } from '@/components/ui/button';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicDemoPath, publicNavHref } from '@/lib/public/public-pages';
import { cn } from '@/lib/utils';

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

export default async function PublicLanding({ requestedPath = '' }: { requestedPath?: string } = {}) {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    const demoPath = publicNavHref(publicDemoPath(locale), locale, requestedPath);
    const methodologyHref = publicNavHref('/metodologia', locale, requestedPath);
    const signupHref = publicNavHref('/sign-up', locale, requestedPath);
    const ctaLabel = isPublicSignUpOpen() ? t('landing.hero.ctaStart') : t('landing.hero.ctaAccess');
    const imageRoot = `/landing/app-company-${locale}`;

    return (
        <main id="content" tabIndex={-1} className="w-full">
            <section aria-labelledby="landing-title" className="container grid items-center gap-4 pb-8 pt-6 sm:gap-8 sm:pt-12 lg:grid-cols-[minmax(0,2fr)_minmax(0,4fr)] lg:gap-10 lg:pb-12 lg:pt-20">
                <div className="min-w-0">
                    <h1 id="landing-title" className="text-balance text-4xl font-semibold leading-tight tracking-tight text-ink-maximum xl:text-5xl">
                        {t('landing.hero.productTitle')}
                    </h1>
                    <p className="mt-3 max-w-md text-pretty text-base leading-relaxed text-ink-secondary sm:mt-4 sm:text-lg">
                        {t('landing.hero.productSubtitle')}
                    </p>
                    <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 sm:mt-6">
                        <LocaleBoundaryLink href={demoPath} className={cn(buttonVariants({ size: 'lg' }), 'h-auto min-h-11 max-w-full whitespace-normal py-2 text-center')}>
                            <span className="min-w-0">{t('landing.hero.productDemo')}</span>
                            <ArrowRight aria-hidden="true" />
                        </LocaleBoundaryLink>
                        <LocaleBoundaryLink href={signupHref} className="inline-flex min-h-11 items-center py-2 text-sm font-semibold text-ink-secondary underline-offset-4 hover:text-ink-maximum hover:underline">
                            {ctaLabel}
                        </LocaleBoundaryLink>
                    </div>
                </div>

                <figure data-landing-product-preview className="mx-auto w-full min-w-0 max-w-sm sm:max-w-none">
                    <figcaption className="mb-2 flex items-center gap-2 text-sm leading-6 text-ink-secondary">
                        <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-primary" />
                        {t('landing.hero.productCaption')}
                    </figcaption>
                    <div className="overflow-hidden rounded-2xl border border-theme-separator bg-surface-1 shadow-xl shadow-black/20">
                        {/* WebP ya comprimido. picture selecciona un solo recurso adecuado sin JS ni intercambio tras hidratar. */}
                        <picture>
                            <source media="(min-width: 640px)" srcSet={`${imageRoot}-desktop.webp`} width={1120} height={780} />
                            <img src={`${imageRoot}-mobile.webp`} className="block h-auto w-full" width={390} height={800} fetchPriority="high" alt={t('landing.hero.productImageAlt')} />
                        </picture>
                    </div>
                </figure>
            </section>

            <div className="container pb-8 sm:pb-12">
                <div className="grid gap-3 border-t border-theme-separator/60 pt-4 sm:grid-cols-[1fr_auto] sm:items-center sm:gap-x-8">
                    <div className="max-w-3xl space-y-1 text-base leading-relaxed text-ink-secondary">
                        <p>{t('landing.hero.productDisclaimer')}</p>
                        <p>{t('landing.hero.productAccessNote')}</p>
                    </div>
                    <LocaleBoundaryLink className="inline-flex min-h-11 w-fit items-center text-sm font-medium text-nav-active underline underline-offset-4" href={methodologyHref}>
                        {t('landing.hero.ctaMethodology')}
                    </LocaleBoundaryLink>
                </div>
            </div>
        </main>
    );
}

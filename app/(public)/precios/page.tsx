import type { Metadata } from 'next';
import Link from 'next/link';
import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';

import AccessRequestForm from '@/components/forms/AccessRequestForm';
import { isPricingPageEnabled, parsePricingPlanParam, type PricingPlanId } from '@/lib/config/pricing';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicPageMetadata } from '@/lib/public/public-pages';
import type { TranslationKey } from '@/lib/i18n/t';

export const dynamic = 'force-dynamic';

type PlanId = PricingPlanId;

const PLAN_FEATURES: Record<PlanId, TranslationKey[]> = {
    free: [
        'landing.precios.free.features.f1',
        'landing.precios.free.features.f2',
        'landing.precios.free.features.f3',
        'landing.precios.free.features.f4',
    ],
    inversor: [
        'landing.precios.inversor.features.f1',
        'landing.precios.inversor.features.f2',
        'landing.precios.inversor.features.f3',
        'landing.precios.inversor.features.f4',
        'landing.precios.inversor.features.f5',
    ],
    pro: [
        'landing.precios.pro.features.f1',
        'landing.precios.pro.features.f2',
        'landing.precios.pro.features.f3',
        'landing.precios.pro.features.f4',
    ],
};

export async function generateMetadata(): Promise<Metadata> {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    // Sin cobro activo la metadata tampoco anuncia planes ni cifras: es la
    // página de beta gratuita. Con el flag, la de planes previstos.
    const enabled = isPricingPageEnabled();
    return publicPageMetadata({
        title: t(enabled ? 'landing.precios.metaTitle' : 'landing.precios.beta.metaTitle'),
        description: t(
            enabled ? 'landing.precios.metaDescription' : 'landing.precios.beta.metaDescription',
        ),
        path: '/precios',
        locale,
    });
}

/**
 * Beta gratuita (sin `PRICING_PAGE_ENABLED=1`): /precios responde 200 con
 * lo que hay hoy —beta sin cobro ni tarjeta, acceso aprobado a mano— sin
 * publicar planes ni cifras. Decisión del dueño (16-dic-2026): no se
 * cobrará ni durante la beta ni cuando salga la app final, que será open
 * source. Antes esta ruta
 * era un 404 vacío pese al Allow de robots.txt y al «Free beta» de
 * agent-tools/llms.txt (retest 2026-12-15).
 */
async function BetaPricingPage() {
    const t = await getT();
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl px-4 py-12 sm:py-16">
            <p className="inline-flex rounded-full border border-teal-800/70 bg-teal-950/30 px-4 py-2 text-sm font-semibold text-teal-200">
                {t('landing.precios.beta.eyebrow')}
            </p>
            <h1 className="mt-5 text-4xl font-bold text-gray-100 sm:text-5xl">
                {t('landing.precios.beta.h1')}
            </h1>
            <p className="mt-5 text-lg leading-8 text-gray-300">{t('landing.precios.beta.lead')}</p>

            <section className="mt-10 rounded-2xl border border-gray-800 bg-surface-1 p-6" aria-labelledby="beta-sin-cobro">
                <h2 id="beta-sin-cobro" className="text-xl font-semibold text-gray-100">
                    {t('landing.precios.beta.noChargeTitle')}
                </h2>
                <p className="mt-3 text-base leading-7 text-gray-300">
                    {t('landing.precios.beta.noChargeBody')}
                </p>
                <p className="mt-4 text-base font-semibold text-gray-100">
                    {t('landing.precios.priceNoteFree')}
                </p>
            </section>

            <section className="mt-6 rounded-2xl border border-gray-800 bg-surface-1 p-6" aria-labelledby="beta-acceso">
                <h2 id="beta-acceso" className="text-xl font-semibold text-gray-100">
                    {t('landing.precios.beta.accessTitle')}
                </h2>
                <p className="mt-3 text-base leading-7 text-gray-300">
                    {t('landing.precios.beta.accessBody')}
                </p>
                <div className="mt-6 flex flex-wrap gap-3">
                    <Link
                        href="/sign-up"
                        className="inline-flex min-h-12 items-center justify-center rounded-xl bg-teal-500 px-5 text-base font-semibold text-gray-950 hover:bg-teal-400"
                    >
                        {t('landing.hero.ctaAccess')}
                    </Link>
                    <LocaleBoundaryLink
                        href="/demo"
                        className="inline-flex min-h-12 items-center justify-center rounded-xl border border-gray-700 px-5 text-base font-semibold text-gray-100 hover:border-gray-500"
                    >
                        {t('landing.hero.ctaDemo')}
                    </LocaleBoundaryLink>
                </div>
            </section>

            <p className="mt-6 rounded-xl border border-gray-700/60 bg-surface-1 px-5 py-4 text-base leading-7 text-gray-200">
                {t('landing.precios.disclaimer')}
            </p>
        </main>
    );
}

export default async function PricingPage({
    searchParams,
}: {
    searchParams: Promise<{ plan?: string | string[] }>;
}) {
    if (!isPricingPageEnabled()) return <BetaPricingPage />;
    const t = await getT();
    // El CTA de cada tarjeta enlaza con ?plan=<id>: el formulario nace con
    // ese plan elegido, no siempre con Núcleo.
    const requestedPlan = parsePricingPlanParam((await searchParams)?.plan);
    const plans: Array<{
        id: PlanId;
        popular?: boolean;
        name: string;
        tagline: string;
        price: string;
        annualPrice: string;
        cta: string;
        features: string[];
    }> = [
        {
            id: 'free',
            name: t('landing.precios.free.name'),
            tagline: t('landing.precios.free.tagline'),
            price: t('landing.precios.free.price'),
            annualPrice: t('landing.precios.free.annualPrice'),
            cta: t('landing.precios.free.cta'),
            features: PLAN_FEATURES.free.map((key) => t(key)),
        },
        {
            id: 'inversor',
            popular: true,
            name: t('landing.precios.inversor.name'),
            tagline: t('landing.precios.inversor.tagline'),
            price: t('landing.precios.inversor.price'),
            annualPrice: t('landing.precios.inversor.annualPrice'),
            cta: t('landing.precios.inversor.cta'),
            features: PLAN_FEATURES.inversor.map((key) => t(key)),
        },
        {
            id: 'pro',
            name: t('landing.precios.pro.name'),
            tagline: t('landing.precios.pro.tagline'),
            price: t('landing.precios.pro.price'),
            annualPrice: t('landing.precios.pro.annualPrice'),
            cta: t('landing.precios.pro.cta'),
            features: PLAN_FEATURES.pro.map((key) => t(key)),
        },
    ];
    const faq = [
        { q: t('landing.precios.faq.q1'), a: t('landing.precios.faq.a1') },
        { q: t('landing.precios.faq.q2'), a: t('landing.precios.faq.a2') },
        { q: t('landing.precios.faq.q3'), a: t('landing.precios.faq.a3') },
    ];

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-6xl px-4 py-12 sm:py-16">
            <p className="inline-flex rounded-full border border-teal-800/70 bg-teal-950/30 px-4 py-2 text-sm font-semibold text-teal-200">
                {t('landing.precios.eyebrow')}
            </p>
            <h1 className="mt-5 text-4xl font-bold text-gray-100 sm:text-5xl">{t('landing.precios.h1')}</h1>
            <p className="mt-5 max-w-3xl text-lg leading-8 text-gray-300">{t('landing.precios.lead')}</p>

            <div className="mt-10 grid gap-5 lg:grid-cols-3">
                {plans.map(({ id, popular, name, tagline, price, annualPrice, cta, features }) => (
                    <section
                        key={id}
                        aria-labelledby={`plan-${id}`}
                        className={`relative flex flex-col rounded-2xl border p-6 ${
                            popular
                                ? 'border-teal-700/80 bg-teal-950/20 shadow-lg shadow-teal-950/20'
                                : 'border-gray-800 bg-surface-1'
                        }`}
                    >
                        {popular ? (
                            <p className="absolute -top-3.5 left-6 rounded-full bg-teal-500 px-4 py-1.5 text-sm font-bold text-gray-950">
                                {t('landing.precios.popular')}
                            </p>
                        ) : null}
                        <h2 id={`plan-${id}`} className="text-xl font-semibold text-gray-100">
                            {name}
                        </h2>
                        <p className="mt-2 text-base leading-7 text-gray-400">{tagline}</p>
                        <p className="mt-5 flex items-baseline gap-1">
                            <span className="text-5xl font-bold tracking-tight text-gray-100">{price}</span>
                            <span className="text-base text-gray-400">{t('landing.precios.perMonth')}</span>
                        </p>
                        {annualPrice ? (
                            <p className="mt-1.5 text-base text-gray-400">{annualPrice}</p>
                        ) : null}
                        {/* El IVA y el «hoy no se cobra» junto a la cifra, no
                            solo en la nota tras las tres tarjetas (en móvil
                            quedaba tras un scroll largo). */}
                        <p className="mt-2 text-base font-semibold text-gray-100">
                            {id === 'free' ? t('landing.precios.priceNoteFree') : t('landing.precios.priceNote')}
                        </p>
                        <ul className="mt-6 flex-1 space-y-3.5 text-base leading-7 text-gray-200">
                            {features.map((feature) => (
                                <li key={feature} className="flex gap-2">
                                    <span aria-hidden="true" className="mt-0.5 text-teal-300">✓</span>
                                    <span>{feature}</span>
                                </li>
                            ))}
                        </ul>
                        <a
                            href={`?plan=${id}#solicitar`}
                            className={`mt-7 inline-flex min-h-12 items-center justify-center rounded-xl px-5 text-base font-semibold ${
                                popular
                                    ? 'bg-teal-500 text-gray-950 hover:bg-teal-400'
                                    : 'border border-gray-700 text-gray-100 hover:border-gray-500'
                            }`}
                        >
                            {cta}
                        </a>
                    </section>
                ))}
            </div>

            <p className="mt-6 max-w-3xl text-base leading-7 text-gray-300">{t('landing.precios.billingNote')}</p>
            <p className="mt-3 max-w-3xl rounded-xl border border-gray-700/60 bg-surface-1 px-5 py-4 text-base leading-7 text-gray-200">{t('landing.precios.disclaimer')}</p>

            <section className="mt-14" aria-labelledby="precios-faq">
                <h2 id="precios-faq" className="text-xl font-semibold text-gray-100">
                    {t('landing.precios.faqTitle')}
                </h2>
                <div className="mt-4 space-y-3">
                    {faq.map(({ q, a }) => (
                        <details key={q} className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <summary className="flex min-h-11 cursor-pointer items-center text-base font-semibold text-gray-100">{q}</summary>
                            <p className="mt-2 text-base leading-7 text-gray-300">{a}</p>
                        </details>
                    ))}
                </div>
            </section>

            <section id="solicitar" className="mt-14 grid gap-8 rounded-2xl border border-gray-800 bg-surface-1 p-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
                <div>
                    <h2 className="text-xl font-semibold text-gray-100">{t('landing.precios.requestTitle')}</h2>
                    <p className="mt-3 text-base leading-7 text-gray-300">{t('landing.precios.requestBody')}</p>
                </div>
                <AccessRequestForm showPlanSelect defaultPlan={requestedPlan} />
            </section>
        </main>
    );
}

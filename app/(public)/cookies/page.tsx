import type { Metadata } from 'next';
import Link from 'next/link';

import { getT } from '@/lib/i18n/server';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: t('landing.cookies.metaTitle'),
        description: t('landing.cookies.metaDescription'),
        // Texto pendiente de validación jurídica por el titular: no se indexa.
        robots: { index: false, follow: false },
        alternates: { canonical: '/cookies' },
    };
}

export default async function CookiesPage() {
    const t = await getT();
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl px-4 py-12">
            <h1 className="text-3xl font-bold text-gray-100">{t('landing.cookies.h1')}</h1>
            <p className="mt-2 text-sm text-gray-500">{t('landing.cookies.lastReview')}</p>

            <div className="mt-6 rounded-lg border border-amber-900/60 bg-amber-950/20 p-4 text-sm text-amber-100" role="note">
                <p>{t('landing.cookies.legalNote')}</p>
            </div>

            <article className="mt-8 space-y-6 text-sm leading-7 text-gray-300">
                <section>
                    <h2 className="text-xl font-semibold text-gray-100">{t('landing.cookies.s1.title')}</h2>
                    <p>{t('landing.cookies.s1.p')}</p>
                </section>

                <section>
                    <h2 className="text-xl font-semibold text-gray-100">{t('landing.cookies.s2.title')}</h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                        <li>{t('landing.cookies.s2.i1')}</li>
                        <li>{t('landing.cookies.s2.i2')}</li>
                        <li>{t('landing.cookies.s2.i3')}</li>
                    </ul>
                </section>

                <section>
                    <h2 className="text-xl font-semibold text-gray-100">{t('landing.cookies.s3.title')}</h2>
                    <p>{t('landing.cookies.s3.p')}</p>
                </section>
            </article>

            <p className="mt-10 text-sm text-gray-500">
                {t('landing.cookies.footer.pre')}{' '}
                <Link className="inline-flex min-h-11 items-center text-teal-300 underline" href="/privacidad">{t('landing.cookies.footer.privacy')}</Link>{' '}
                {t('landing.cookies.footer.mid')}{' '}
                <Link className="inline-flex min-h-11 items-center text-teal-300 underline" href="/terminos">{t('landing.cookies.footer.terms')}</Link>.
            </p>
        </main>
    );
}

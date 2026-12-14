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
    // Inventario real del código: sesión de better-auth y preferencias con
    // max-age de un año (idioma, modo de experiencia y sidebar). Si se
    // añade una cookie, entra aquí en el mismo cambio.
    const rows = [
        { name: 'better-auth.session_token', purpose: t('landing.cookies.table.sessionPurpose'), duration: t('landing.cookies.table.sessionDuration') },
        { name: 'gerarai_locale', purpose: t('landing.cookies.table.localePurpose'), duration: t('landing.cookies.table.yearDuration') },
        { name: 'gerarai_experience_mode', purpose: t('landing.cookies.table.experiencePurpose'), duration: t('landing.cookies.table.yearDuration') },
        { name: 'cavaai-sidebar-collapsed', purpose: t('landing.cookies.table.sidebarPurpose'), duration: t('landing.cookies.table.yearDuration') },
    ];
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl px-4 py-12">
            <h1 className="text-3xl font-bold text-gray-100">{t('landing.cookies.h1')}</h1>
            <p className="mt-2 text-sm text-gray-400">{t('landing.cookies.lastReview')}</p>

            <div className="mt-6 rounded-lg border border-gray-700/60 bg-gray-800/20 p-4 text-sm text-gray-200" role="note">
                <p>{t('landing.cookies.legalNote')}</p>
            </div>

            <article className="mt-8 space-y-6 text-sm leading-7 text-gray-300">
                <section>
                    <h2 className="text-xl font-semibold text-gray-100">{t('landing.cookies.s1.title')}</h2>
                    <p>{t('landing.cookies.s1.p')}</p>
                    <div className="mt-4 overflow-x-auto rounded-lg border border-gray-700/60">
                        <table className="w-full min-w-[560px] border-collapse text-left text-sm">
                            <caption className="sr-only">{t('landing.cookies.table.caption')}</caption>
                            <thead>
                                <tr className="border-b border-gray-700/60 bg-gray-800/60 text-gray-100">
                                    <th scope="col" className="px-4 py-3 font-semibold">{t('landing.cookies.table.name')}</th>
                                    <th scope="col" className="px-4 py-3 font-semibold">{t('landing.cookies.table.purpose')}</th>
                                    <th scope="col" className="px-4 py-3 font-semibold">{t('landing.cookies.table.duration')}</th>
                                    <th scope="col" className="px-4 py-3 font-semibold">{t('landing.cookies.table.type')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {rows.map((row) => (
                                    <tr key={row.name} className="border-b border-gray-800 last:border-b-0">
                                        <th scope="row" className="px-4 py-3 font-mono text-[13px] font-normal text-gray-200">{row.name}</th>
                                        <td className="px-4 py-3 text-gray-300">{row.purpose}</td>
                                        <td className="px-4 py-3 text-gray-300">{row.duration}</td>
                                        <td className="px-4 py-3 text-gray-300">{t('landing.cookies.table.technical')}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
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

            <p className="mt-10 text-sm text-gray-400">
                {t('landing.cookies.footer.pre')}{' '}
                <Link className="inline-flex min-h-11 items-center text-teal-300 underline" href="/privacidad">{t('landing.cookies.footer.privacy')}</Link>{' '}
                {t('landing.cookies.footer.mid')}{' '}
                <Link className="inline-flex min-h-11 items-center text-teal-300 underline" href="/terminos">{t('landing.cookies.footer.terms')}</Link>.
            </p>
        </main>
    );
}

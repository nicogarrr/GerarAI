import type { Metadata } from 'next';
import Link from 'next/link';

import { getLocale, getT } from '@/lib/i18n/server';
import { publicPageMetadata } from '@/lib/public/public-pages';
import { SIDEBAR_COLLAPSED_COOKIE } from '@/lib/ui/sidebar-preference';
import { TEXT_SIZE_COOKIE } from '@/lib/ui/text-size';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    // Texto pendiente de validación jurídica por el titular: no se indexa,
    // pero la tarjeta social sí es la de esta página, no la de la portada.
    return publicPageMetadata({
        title: t('landing.cookies.metaTitle'),
        description: t('landing.cookies.metaDescription'),
        path: '/cookies',
        locale,
        indexable: false,
    });
}

export default async function CookiesPage() {
    const t = await getT();
    // Inventario real del código: sesión de better-auth y preferencias con
    // max-age de un año (idioma, modo de experiencia, tamaño de letra y sidebar). Si se
    // añade una cookie, entra aquí en el mismo cambio.
    const rows = [
        { name: 'better-auth.session_token', purpose: t('landing.cookies.table.sessionPurpose'), duration: t('landing.cookies.table.sessionDuration') },
        { name: 'better-auth.two_factor', purpose: t('landing.cookies.table.twoFactorPurpose'), duration: t('landing.cookies.table.twoFactorDuration') },
        { name: 'gerarai_locale', purpose: t('landing.cookies.table.localePurpose'), duration: t('landing.cookies.table.yearDuration') },
        { name: 'gerarai_experience_mode', purpose: t('landing.cookies.table.experiencePurpose'), duration: t('landing.cookies.table.yearDuration') },
        { name: TEXT_SIZE_COOKIE, purpose: t('landing.cookies.table.textSizePurpose'), duration: t('landing.cookies.table.yearDuration') },
        { name: SIDEBAR_COLLAPSED_COOKIE, purpose: t('landing.cookies.table.sidebarPurpose'), duration: t('landing.cookies.table.yearDuration') },
        { name: 'gerarai-watchlist-cols', purpose: t('landing.cookies.table.watchlistColsPurpose'), duration: t('landing.cookies.table.yearDuration') },
    ];
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl px-4 py-8 sm:py-12">
            <h1 className="text-3xl font-bold text-ink-heading">{t('landing.cookies.h1')}</h1>
            <p className="mt-2 text-sm text-ink-secondary">{t('landing.cookies.lastReview')}</p>

            <div className="mt-6 rounded-lg border border-theme-separator/60 bg-surface-2/20 p-4 text-sm text-ink-emphasis" role="note">
                <p>{t('landing.cookies.legalNote')}</p>
            </div>

            <section className="mt-6 rounded-lg border border-theme-separator/60 bg-surface-2/20 p-4" aria-label={t('landing.cookies.summaryTitle')}>
                <h2 className="text-base font-semibold text-ink-heading">{t('landing.cookies.summaryTitle')}</h2>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-ink-emphasis">
                    <li>{t('landing.cookies.summary1')}</li>
                    <li>{t('landing.cookies.summary2')}</li>
                    <li>{t('landing.cookies.summary3')}</li>
                </ul>
                <nav aria-label={t('landing.cookies.tocAria')} className="mt-3">
                    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#cookies-s1">{t('landing.cookies.s1.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#cookies-s2">{t('landing.cookies.s2.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#cookies-s3">{t('landing.cookies.s3.title')}</a></li>
                    </ul>
                </nav>
            </section>

            <article className="mt-8 space-y-6 text-base leading-7 text-chrome-ink">
                <section id="cookies-s1" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.cookies.s1.title')}</h2>
                    <p>{t('landing.cookies.s1.p')}</p>
                    <div tabIndex={0} className="mt-4 overflow-x-auto rounded-lg border border-theme-separator/60">
                        <table className="w-full min-w-[340px] border-collapse text-left text-sm">
                            <caption className="sr-only">{t('landing.cookies.table.caption')}</caption>
                            <thead>
                                <tr className="border-b border-theme-separator/60 bg-surface-2/60 text-ink-heading">
                                    <th scope="col" className="px-4 py-3 font-semibold">{t('landing.cookies.table.name')}</th>
                                    <th scope="col" className="px-4 py-3 font-semibold">{t('landing.cookies.table.purpose')}</th>
                                    <th scope="col" className="px-4 py-3 font-semibold">{t('landing.cookies.table.duration')}</th>
                                    <th scope="col" className="hidden px-4 py-3 font-semibold sm:table-cell">{t('landing.cookies.table.type')}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {rows.map((row) => (
                                    <tr key={row.name} className="border-b border-surface-2 appearance-light:border-border last:border-b-0">
                                        <th scope="row" className="px-4 py-3 font-mono text-sm font-normal text-ink-emphasis">{row.name}</th>
                                        <td className="px-4 py-3 text-chrome-ink">{row.purpose}</td>
                                        <td className="px-4 py-3 text-chrome-ink">{row.duration}</td>
                                        <td className="hidden px-4 py-3 text-chrome-ink sm:table-cell">{t('landing.cookies.table.technical')}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </section>

                <section id="cookies-s2" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.cookies.s2.title')}</h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                        <li>{t('landing.cookies.s2.i1')}</li>
                        <li>{t('landing.cookies.s2.i2')}</li>
                        <li>{t('landing.cookies.s2.i3')}</li>
                    </ul>
                </section>

                <section id="cookies-s3" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.cookies.s3.title')}</h2>
                    <p>{t('landing.cookies.s3.p')}</p>
                </section>
            </article>

            <p className="mt-10 text-sm text-ink-secondary">
                {t('landing.cookies.footer.pre')}{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/privacidad">{t('landing.cookies.footer.privacy')}</Link>{' '}
                {t('landing.cookies.footer.mid')}{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/terminos">{t('landing.cookies.footer.terms')}</Link>.
            </p>
        </main>
    );
}

import type { Metadata } from 'next';
import Link from 'next/link';

import { SUPPORT_EMAIL_DISPLAY } from '@/lib/config/support-contact';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicPageMetadata } from '@/lib/public/public-pages';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
    const [t, locale] = await Promise.all([getT(), getLocale()]);
    // Texto pendiente de validación jurídica por el titular: no se indexa,
    // pero la tarjeta social sí es la de esta página, no la de la portada.
    return publicPageMetadata({
        title: t('landing.terminos.metaTitle'),
        description: t('landing.terminos.metaDescription'),
        path: '/terminos',
        locale,
        indexable: false,
    });
}

export default async function TermsPage() {
    const t = await getT();
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl px-4 py-12">
            <h1 className="text-3xl font-bold text-ink-heading">{t('landing.terminos.h1')}</h1>
            <p className="mt-2 text-sm text-ink-secondary">{t('landing.terminos.lastReview')}</p>

            <div className="mt-6 rounded-lg border border-theme-separator/60 bg-surface-2/20 p-4 text-sm text-ink-emphasis" role="note">
                <p>{t('landing.terminos.legalNote')}</p>
            </div>

            <section className="mt-6 rounded-lg border border-theme-separator/60 bg-surface-2/20 p-4" aria-label={t('landing.terminos.summaryTitle')}>
                <h2 className="text-base font-semibold text-ink-heading">{t('landing.terminos.summaryTitle')}</h2>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-ink-emphasis">
                    <li>{t('landing.terminos.summary1')}</li>
                    <li>{t('landing.terminos.summary2')}</li>
                    <li>{t('landing.terminos.summary3')}</li>
                </ul>
                <nav aria-label={t('landing.terminos.tocAria')} className="mt-3">
                    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s1">{t('landing.terminos.s1.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s2">{t('landing.terminos.s2.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s3">{t('landing.terminos.s3.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s4">{t('landing.terminos.s4.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s5">{t('landing.terminos.s5.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s6">{t('landing.terminos.s6.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s7">{t('landing.terminos.s7.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s8">{t('landing.terminos.s8.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s9">{t('landing.terminos.s9.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s10">{t('landing.terminos.s10.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#terminos-s11">{t('landing.terminos.s11.title')}</a></li>
                    </ul>
                </nav>
            </section>

            <article className="mt-8 space-y-6 text-sm leading-7 text-chrome-ink">
                <section id="terminos-s1" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s1.title')}</h2>
                    <p>
                        {t('landing.terminos.s1.pPre')}{' '}
                        {SUPPORT_EMAIL_DISPLAY ? (
                            <a className="inline-flex min-h-11 items-center text-accent-ink underline" href={`mailto:${SUPPORT_EMAIL_DISPLAY}`}>
                                {SUPPORT_EMAIL_DISPLAY}
                            </a>
                        ) : (
                            <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/help#contacto">{t('help.contactTitle')}</Link>
                        )}
                        .
                    </p>
                </section>

                <section id="terminos-s2" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s2.title')}</h2>
                    <p>
                        {t('landing.terminos.s2.p1')}
                    </p>
                    <p className="font-medium text-chrome-ink">
                        {t('landing.terminos.s2.p2')}
                    </p>
                </section>

                <section id="terminos-s3" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s3.title')}</h2>
                    <p>
                        {t('landing.terminos.s3.pPre')}{' '}
                        <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/security">/security</Link>{' '}
                        <span className="text-sm text-ink-secondary">{t('landing.securityLinkNote')}</span>
                        {t('landing.terminos.s3.pPost')}
                    </p>
                </section>

                <section id="terminos-s4" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s4.title')}</h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                        <li>{t('landing.terminos.s4.i1')}</li>
                        <li>{t('landing.terminos.s4.i2')}</li>
                        <li>{t('landing.terminos.s4.i3')}</li>
                        <li>{t('landing.terminos.s4.i4')}</li>
                    </ul>
                </section>

                <section id="terminos-s5" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s5.title')}</h2>
                    <p>
                        {t('landing.terminos.s5.pPre')}{' '}
                        <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/privacidad">{t('landing.terminos.s5.pLink')}</Link>{' '}
                        {t('landing.terminos.s5.pPost')}
                    </p>
                </section>

                <section id="terminos-s6" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s6.title')}</h2>
                    <p>
                        {t('landing.terminos.s6.pPre')}
                        <a
                            className="inline-flex min-h-11 items-center text-accent-ink underline"
                            href="https://github.com/nicogarrr/gerarai"
                            rel="noreferrer"
                            target="_blank"
                        >
                            {t('landing.terminos.s6.pLink')}
                        </a>
                        {t('landing.terminos.s6.pPost')}
                    </p>
                </section>

                <section id="terminos-s7" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s7.title')}</h2>
                    <p>
                        {t('landing.terminos.s7.p')}
                    </p>
                </section>

                <section id="terminos-s8" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s8.title')}</h2>
                    <p>
                        {t('landing.terminos.s8.pPre')}{' '}
                        <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/security">/security</Link>{' '}
                        <span className="text-sm text-ink-secondary">{t('landing.securityLinkNote')}</span>
                        {t('landing.terminos.s8.pMid')}{' '}
                        <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/privacidad">{t('landing.terminos.s8.pLink')}</Link>
                        {t('landing.terminos.s8.pPost')}
                    </p>
                </section>

                <section id="terminos-s9" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s9.title')}</h2>
                    <p>
                        {t('landing.terminos.s9.p')}
                    </p>
                </section>

                <section id="terminos-s10" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s10.title')}</h2>
                    <p>
                        {t('landing.terminos.s10.p')}
                    </p>
                </section>
                <section id="terminos-s11" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.terminos.s11.title')}</h2>
                    <p>{t('landing.terminos.s11.p1')}</p>
                    <p>{t('landing.terminos.s11.p2')}</p>
                </section>
            </article>

            <p className="mt-10 text-sm text-ink-secondary">
                {t('landing.terminos.footer.pre')}{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/privacidad">{t('landing.terminos.footer.link')}</Link>{' '}
                ·{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/cookies">{t('landing.terminos.footer.cookies')}</Link>{' '}
                ·{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/metodologia">{t('landing.privacidad.footer.methodology')}</Link>.
            </p>
        </main>
    );
}

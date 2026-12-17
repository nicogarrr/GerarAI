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
        title: t('landing.privacidad.metaTitle'),
        description: t('landing.privacidad.metaDescription'),
        path: '/privacidad',
        locale,
        indexable: false,
    });
}

export default async function PrivacyPage() {
    const t = await getT();
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl px-4 py-12">
            <h1 className="text-3xl font-bold text-ink-heading">{t('landing.privacidad.h1')}</h1>
            <p className="mt-2 text-sm text-ink-secondary">{t('landing.privacidad.lastReview')}</p>

            <div className="mt-6 rounded-lg border border-theme-separator/60 bg-surface-2/20 p-4 text-sm text-ink-emphasis" role="note">
                <p>
                    {t('landing.privacidad.legalNote')}
                </p>
            </div>

            <section className="mt-6 rounded-lg border border-theme-separator/60 bg-surface-2/20 p-4" aria-label={t('landing.privacidad.summaryTitle')}>
                <h2 className="text-base font-semibold text-ink-heading">{t('landing.privacidad.summaryTitle')}</h2>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-ink-emphasis">
                    <li>{t('landing.privacidad.summary1')}</li>
                    <li>{t('landing.privacidad.summary2')}</li>
                    <li>{t('landing.privacidad.summary3')}</li>
                </ul>
                <nav aria-label={t('landing.privacidad.tocAria')} className="mt-3">
                    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s1">{t('landing.privacidad.s1.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s2">{t('landing.privacidad.s2.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s3">{t('landing.privacidad.s3.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s4">{t('landing.privacidad.s4.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s5">{t('landing.privacidad.s5.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s6">{t('landing.privacidad.s6.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s7">{t('landing.privacidad.s7.title')}</a></li>
                        <li><a className="inline-flex min-h-11 items-center text-accent-ink underline underline-offset-4 hover:text-chrome-level" href="#privacidad-s8">{t('landing.privacidad.s8.title')}</a></li>
                    </ul>
                </nav>
            </section>

            <article className="prose prose-invert mt-8 max-w-none space-y-6 text-sm leading-7 text-chrome-ink">
                <section id="privacidad-s1" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s1.title')}</h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                        <li>{t('landing.privacidad.s1.identity')}</li>
                        <li>
                            {t('landing.privacidad.s1.contact')}{' '}
                            {SUPPORT_EMAIL_DISPLAY ? (
                                <a className="inline-flex min-h-11 items-center text-accent-ink underline" href={`mailto:${SUPPORT_EMAIL_DISPLAY}`}>
                                    {SUPPORT_EMAIL_DISPLAY}
                                </a>
                            ) : (
                                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/help#contacto">{t('help.contactTitle')}</Link>
                            )}
                        </li>
                    </ul>
                </section>

                <section id="privacidad-s2" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s2.title')}</h2>
                    <p>
                        {t('landing.privacidad.s2.p1')}
                    </p>
                    <p>
                        {t('landing.privacidad.s2.p2')}
                    </p>
                </section>

                <section id="privacidad-s3" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s3.title')}</h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                        <li>
                            {t('landing.privacidad.s3.i1')}
                        </li>
                        <li>
                            {t('landing.privacidad.s3.i2')}
                        </li>
                        <li>{t('landing.privacidad.s3.i3')}</li>
                    </ul>
                </section>

                <section id="privacidad-s4" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s4.title')}</h2>
                    <p>{t('landing.privacidad.s4.intro')}</p>
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                        <li>
                            <strong>{t('landing.privacidad.s4.llmStrong')}</strong>
                            {t('landing.privacidad.s4.llmRest')}
                        </li>
                        <li>
                            <strong>{t('landing.privacidad.s4.marketStrong')}</strong>
                            {t('landing.privacidad.s4.marketRest')}
                        </li>
                        <li>
                            <strong>{t('landing.privacidad.s4.hostingStrong')}</strong>
                            {t('landing.privacidad.s4.hostingRest')}
                        </li>
                        <li>
                            <strong>{t('landing.privacidad.s4.storageStrong')}</strong>
                            {t('landing.privacidad.s4.storageRest')}
                        </li>
                        <li>
                            <strong>{t('landing.privacidad.s4.backupsStrong')}</strong>
                            {t('landing.privacidad.s4.backupsRest')}
                        </li>
                        <li>
                            <strong>{t('landing.privacidad.s4.mailStrong')}</strong>
                            {t('landing.privacidad.s4.mailRest')}
                        </li>
                        <li>
                            <strong>{t('landing.privacidad.s4.paymentStrong')}</strong>
                            {t('landing.privacidad.s4.paymentRest')}
                        </li>
                    </ul>
                    <p className="mt-2">
                        {t('landing.privacidad.s4.transfers')}
                    </p>
                </section>

                <section id="privacidad-s5" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s5.title')}</h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                        <li>
                            {t('landing.privacidad.s5.docs1')}{t('landing.privacidad.s5.docs2')}
                        </li>
                        <li>
                            {t('landing.privacidad.s5.telemetry1')}{t('landing.privacidad.s5.telemetry2')}
                        </li>
                        <li>
                            {t('landing.privacidad.s5.access1')}{t('landing.privacidad.s5.access2')}
                        </li>
                        <li>
                            {t('landing.privacidad.s5.backups')}
                        </li>
                        <li>{t('landing.privacidad.s5.billing')}</li>
                    </ul>
                </section>

                <section id="privacidad-s6" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s6.title')}</h2>
                    <p>
                        {t('landing.privacidad.s6.p1Pre')}{' '}
                        <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/security">/security</Link>{' '}
                        <span className="text-sm text-ink-secondary">{t('landing.securityLinkNote')}</span>{' '}
                        {t('landing.privacidad.s6.p1Post')}
                    </p>
                    <p>
                        {t('landing.privacidad.s6.p2Pre')}{' '}
                        <a
                            className="inline-flex min-h-11 items-center text-accent-ink underline"
                            href="https://www.aepd.es"
                            rel="noreferrer"
                            target="_blank"
                        >
                            www.aepd.es
                        </a>
                        {t('landing.privacidad.s6.p2Post')}
                    </p>
                </section>

                <section id="privacidad-s7" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s7.title')}</h2>
                    <p>
                        {t('landing.privacidad.s7.p1')}
                    </p>
                    <p>
                        {t('landing.privacidad.s7.p2Pre')}{' '}
                        <a
                            className="inline-flex min-h-11 items-center text-accent-ink underline"
                            href="https://github.com/nicogarrr/gerarai"
                            rel="noreferrer"
                            target="_blank"
                        >
                            github.com/nicogarrr/gerarai
                        </a>
                        {t('landing.privacidad.s7.p2Post')}
                    </p>
                </section>

                <section id="privacidad-s8" className="scroll-mt-32">
                    <h2 className="text-xl font-semibold text-ink-heading">{t('landing.privacidad.s8.title')}</h2>
                    <p>
                        {t('landing.privacidad.s8.p')}
                    </p>
                </section>
            </article>

            <p className="mt-10 text-sm text-ink-secondary">
                {t('landing.privacidad.footer.pre')}{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/terminos">{t('landing.privacidad.footer.terms')}</Link>{' '}
                {t('landing.privacidad.footer.mid')}{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/metodologia">{t('landing.privacidad.footer.methodology')}</Link>{' '}
                ·{' '}
                <Link className="inline-flex min-h-11 items-center text-accent-ink underline" href="/cookies">{t('landing.privacidad.footer.cookies')}</Link>.
            </p>
        </main>
    );
}

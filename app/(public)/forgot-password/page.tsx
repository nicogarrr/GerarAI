import type { Metadata } from 'next';

import ForgotPasswordForm from '@/components/auth/ForgotPasswordForm';
import { isPasswordResetEmailConfigured } from '@/lib/auth/email';
import { SUPPORT_EMAIL_DISPLAY } from '@/lib/config/support-contact';
import { isLocale } from '@/lib/i18n/locale';
import { getT } from '@/lib/i18n/server';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
    title: t('landing.forgotPassword.metaTitle'),
    description: t('landing.forgotPassword.metaDescription'),
    robots: { index: false, follow: false },
    };
}

export default async function ForgotPasswordPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
    const [t, { lang }] = await Promise.all([getT(), searchParams]);
    const emailConfigured = isPasswordResetEmailConfigured();
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-lg px-4 py-12">
            <h1 className="text-3xl font-bold text-ink-heading">{t('landing.forgotPassword.h1')}</h1>
            {emailConfigured ? (
                <p className="mt-2 text-sm text-ink-secondary">
                    {t('landing.forgotPassword.bodyConfigured')}
                </p>
            ) : (
                <p className="mt-2 text-sm text-ink-secondary">
                    {t('landing.forgotPassword.bodyUnconfigured')}
                </p>
            )}
            <div className="mt-8">
                <ForgotPasswordForm
                    navigationLocale={isLocale(lang) ? lang : undefined}
                    emailConfigured={emailConfigured}
                    supportEmail={SUPPORT_EMAIL_DISPLAY}
                />
            </div>
        </main>
    );
}

import type { Metadata } from 'next';

import ResetPasswordForm from '@/components/auth/ResetPasswordForm';
import { isLocale } from '@/lib/i18n/locale';
import { getT } from '@/lib/i18n/server';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
    title: t('landing.resetPassword.metaTitle'),
    description: t('landing.resetPassword.metaDescription'),
    robots: { index: false, follow: false },
    };
}

export default async function ResetPasswordPage({
    searchParams,
}: {
    searchParams: Promise<{ token?: string; error?: string; lang?: string | string[] }>;
}) {
    const t = await getT();
    const params = await searchParams;
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-lg px-4 py-12">
            <h1 className="text-3xl font-bold text-ink-heading">{t('landing.resetPassword.h1')}</h1>
            <p className="mt-2 text-sm text-ink-secondary">
                {t('landing.resetPassword.body')}
            </p>
            <div className="mt-8">
                <ResetPasswordForm
                    navigationLocale={isLocale(params.lang) ? params.lang : undefined}
                    linkError={Boolean(params.error)}
                    token={params.token ?? ''}
                />
            </div>
        </main>
    );
}

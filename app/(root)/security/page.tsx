import type { Metadata } from 'next';
import Link from 'next/link';
import { requireAuthenticatedUser } from "@/lib/auth/require-user";
import { redirectToSignIn } from "@/lib/auth/sign-in-redirect";
import { getTwoFactorStatus } from "@/lib/actions/auth.actions";
import { getCredentialState } from "@/lib/auth/credential-account";
import { isPasswordResetEmailConfigured } from "@/lib/auth/email";
import TwoFactorSettings from "@/components/security/TwoFactorSettings";
import ChangePassword from "@/components/security/ChangePassword";
import PrivacySettings from "@/components/security/PrivacySettings";
import AnalyticsOptOut from "@/components/analytics/AnalyticsOptOut";
import SessionsSettings from "@/components/security/SessionsSettings";
import InstallApp from "@/components/pwa/InstallApp";
import { Panel } from "@/components/ui/panel";
import { getT } from '@/lib/i18n/server';
import { i18nPageTitle } from '@/lib/i18n/metadata';

export const dynamic = "force-dynamic";
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageTitle('security.page.metaTitle');
}

export default async function SecurityPage() {
    let user;
    try {
        user = await requireAuthenticatedUser();
    } catch {
        return redirectToSignIn();
    }

    const t = await getT();
    const status = await getTwoFactorStatus();
    // Cuenta OAuth-only (PAS-01): sin credential, la UI crea contraseña y
    // no pide una imposible para 2FA/borrado. Si no se puede saber, se
    // comporta como hasta ahora (hasPassword=true).
    const credential = await getCredentialState();
    const hasPassword = credential?.hasPassword ?? true;
    const emailResetAvailable = isPasswordResetEmailConfigured();

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-[1600px] space-y-8">
            <div>
                <h1 className="text-2xl font-bold text-white">{t('security.page.title')}</h1>
                <p className="text-sm text-gray-400 mt-1">
                    {t('security.page.accountOf')} <span className="text-gray-200">{user.email}</span>.
                </p>
            </div>

            {status.success ? (
                <TwoFactorSettings initiallyEnabled={Boolean(status.enabled)} hasPassword={hasPassword} />
            ) : (
                <section
                    role="alert"
                    data-testid="two-factor-unavailable"
                    className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-4 text-sm text-gray-300"
                >
                    {t('security.page.twoFactorUnknown')}
                </section>
            )}

            <Panel title={t('security.page.passwordTitle')} description={t(hasPassword ? 'security.page.passwordDescription' : 'security.page.passwordDescriptionOauth')}>
                <div className="space-y-4">
                    <ChangePassword hasPassword={hasPassword} />
                    {hasPassword && emailResetAvailable ? (
                        <>
                            <p className="text-sm text-gray-400">
                                {t('security.page.forgotBefore')}
                            </p>
                            <p className="mt-1 text-sm text-gray-400">
                                <Link className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href="/forgot-password">
                                    {t('security.page.forgotLink')}
                                </Link>
                                .
                            </p>
                        </>
                    ) : hasPassword ? (
                        <p className="text-sm text-gray-300">
                            {t('security.page.noSmtp')}
                        </p>
                    ) : null}
                </div>
            </Panel>

            <Panel
                title={t('security.page.sessionsTitle')}
                description={t('security.page.sessionsDescription')}
            >
                <SessionsSettings />
            </Panel>

            <Panel
                title={t('security.page.dataTitle')}
                description={t('security.page.dataDescription')}
            >
                <PrivacySettings email={user.email ?? ''} hasPassword={hasPassword} />
                <div className="mt-8 border-t border-gray-800 pt-6">
                    <AnalyticsOptOut />
                </div>
                <p className="mt-4 text-sm text-gray-400">
                    {t('security.page.journalExportNote')}{' '}
                    <Link className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href="/export">
                        {t('security.page.journalExportLink')}
                    </Link>
                    .
                </p>
            </Panel>

            <InstallApp />
        </main>
    );
}

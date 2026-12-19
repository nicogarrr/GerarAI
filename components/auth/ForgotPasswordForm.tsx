'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';

import { AuthFormFooterLink, AuthFormNotice, AuthFormResult } from '@/components/auth/form-bits';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { requestPasswordReset } from '@/lib/actions/password.actions';
import { recoveryHref } from '@/lib/auth/recovery-links';
import type { Locale } from '@/lib/i18n/locale';
import { isValidEmail, normalizeEmailInput } from '@/lib/validation/email';
import { useT } from '@/lib/i18n/client';

export default function ForgotPasswordForm({
    emailConfigured,
    supportEmail,
    navigationLocale,
}: {
    emailConfigured: boolean;
    supportEmail: string;
    navigationLocale?: Locale;
}) {
    const t = useT();
    const [email, setEmail] = useState('');
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState<string | null>(null);
    const [isError, setIsError] = useState(false);
    // Sin JS aún no hay onSubmit: un submit nativo sería GET con el email en la
    // URL. Botón deshabilitado hasta hidratar + method="post".
    const [hydrated, setHydrated] = useState(false);
    useEffect(() => { setHydrated(true); }, []);

    if (!emailConfigured) {
        return (
            <AuthFormNotice title={t('auth.forgotPassword.unavailableTitle')}>
                {t('auth.forgotPassword.unavailableBody')}{' '}
                <Link className="inline-flex min-h-11 items-center underline" href="/security">{t('auth.forgotPassword.securityLink')}</Link>.
                {supportEmail ? (
                    <> {t('auth.forgotPassword.unavailableContactPrefix')} <a className="inline-flex min-h-11 items-center underline" href={`mailto:${supportEmail}`}>{supportEmail}</a>.</>
                ) : (
                    <> {t('auth.forgotPassword.unavailableHelpPrefix')} <Link className="inline-flex min-h-11 items-center underline" href="/help">{t('auth.forgotPassword.helpLink')}</Link> {t('auth.forgotPassword.unavailableHelpSuffix')}</>
                )}
            </AuthFormNotice>
        );
    }

    const onSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        // Validación localizada por la app, no por el navegador:
        // la bubble nativa del navegador aparece en el idioma del navegador
        // («Please fill out this field.»), no en el de la app (medido en
        // prod a 375px, 3-dic-2026). Tras el error el foco vuelve al campo.
        // (trim defensivo: jsdom sanitiza el valor de type=email y no se
        //  puede testear ahí; la normalización definitiva la hace el servidor)
        const trimmed = normalizeEmailInput(email);
        if (!trimmed) {
            setMessage(t('auth.forgotPassword.emailRequired'));
            setIsError(true);
            document.getElementById('forgot-email')?.focus();
            return;
        }
        if (!isValidEmail(trimmed)) {
            setMessage(t('security.password.invalidEmail'));
            setIsError(true);
            document.getElementById('forgot-email')?.focus();
            return;
        }
        setBusy(true);
        try {
            const result = await requestPasswordReset(trimmed);
            setMessage(result.message);
            setIsError(result.kind === 'error');
        } catch {
            setMessage(t('auth.forgotPassword.requestError'));
            setIsError(true);
        } finally {
            setBusy(false);
        }
    };

    return (
        <form className="space-y-4" method="post" noValidate onSubmit={onSubmit}>
            <div>
                <Label htmlFor="forgot-email">{t('auth.forgotPassword.emailLabel')}</Label>
                <Input
                    aria-describedby={message && isError ? 'forgot-result' : undefined}
                    aria-invalid={message && isError ? true : undefined}
                    autoComplete="email"
                    autoCapitalize="none"
                    autoFocus
                    inputMode="email"
                    spellCheck={false}
                    className="mt-2 min-h-11"
                    id="forgot-email"
                    onChange={(event) => setEmail(event.target.value)}
                    required
                    type="email"
                    value={email}
                />
            </div>
            <Button className="min-h-11" disabled={!hydrated || busy} type="submit">
                {busy ? t('auth.forgotPassword.submitting') : t('auth.forgotPassword.submit')}
            </Button>
            <AuthFormResult id="forgot-result" message={message} isError={isError} neutral />
            <AuthFormFooterLink href={recoveryHref('/sign-in', navigationLocale)}>{t('auth.forgotPassword.backToSignIn')}</AuthFormFooterLink>
        </form>
    );
}

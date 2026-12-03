'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

import { AuthFormFooterLink, AuthFormNotice, AuthFormResult } from '@/components/auth/form-bits';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { resetPasswordWithToken } from '@/lib/actions/password.actions';
import { useT } from '@/lib/i18n/client';

export default function ResetPasswordForm({
    token,
    linkError,
}: {
    token: string;
    linkError: boolean;
}) {
    const t = useT();
    const router = useRouter();
    const [newPassword, setNewPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState<string | null>(null);
    const [isError, setIsError] = useState(false);
    const [done, setDone] = useState(false);
    // Sin JS aún no hay onSubmit: un submit nativo sería GET con la nueva
    // contraseña en la URL. Botón deshabilitado hasta hidratar + method="post".
    const [hydrated, setHydrated] = useState(false);
    useEffect(() => { setHydrated(true); }, []);
    const newPasswordRef = useRef<HTMLInputElement>(null);
    const errorDescribedBy = message && isError ? 'reset-result' : undefined;

    if (!token || linkError) {
        return (
            <AuthFormNotice title={t('auth.resetPassword.invalidLinkTitle')}>
                {t('auth.resetPassword.invalidLinkPrefix')} <Link className="inline-flex min-h-11 items-center underline" href="/forgot-password">{t('auth.resetPassword.invalidLinkLink')}</Link>.
            </AuthFormNotice>
        );
    }

    const confirmPasswordRef = useRef<HTMLInputElement>(null);

    const onSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        // Validación ES en cliente (convención del repo: la bubble nativa del
        // navegador aparece en el idioma del navegador, no de la app; medido
        // en prod a 375px, 3-dic-2026). Solo vacío y longitud: la
        // discrepancia la sigue validando el servidor (mensaje ES y foco ya
        // cubiertos por el canal existente). Foco al primer campo que falla.
        if (!newPassword) {
            setMessage(t('auth.resetPassword.required'));
            setIsError(true);
            newPasswordRef.current?.focus();
            return;
        }
        if (newPassword.length < 8 || newPassword.length > 128) {
            setMessage(t('auth.resetPassword.lengthError'));
            setIsError(true);
            newPasswordRef.current?.focus();
            return;
        }
        if (!confirmPassword) {
            setMessage(t('auth.resetPassword.required'));
            setIsError(true);
            confirmPasswordRef.current?.focus();
            return;
        }
        setBusy(true);
        try {
            const result = await resetPasswordWithToken({
                token,
                newPassword,
                confirmPassword,
            });
            setMessage(result.message);
            setIsError(!result.success);
            if (!result.success) newPasswordRef.current?.focus();
            if (result.success) {
                setDone(true);
                setNewPassword('');
                setConfirmPassword('');
                setTimeout(() => router.push('/sign-in'), 1200);
            }
        } catch {
            setMessage(t('auth.resetPassword.saveError'));
            setIsError(true);
            newPasswordRef.current?.focus();
        } finally {
            setBusy(false);
        }
    };

    return (
        <form className="space-y-4" method="post" noValidate onSubmit={onSubmit}>
            <div>
                <Label htmlFor="reset-new-password">{t('auth.resetPassword.newPasswordLabel')}</Label>
                <Input
                    aria-describedby={errorDescribedBy ? `${errorDescribedBy} reset-new-password-hint` : 'reset-new-password-hint'}
                    autoComplete="new-password"
                    className="mt-2 min-h-11"
                    disabled={done}
                    id="reset-new-password"
                    ref={newPasswordRef}
                    minLength={8}
                    onChange={(event) => setNewPassword(event.target.value)}
                    required
                    type="password"
                    value={newPassword}
                />
                <p id="reset-new-password-hint" className="mt-1 text-xs text-gray-500">{t('auth.resetPassword.newPasswordHint')}</p>
            </div>
            <div>
                <Label htmlFor="reset-confirm-password">{t('auth.resetPassword.confirmPasswordLabel')}</Label>
                <Input
                    aria-describedby={errorDescribedBy}
                    autoComplete="new-password"
                    className="mt-2 min-h-11"
                    disabled={done}
                    id="reset-confirm-password"
                    ref={confirmPasswordRef}
                    minLength={8}
                    onChange={(event) => setConfirmPassword(event.target.value)}
                    required
                    type="password"
                    value={confirmPassword}
                />
            </div>
            <Button className="min-h-11" disabled={!hydrated || busy || done} type="submit">
                {busy ? t('auth.resetPassword.submitting') : done ? t('auth.resetPassword.updated') : t('auth.resetPassword.submit')}
            </Button>
            <AuthFormResult id="reset-result" message={message} isError={isError} />
            <AuthFormFooterLink href="/sign-in">{t('auth.resetPassword.goToSignIn')}</AuthFormFooterLink>
        </form>
    );
}

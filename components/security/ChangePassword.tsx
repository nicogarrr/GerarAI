'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { AuthFormResult } from '@/components/auth/form-bits';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { changePassword, setPassword } from '@/lib/actions/password.actions';
import { useT } from '@/lib/i18n/client';

export default function ChangePassword({ hasPassword = true }: { hasPassword?: boolean }) {
    const t = useT();
    const router = useRouter();
    const [currentPassword, setCurrentPassword] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [busy, setBusy] = useState(false);
    // El error del servidor se queda en pantalla (un toast desaparece antes de
    // leerlo y no lo anuncia el lector de pantalla de forma fiable).
    const [errorMessage, setErrorMessage] = useState<string | null>(null);
    // Sin JS aún no hay onSubmit: un submit nativo sería GET con las
    // contraseñas en la URL. Botón deshabilitado hasta hidratar + method="post".
    const [hydrated, setHydrated] = useState(false);
    useEffect(() => { setHydrated(true); }, []);

    const onSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        setBusy(true);
        setErrorMessage(null);
        try {
            // OAuth-only (PAS-01): crear la primera contraseña, sin actual.
            const result = hasPassword
                ? await changePassword({ currentPassword, newPassword, confirmPassword })
                : await setPassword({ newPassword, confirmPassword });
            if (!result.success) {
                setErrorMessage(result.message);
                return;
            }
            setCurrentPassword('');
            setNewPassword('');
            setConfirmPassword('');
            toast.success(t('security.password.successTitle'), { description: result.message });
            // Tras crear la primera contraseña (OAuth) el servidor ya la
            // tiene: sin refresh hasPassword quedaba false y 2FA/borrado
            // seguían ocultos hasta recargar la página (PAS-01).
            router.refresh();
        } catch {
            setErrorMessage(t('security.password.sessionUnavailable'));
        } finally {
            setBusy(false);
        }
    };

    return (
        <form className="space-y-4" method="post" onSubmit={onSubmit} aria-label={t(hasPassword ? 'security.password.formAria' : 'security.password.formAriaSet')}>
            {!hasPassword ? (
                <p className="text-sm leading-6 text-gray-300">{t('security.password.oauthOnlyNote')}</p>
            ) : null}
            {hasPassword ? (
            <div>
                <Label htmlFor="current-password">{t('security.password.currentLabel')}</Label>
                <Input
                    autoComplete="current-password"
                    className="mt-2 min-h-11"
                    id="current-password"
                    onChange={(event) => setCurrentPassword(event.target.value)}
                    required
                    type="password"
                    value={currentPassword}
                />
            </div>
            ) : null}
            <div>
                <Label htmlFor="new-password">{t('security.password.newLabel')}</Label>
                <Input
                    autoComplete="new-password"
                    className="mt-2 min-h-11"
                    aria-describedby="new-password-hint"
                    id="new-password"
                    minLength={8}
                    onChange={(event) => setNewPassword(event.target.value)}
                    required
                    type="password"
                    value={newPassword}
                />
                <p className="mt-1 text-xs text-gray-500" id="new-password-hint">{t('security.password.lengthHint')}</p>
            </div>
            <div>
                <Label htmlFor="confirm-password">{t('security.password.confirmLabel')}</Label>
                <Input
                    autoComplete="new-password"
                    className="mt-2 min-h-11"
                    id="confirm-password"
                    minLength={8}
                    onChange={(event) => setConfirmPassword(event.target.value)}
                    required
                    type="password"
                    value={confirmPassword}
                />
            </div>
            <Button disabled={!hydrated || busy} type="submit">
                {busy ? t(hasPassword ? 'security.password.submitting' : 'security.password.setSubmitting') : t(hasPassword ? 'security.password.submit' : 'security.password.setSubmit')}
            </Button>
            <AuthFormResult message={errorMessage} isError />
        </form>
    );
}

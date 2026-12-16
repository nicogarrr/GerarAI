'use client';

import Link from 'next/link';
import { Hourglass, MailX } from 'lucide-react';

import { useT } from '@/lib/i18n/client';
import type { PendingAccountState } from '@/lib/auth/pending-account';

type Props = {
    state: PendingAccountState;
    /** Volver al formulario (p. ej. "usar otra cuenta" tras un 403 en login). */
    onBack?: () => void;
};

/**
 * Aviso de cuenta pendiente o rechazada. Lo comparten la pagina
 * /cuenta-pendiente y los formularios de acceso (lo pintan en el hueco del
 * formulario, sin navegar, porque el layout de (auth) redirige a /inicio a
 * cualquiera con sesion y el estado debe verse siempre).
 */
const AccountStatusNotice = ({ state, onBack }: Props) => {
    const t = useT();
    const pending = state === 'pendiente';
    const Icon = pending ? Hourglass : MailX;
    return (
        <div className="flex flex-col">
            <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-full bg-gray-500/10">
                <Icon className="h-5 w-5 text-gray-400" aria-hidden="true" />
            </div>
            <h1 className="form-title !mb-2">
                {t(pending ? 'auth.pendingAccount.pendingTitle' : 'auth.pendingAccount.rejectedTitle')}
            </h1>
            <p className="text-base leading-6 text-gray-300">
                {t(pending ? 'auth.pendingAccount.pendingBody' : 'auth.pendingAccount.rejectedBody')}
            </p>
            {pending && (
                <>
                    <p className="mt-3 text-base leading-6 text-gray-400">{t('auth.pendingAccount.pendingHint')}</p>
                    <p className="mt-5 text-base leading-6 text-gray-300">{t('auth.pendingAccount.pendingLearn')}</p>
                    <div className="mt-1 flex flex-wrap gap-x-5">
                        <Link
                            href="/metodologia"
                            className="inline-flex min-h-11 items-center text-base font-semibold text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline"
                        >
                            {t('auth.pendingAccount.pendingMethodologyLink')}
                        </Link>
                        <Link
                            href="/help"
                            className="inline-flex min-h-11 items-center text-base font-semibold text-teal-300 underline-offset-4 hover:text-teal-200 hover:underline"
                        >
                            {t('auth.pendingAccount.pendingHelpLink')}
                        </Link>
                    </div>
                </>
            )}
            <Link
                href="/sign-in"
                className="brand-btn mt-5 flex min-h-12 w-full items-center justify-center text-center"
            >
                {t('auth.pendingAccount.signInLink')}
            </Link>
            {onBack && (
                <button
                    type="button"
                    onClick={onBack}
                    className="mt-2 inline-flex min-h-11 w-full items-center justify-center text-base font-semibold text-gray-400 underline-offset-4 hover:underline"
                >
                    {t('auth.pendingAccount.backLink')}
                </button>
            )}
        </div>
    );
};

export default AccountStatusNotice;

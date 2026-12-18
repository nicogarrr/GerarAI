'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { useT } from '@/lib/i18n/client';
import { useAuthPublicHref } from '@/components/auth/AuthNavigationLocale';
import type { OAuthProviderId } from '@/lib/auth/oauth-providers';

/**
 * Botones «Continuar con Google/Apple/GitHub» de sign-in y sign-up.
 *
 * Solo se pintan los proveedores que el servidor dice configurados
 * (`configuredOAuthProviderIds`): sin credenciales no hay botón muerto.
 * El arranque es el endpoint de better-auth POST /api/auth/sign-in/social,
 * que devuelve la URL del proveedor; la cuenta nueva se crea aprobada en
 * el callback (lib/better-auth/auth.ts) y la existente con el mismo email
 * verificado se vincula sin duplicarse.
 */

const PROVIDER_LABEL: Record<OAuthProviderId, string> = {
    google: 'Google',
    apple: 'Apple',
    github: 'GitHub',
};

function ProviderIcon({ provider }: { provider: OAuthProviderId }) {
    if (provider === 'google') {
        return (
            <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5 shrink-0">
                <path fill="#4285F4" d="M23.5 12.3c0-.9-.1-1.5-.3-2.2H12v4.3h6.5c-.1 1.1-.8 2.7-2.4 3.8l3.7 2.9c2.2-2.1 3.7-5.1 3.7-8.8z" />
                <path fill="#34A853" d="M12 24c3.2 0 5.9-1.1 7.9-2.9l-3.7-2.9c-1 .7-2.4 1.2-4.2 1.2-3.2 0-5.9-2.1-6.8-5.1L1.3 17.2C3.3 21.2 7.3 24 12 24z" />
                <path fill="#FBBC05" d="M5.2 14.3c-.2-.7-.4-1.5-.4-2.3s.1-1.6.4-2.3L1.3 6.8C.5 8.4 0 10.1 0 12s.5 3.6 1.3 5.2l3.9-2.9z" />
                <path fill="#EA4335" d="M12 4.7c1.8 0 3 .8 3.7 1.4l3.3-3.2C17.9 1.1 15.2 0 12 0 7.3 0 3.3 2.8 1.3 6.8l3.9 2.9c.9-2.9 3.6-5 6.8-5z" />
            </svg>
        );
    }
    if (provider === 'apple') {
        return (
            <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5 shrink-0" fill="currentColor">
                <path d="M17.05 12.54c-.03-2.9 2.37-4.29 2.48-4.36-1.35-1.98-3.46-2.25-4.21-2.28-1.79-.18-3.5 1.06-4.4 1.06-.91 0-2.31-1.03-3.8-1-1.95.03-3.75 1.14-4.76 2.89-2.03 3.52-.52 8.74 1.46 11.6.97 1.4 2.12 2.97 3.63 2.91 1.46-.06 2.01-.94 3.77-.94s2.26.94 3.8.91c1.57-.02 2.57-1.42 3.52-2.83 1.11-1.62 1.57-3.19 1.6-3.27-.04-.02-3.07-1.18-3.09-4.69zM14.16 4.06c.8-.97 1.34-2.32 1.19-3.66-1.15.05-2.55.77-3.38 1.74-.74.86-1.39 2.23-1.22 3.55 1.29.1 2.6-.65 3.41-1.63z" />
            </svg>
        );
    }
    return (
        <svg aria-hidden="true" viewBox="0 0 24 24" className="size-5 shrink-0" fill="currentColor">
            <path d="M12 .5C5.65.5.5 5.65.5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.56v-2.17c-3.2.7-3.87-1.36-3.87-1.36-.52-1.33-1.28-1.68-1.28-1.68-1.04-.71.08-.7.08-.7 1.15.08 1.76 1.19 1.76 1.19 1.03 1.76 2.69 1.25 3.35.96.1-.75.4-1.25.72-1.54-2.55-.29-5.23-1.28-5.23-5.68 0-1.26.45-2.28 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11.1 11.1 0 0 1 5.8 0c2.21-1.49 3.18-1.18 3.18-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.83 1.19 3.09 0 4.41-2.69 5.38-5.25 1.28.41.36 1.28 1.06 0 .77-.01 1.55 0 1.76 0 .31.21.68.8.56A11.51 11.51 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5z" />
        </svg>
    );
}

type Props = {
    providers: readonly OAuthProviderId[];
    /** Ruta interna ya saneada a la que volver tras entrar. */
    callbackURL?: string;
    /** Ruta interna ya saneada si el proveedor devuelve error: conserva el
     *  destino (`?next=`) para que reintentar no pierda la página pedida. */
    errorCallbackURL?: string;
};

export default function SocialSignInButtons({ providers, callbackURL = '/inicio', errorCallbackURL = '/sign-in' }: Props) {
    const t = useT();
    const authHref = useAuthPublicHref();
    const [starting, setStarting] = useState<OAuthProviderId | null>(null);
    const [failed, setFailed] = useState(false);

    if (providers.length === 0) return null;

    const start = async (provider: OAuthProviderId) => {
        setFailed(false);
        setStarting(provider);
        try {
            const response = await fetch('/api/auth/sign-in/social', {
                method: 'POST',
                headers: { 'content-type': 'application/json' },
                body: JSON.stringify({
                    provider,
                    callbackURL,
                    errorCallbackURL,
                }),
            });
            const data = (await response.json().catch(() => null)) as { url?: unknown } | null;
            if (!response.ok || typeof data?.url !== 'string' || !data.url) {
                throw new Error('social sign-in start failed');
            }
            window.location.assign(data.url);
        } catch {
            setStarting(null);
            setFailed(true);
        }
    };

    return (
        <div className="mb-5">
            <div className="space-y-3">
                {providers.map((provider) => (
                    <button
                        key={provider}
                        type="button"
                        disabled={starting !== null}
                        onClick={() => void start(provider)}
                        className="flex min-h-12 w-full items-center justify-center gap-3 rounded-lg border border-gray-700 bg-gray-900/40 px-4 py-2.5 text-base font-medium text-gray-100 transition-colors hover:border-gray-500 hover:bg-gray-800/60 disabled:cursor-wait disabled:opacity-60"
                    >
                        <ProviderIcon provider={provider} />
                        {starting === provider
                            ? t('auth.social.starting')
                            : t('auth.social.continueWith', { provider: PROVIDER_LABEL[provider] })}
                    </button>
                ))}
            </div>
            {failed ? (
                <p role="alert" className="mt-3 rounded-lg border border-red-900/60 bg-red-950/20 p-3 text-base leading-6 text-red-200">
                    {t('auth.social.failed')}
                </p>
            ) : null}
            <p className="mt-2 flex flex-wrap items-center justify-center gap-x-1.5 text-center text-base leading-6 text-gray-400">
                <span>{t('auth.social.legalPrefix')}</span>
                <Link href={authHref('/terminos')} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center underline underline-offset-4 hover:text-gray-200">
                    {t('auth.signUp.termsLink')}
                </Link>
                <span>{t('auth.social.legalMiddle')}</span>
                <Link href={authHref('/privacidad')} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center underline underline-offset-4 hover:text-gray-200">
                    {t('auth.signUp.privacyLink')}
                </Link>
                <span>{t('auth.social.legalSuffix')}</span>
            </p>
            <div className="mt-3 flex items-center gap-3" aria-hidden="true">
                <span className="h-px flex-1 bg-gray-800" />
                <span className="text-base text-gray-400">{t('auth.social.or')}</span>
                <span className="h-px flex-1 bg-gray-800" />
            </div>
        </div>
    );
}

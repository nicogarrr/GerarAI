'use client';

import { useEffect, useState } from 'react';

import { usePathname } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import { isStandalone } from '@/lib/pwa/platform';

// Evento no estandarizado de Chromium (Chrome, Edge, Android). Safari/iOS y
// Firefox no lo emiten: allí la instalación se explica en Ajustes > Seguridad
// (InstallApp), este banner no sale.
type BeforeInstallPromptEvent = Event & {
    prompt: () => Promise<void>;
    userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
};

const DISMISS_KEY = 'pwa-install-dismissed-at';

/**
 * Rutas públicas y de acceso: el aviso de instalación no sale ahí. Quien
 * entra a iniciar sesión, leer la ayuda o seguir un recorrido no debe
 * encontrarse un banner de instalación; la oferta vive dentro de la app.
 */
const SUPPRESSED_PATHS: ReadonlySet<string> = new Set([
    '/', '/sign-in', '/sign-up', '/forgot-password', '/reset-password',
    '/cuenta-pendiente', '/help', '/metodologia', '/privacidad',
    '/terminos', '/cookies', '/estado', '/precios',
]);

export function isInstallBannerSuppressedPath(pathname: string | null): boolean {
    return pathname !== null && SUPPRESSED_PATHS.has(pathname);
}
const DISMISS_MS = 14 * 24 * 60 * 60 * 1000;

/** El «ahora no» se recuerda 14 días: el banner es discreto, no insistente. */
function dismissedRecently(now: number): boolean {
    try {
        const raw = window.localStorage.getItem(DISMISS_KEY);
        if (!raw) return false;
        const at = Number(raw);
        return Number.isFinite(at) && now - at < DISMISS_MS;
    } catch {
        // Modo privado o storage capado: no insistir tampoco.
        return true;
    }
}

/**
 * Banner discreto de instalación (PWA fase 1): aparece una sola vez cuando el
 * navegador declara la app instalable (beforeinstallprompt), se descarta con
 * «Ahora no» (recordado 14 días) y no sale nunca con la app ya instalada.
 */
export default function InstallPromptBanner() {
    const t = useT();
    const pathname = usePathname();
    const suppressed = isInstallBannerSuppressedPath(pathname);
    const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null);
    const [visible, setVisible] = useState(false);

    useEffect(() => {
        if (suppressed || isStandalone() || dismissedRecently(Date.now())) return;
        const onPrompt = (event: Event) => {
            event.preventDefault();
            setDeferred(event as BeforeInstallPromptEvent);
            setVisible(true);
        };
        const onInstalled = () => {
            setDeferred(null);
            setVisible(false);
        };
        window.addEventListener('beforeinstallprompt', onPrompt);
        window.addEventListener('appinstalled', onInstalled);
        return () => {
            window.removeEventListener('beforeinstallprompt', onPrompt);
            window.removeEventListener('appinstalled', onInstalled);
        };
    }, [suppressed]);

    function dismiss() {
        try {
            window.localStorage.setItem(DISMISS_KEY, String(Date.now()));
        } catch {
            // Sin storage no se puede recordar: se oculta solo en esta sesión.
        }
        setVisible(false);
    }

    async function install() {
        if (!deferred) return;
        await deferred.prompt();
        await deferred.userChoice;
        // El navegador solo deja usar el evento una vez.
        setDeferred(null);
        setVisible(false);
    }

    if (suppressed || !visible) return null;

    return (
        <div
            role="region"
            aria-label={t('ui.pwa.bannerAria')}
            className="fixed left-[calc(1rem+env(safe-area-inset-left))] right-[calc(1rem+env(safe-area-inset-right))] bottom-[calc(5rem+env(safe-area-inset-bottom))] z-50 rounded-lg border border-gray-700 bg-surface-1 p-4 shadow-lg shadow-black/40 md:left-auto md:bottom-[calc(1.5rem+env(safe-area-inset-bottom))] md:right-[calc(1.5rem+env(safe-area-inset-right))] md:max-w-sm"
        >
            <p className="text-sm text-gray-300">{t('ui.pwa.bannerText')}</p>
            <div className="mt-3 flex items-center gap-2">
                <button
                    type="button"
                    onClick={install}
                    className="inline-flex min-h-11 min-w-11 items-center rounded-lg bg-teal-500 px-4 py-1.5 text-sm font-semibold text-black hover:bg-teal-400"
                >
                    {t('ui.pwa.bannerInstall')}
                </button>
                <button
                    type="button"
                    onClick={dismiss}
                    className="inline-flex min-h-11 min-w-11 items-center rounded-lg border border-gray-700 px-4 py-1.5 text-sm text-gray-300 hover:border-gray-500 hover:text-gray-100"
                >
                    {t('ui.pwa.bannerDismiss')}
                </button>
            </div>
        </div>
    );
}

'use client';

import React, { useEffect, useRef, useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { isIos, isStandalone } from '@/lib/pwa/platform';
import { Button } from '@/components/ui/button';

// Evento no estandarizado de Chromium (Chrome, Edge, Android). Safari/iOS y
// Firefox no lo emiten: ahi solo se puede explicar el paso manual.
type BeforeInstallPromptEvent = Event & {
    prompt: () => Promise<void>;
    userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
};

type Mode = 'checking' | 'installed' | 'prompt' | 'ios' | 'manual';

export default function InstallApp() {
    const t = useT();
    const [mode, setMode] = useState<Mode>('checking');
    const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null);
    // Cerrojo de sesión: una vez instalada (por el botón o por fuera), un
    // beforeinstallprompt posterior NO reabre la oferta. Los listeners se
    // montan una sola vez, así que el candado no puede ser estado (closure).
    const installedRef = useRef(false);

    useEffect(() => {
        // Detección de plataforma (APIs solo de navegador) tras montar: el
        // setState no es síncrono dentro del efecto.
        queueMicrotask(() => {
            if (isStandalone()) {
                installedRef.current = true;
                setMode('installed');
                return;
            }
            setMode(isIos() ? 'ios' : 'manual');
        });
        const onPrompt = (event: Event) => {
            event.preventDefault();
            if (installedRef.current) return;
            setDeferred(event as BeforeInstallPromptEvent);
            setMode('prompt');
        };
        const onInstalled = () => {
            installedRef.current = true;
            setDeferred(null);
            setMode('installed');
        };
        window.addEventListener('beforeinstallprompt', onPrompt);
        window.addEventListener('appinstalled', onInstalled);
        return () => {
            window.removeEventListener('beforeinstallprompt', onPrompt);
            window.removeEventListener('appinstalled', onInstalled);
        };
    }, []);

    async function install() {
        if (!deferred) return;
        await deferred.prompt();
        const choice = await deferred.userChoice;
        // El navegador solo deja usar el evento una vez.
        setDeferred(null);
        if (choice.outcome === 'accepted') {
            installedRef.current = true;
            setMode('installed');
        } else {
            setMode('manual');
        }
    }

    return (
        <section
            data-testid="install-app"
            aria-labelledby="pwa-install-title"
            className="rounded-lg border border-gray-700/60 bg-surface-1 p-4 space-y-3"
        >
            <h2 id="pwa-install-title" className="text-lg font-semibold text-white">{t('ui.pwa.title')}</h2>
            {mode === 'checking' ? null : mode === 'installed' ? (
                <p className="text-sm text-gray-300">{t('ui.pwa.installed')}</p>
            ) : mode === 'prompt' ? (
                <>
                    <p className="text-sm text-gray-400">
                        {t('ui.pwa.description')}
                    </p>
                    <Button type="button" onClick={install}>
                        {t('ui.pwa.installButton')}
                    </Button>
                </>
            ) : mode === 'ios' ? (
                <p className="text-sm text-gray-400" data-testid="install-ios">
                    {t('ui.pwa.iosPre')} <span className="text-gray-200">{t('ui.pwa.iosShare')}</span>{t('ui.pwa.iosMid')}{' '}
                    <span className="text-gray-200">{t('ui.pwa.iosAddHome')}</span>{t('ui.pwa.iosPost')}
                </p>
            ) : (
                <p className="text-sm text-gray-400" data-testid="install-manual">
                    {t('ui.pwa.manualInstructions')}
                </p>
            )}
        </section>
    );
}

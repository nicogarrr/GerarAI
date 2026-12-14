'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';
import {
    registerPushDevice,
    removePushDevice,
    setPushPreference,
    type PushEventType,
    type PushStatus,
} from '@/lib/actions/push.actions';
import { fetchDeliveryChannels } from '@/lib/alerts/delivery-channels-fetch';
import { endpointHashHex } from '@/lib/pwa/endpoint-hash';
import { isIos, isStandalone } from '@/lib/pwa/platform';

// Etiquetas es enlazadas al diccionario: export de compatibilidad para los
// tests; la vista pinta con useT() via PUSH_TYPE_LABEL_KEYS.
import { PUSH_TYPE_LABEL_KEYS } from '@/lib/alerts/push-type-labels';
import esAlerts from '@/lib/i18n/messages/es/alerts.json';

export const PUSH_TYPE_LABELS: Record<PushEventType, string> = {
    macro_event: esAlerts.push.types.macroEvent,
    earnings: esAlerts.push.types.earnings,
    dca_levels: esAlerts.push.types.dcaLevels,
    valuation_levels: esAlerts.push.types.valuationLevels,
    new_filing: esAlerts.push.types.newFiling,
    thesis_broken: esAlerts.push.types.thesisBroken,
    insiders: esAlerts.push.types.insiders,
    shorts_rising: esAlerts.push.types.shortsRising,
    daily_digest: esAlerts.push.types.dailyDigest,
    price_alert: esAlerts.push.types.priceAlert,
    screen_new_matches: esAlerts.push.types.screenNewMatches,
};

type Support = 'checking' | 'unsupported' | 'ios-install' | 'denied' | 'ready';

/** Clave VAPID (base64url) a bytes, como pide pushManager.subscribe. */
export function urlBase64ToBytes(value: string): Uint8Array {
    const padded = value + '='.repeat((4 - (value.length % 4)) % 4);
    const raw = window.atob(padded.replace(/-/g, '+').replace(/_/g, '/'));
    return Uint8Array.from(raw, (char) => char.charCodeAt(0));
}

function bytesToBase64Url(buffer: ArrayBuffer | null): string {
    if (!buffer) return '';
    let binary = '';
    new Uint8Array(buffer).forEach((byte) => {
        binary += String.fromCharCode(byte);
    });
    return window.btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function detectSupport(): Support {
    // En iPhone, Web Push solo existe con la app añadida a la pantalla de
    // inicio (iOS 16.4 o posterior): sin eso el navegador no expone la API.
    if (isIos() && !isStandalone()) return 'ios-install';
    if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
        return 'unsupported';
    }
    return Notification.permission === 'denied' ? 'denied' : 'ready';
}

export default function PushNotifications({ refreshSignal = 0 }: { refreshSignal?: number }) {
    const ti = useT();
    const [support, setSupport] = useState<Support>('checking');
    const [status, setStatus] = useState<PushStatus | null>(null);
    const [statusLoading, setStatusLoading] = useState(true);
    const [loadFailed, setLoadFailed] = useState(false);
    const [thisDevice, setThisDevice] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const refresh = useCallback(async () => {
        let pushStatus: PushStatus | null = null;
        try {
            // UNA GET compartida con Telegram y correo (las tres lecturas
            // en paralelo en el servidor) en vez de una action de cliente
            // por canal: se ejecutaban EN SERIE (medido en prod, 7-dic-2026).
            ({ pushStatus } = await fetchDeliveryChannels());
            if (!pushStatus) throw new Error('push status ausente');
            setStatus(pushStatus);
            setLoadFailed(false);
        } catch {
            // No confundir una lectura fallida con preferencias vacías o un
            // servidor sin configurar. Conservamos el último estado leído.
            setLoadFailed(true);
        } finally {
            setStatusLoading(false);
        }
        if ('serviceWorker' in navigator) {
            const registration = await navigator.serviceWorker.getRegistration('/sw.js').catch(() => undefined);
            const subscription = await registration?.pushManager?.getSubscription().catch(() => null);
            setThisDevice(Boolean(subscription));
            // Autocuración fina: no basta el conteo de dispositivos —un
            // navegador olvidado con OTRO dispositivo vivo no se curaba—
            // sino si ESTE endpoint consta en el servidor (hash contra
            // hash). Con un servidor viejo sin endpoint_hashes, el conteo.
            if (subscription && pushStatus?.enabled === true && pushStatus.public_key) {
                const known = pushStatus.endpoint_hashes
                    ? pushStatus.endpoint_hashes.includes(await endpointHashHex(subscription.endpoint))
                    : pushStatus.devices > 0;
                if (known) return;
                // El navegador sigue suscrito pero el servidor no conoce
                // ESTE dispositivo (restauración de backup, limpieza).
                try {
                    await registerPushDevice({
                        endpoint: subscription.endpoint,
                        keys: {
                            p256dh: bytesToBase64Url(subscription.getKey('p256dh')),
                            auth: bytesToBase64Url(subscription.getKey('auth')),
                        },
                        user_agent: navigator.userAgent.slice(0, 200),
                    });
                } catch {
                    // Reintento en la próxima carga: no ensuciar la vista.
                }
            }
        }
    }, []);

    useEffect(() => {
        queueMicrotask(() => {
            setSupport(detectSupport());
            void refresh();
        });
    }, [refresh, refreshSignal]);

    async function retryStatus() {
        setBusy(true);
        try {
            await refresh();
        } finally {
            setBusy(false);
        }
    }

    async function enableDevice() {
        if (!status?.public_key) return;
        setBusy(true);
        setError(null);
        try {
            const permission = await Notification.requestPermission();
            if (permission !== 'granted') {
                setSupport(permission === 'denied' ? 'denied' : 'ready');
                return;
            }
            const registration = await navigator.serviceWorker.ready;
            const subscription =
                (await registration.pushManager.getSubscription()) ??
                (await registration.pushManager.subscribe({
                    userVisibleOnly: true,
                    applicationServerKey: urlBase64ToBytes(status.public_key) as BufferSource,
                }));
            await registerPushDevice({
                endpoint: subscription.endpoint,
                keys: {
                    p256dh: bytesToBase64Url(subscription.getKey('p256dh')),
                    auth: bytesToBase64Url(subscription.getKey('auth')),
                },
                user_agent: navigator.userAgent.slice(0, 200),
            });
            await refresh();
        } catch {
            setError(ti('alerts.push.errorEnable'));
        } finally {
            setBusy(false);
        }
    }

    async function disableDevice() {
        setBusy(true);
        setError(null);
        try {
            const registration = await navigator.serviceWorker.getRegistration('/sw.js');
            const subscription = await registration?.pushManager.getSubscription();
            if (subscription) {
                await removePushDevice(subscription.endpoint);
                await subscription.unsubscribe();
            }
            await refresh();
        } catch {
            setError(ti('alerts.push.errorDisable'));
        } finally {
            setBusy(false);
        }
    }

    async function toggle(eventType: PushEventType, enabled: boolean) {
        setBusy(true);
        setError(null);
        try {
            await setPushPreference(eventType, enabled);
            await refresh();
        } catch {
            setError(ti('alerts.push.errorSave'));
        } finally {
            setBusy(false);
        }
    }

    const serverReady = status?.enabled === true && Boolean(status.public_key);

    // ¿Se está pintando el botón «Activar avisos en este dispositivo»?
    // (misma condición que la rama `!thisDevice` de abajo). El motivo del
    // botón deshabilitado vive junto a él; el aviso genérico de abajo solo
    // se pinta cuando el botón no está visible, para no duplicar la frase.
    const enableVisible = support === 'ready' && !statusLoading && !thisDevice && !(status && !serverReady);

    return (
        <section data-testid="push-notifications" id="alertas-push" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5 space-y-3">
            <h2 className="text-lg font-semibold tracking-tight text-gray-100">{ti('alerts.push.title')}</h2>
            {support === 'checking' || (support === 'ready' && statusLoading) ? (
                <p role="status" className="h-5 text-sm text-gray-400" data-testid="push-loading-space">{ti('alerts.form.channelsLoading')}</p>
            ) : support === 'ios-install' ? (
                <p className="text-sm text-gray-400" data-testid="push-ios">
                    {ti('alerts.push.iosPre')}
                    <span className="text-gray-200">{ti('alerts.push.iosShare')}</span>{ti('alerts.push.iosMid')}
                    <span className="text-gray-200">{ti('alerts.push.iosAdd')}</span>{ti('alerts.push.iosPost')}
                </p>
            ) : support === 'unsupported' ? (
                <p className="text-sm text-gray-400" data-testid="push-unsupported">
                    {ti('alerts.push.unsupported')}
                </p>
            ) : status && !serverReady ? (
                <p className="text-sm text-gray-400" data-testid="push-server-off">
                    {ti('alerts.push.serverOff')}
                </p>
            ) : support === 'denied' ? (
                <p className="text-sm text-gray-400" data-testid="push-denied">
                    {ti('alerts.push.denied')}
                </p>
            ) : !thisDevice ? (
                <>
                    <p className="text-sm text-gray-400">
                        {ti('alerts.push.intro')}
                    </p>
                    <Button type="button" onClick={enableDevice} disabled={busy || loadFailed || !serverReady} aria-describedby={loadFailed ? 'push-enable-reason' : undefined}>
                        {ti('alerts.push.enable')}
                    </Button>
                    {loadFailed ? (
                        <p className="text-xs text-gray-400">{ti('alerts.push.enableDisabledLoad')}</p>
                    ) : null}
                    {/* Motivo visible del botón deshabilitado: sin estado, el botón nacía deshabilitado
                        sin decir por qué. El aviso y el reintento viven aquí,
                        junto al botón; el bloque de abajo no se pinta en este
                        caso para no duplicar la frase. */}
                    {loadFailed ? (
                        <div className="space-y-2">
                            <p id="push-enable-reason" role="alert" className="text-sm text-red-300">{ti('alerts.push.errorLoad')}</p>
                            <Button type="button" variant="outline" className="min-h-11" onClick={() => void retryStatus()} disabled={busy}>
                                {ti('alerts.push.retryLoad')}
                            </Button>
                        </div>
                    ) : !serverReady ? (
                        <p className="text-xs text-gray-500">{ti('alerts.push.serverOff')}</p>
                    ) : null}
                </>
            ) : (
                <>
                    <fieldset className="grid gap-2 sm:grid-cols-2" disabled={busy || loadFailed}>
                        <legend className="sr-only">{ti('alerts.push.legend')}</legend>
                        {(status?.preferences ?? []).map((pref) => (
                            <label key={pref.event_type} className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border border-gray-700/50 bg-surface-2/40 px-3 py-2 text-sm text-gray-200 transition-colors hover:border-gray-600/80">
                                <input
                                    type="checkbox"
                                    className="size-4 shrink-0 accent-teal-400"
                                    checked={pref.enabled}
                                    onChange={(event) => void toggle(pref.event_type, event.target.checked)}
                                />
                                <span>{PUSH_TYPE_LABELS[pref.event_type] ? ti(PUSH_TYPE_LABEL_KEYS[pref.event_type]) : pref.event_type}</span>
                            </label>
                        ))}
                    </fieldset>
                    <Button type="button" variant="outline" onClick={disableDevice} disabled={busy || loadFailed}>
                        {ti('alerts.push.disable')}
                    </Button>
                </>
            )}
            {loadFailed && !enableVisible ? (
                <div className="space-y-2">
                    <p role="alert" className="text-sm text-red-300">{ti('alerts.push.errorLoad')}</p>
                    <Button type="button" variant="outline" className="min-h-11" onClick={() => void retryStatus()} disabled={busy}>
                        {ti('alerts.push.retryLoad')}
                    </Button>
                </div>
            ) : null}
            {error ? (
                <p role="alert" className="text-sm text-red-300">
                    {error}
                </p>
            ) : null}
        </section>
    );
}

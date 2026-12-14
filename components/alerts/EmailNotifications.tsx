'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';
import {
    setEmailAlertPreference,
    type EmailAlertStatus,
} from '@/lib/actions/email-alerts.actions';
import { fetchDeliveryChannels } from '@/lib/alerts/delivery-channels-fetch';
import type { PushEventType } from '@/lib/alerts/push-event-types';
import { PUSH_TYPE_LABEL_KEYS } from '@/lib/alerts/push-type-labels';

/**
 * Avisos por correo a la direccion propia del usuario (la de su sesion), con
 * opt-in por tipo. Sin SMTP en el servidor la seccion avisa y no deja activar.
 */
export default function EmailNotifications({ refreshSignal = 0 }: { refreshSignal?: number }) {
    const ti = useT();
    const [status, setStatus] = useState<EmailAlertStatus | null>(null);
    const [busy, setBusy] = useState(false);
    const [loadError, setLoadError] = useState(false);
    const [saveError, setSaveError] = useState<PushEventType | null>(null);
    const [reading, setReading] = useState(false);

    const refresh = useCallback(async () => {
        try {
            // UNA GET compartida con Telegram y push (las tres lecturas en
            // paralelo en el servidor) en vez de una action de cliente por
            // canal: se ejecutaban EN SERIE (medido en prod, 7-dic-2026).
            const { emailStatus } = await fetchDeliveryChannels();
            if (!emailStatus) throw new Error('email status ausente');
            setStatus(emailStatus);
            setLoadError(false);
        } catch {
            // Advertir, no ocultar: se conserva el último estado conocido y se
            // avisa del fallo. Antes setStatus(null) dejaba el placeholder
            // invisible para siempre, también tras guardar.
            setLoadError(true);
        }
    }, []);

    useEffect(() => {
        queueMicrotask(() => {
            void refresh();
        });
    }, [refresh, refreshSignal]);

    async function retryLoad() {
        if (reading || busy) return;
        setReading(true);
        try {
            await refresh();
        } finally {
            setReading(false);
        }
    }

    async function toggle(eventType: PushEventType, enabled: boolean) {
        setBusy(true);
        try {
            await setEmailAlertPreference(eventType, enabled);
            setSaveError(current => current === eventType ? null : current);
            setStatus(current => current && ({ ...current, preferences: current.preferences.map(pref =>
                pref.event_type === eventType ? { ...pref, enabled } : pref,
            ) }));
            await refresh();
        } catch {
            setSaveError(eventType);
        } finally {
            setBusy(false);
        }
    }

    return (
        <section data-testid="email-notifications" id="alertas-email" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5 space-y-3">
            <h2 className="text-lg font-semibold tracking-tight text-gray-100">{ti('alerts.email.title')}</h2>
            {!status ? (loadError ? null : (
                <p role="status" className="h-5 text-sm text-gray-400" data-testid="email-loading-space">{ti('alerts.email.reading')}</p>
            )) : !status.smtp ? (
                <p className="text-sm text-gray-400" data-testid="email-server-off">
                    {ti('alerts.email.serverOff')}
                </p>
            ) : !status.email ? (
                <p className="text-sm text-gray-400" data-testid="email-no-binding">
                    {ti('alerts.email.noBinding')}
                </p>
            ) : (
                <>
                    <p className="text-sm text-gray-400" data-testid="email-bound-address">
                        {ti('alerts.email.intro')} <span className="text-gray-200">{status.email}</span>
                    </p>
                    <fieldset className="grid gap-2 sm:grid-cols-2" disabled={busy || reading}>
                        <legend className="sr-only">{ti('alerts.email.legend')}</legend>
                        {status.preferences.map((pref) => (
                            <label key={pref.event_type} className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border border-gray-700/50 bg-surface-2/40 px-3 py-2 text-sm text-gray-200 transition-colors hover:border-gray-600/80">
                                <input
                                    type="checkbox"
                                    className="size-4 shrink-0 accent-teal-400"
                                    checked={pref.enabled}
                                    onChange={(event) => void toggle(pref.event_type, event.target.checked)}
                                />
                                <span>{ti(PUSH_TYPE_LABEL_KEYS[pref.event_type])}</span>
                            </label>
                        ))}
                    </fieldset>
                </>
            )}
            {loadError ? <p role="alert" className="text-sm text-red-300" data-testid="email-load-error">{ti('alerts.email.errorLoad')}</p> : null}
            {saveError ? <p role="alert" className="text-sm text-red-300" data-testid="email-save-error">{ti('alerts.email.errorSave')} {ti('alerts.email.saveNotRetried')}</p> : null}
            {loadError || saveError ? (
                <Button type="button" variant="outline" className="h-auto min-h-11 min-w-0 max-w-full whitespace-normal wrap-anywhere py-2 text-left" onClick={() => void retryLoad()} disabled={busy || reading} aria-busy={reading}>
                    {reading ? ti('alerts.email.reading') : ti('alerts.email.retryLoad')}
                </Button>
            ) : null}
        </section>
    );
}

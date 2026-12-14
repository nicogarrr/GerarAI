'use client';

import { useCallback, useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { InfoTip } from '@/components/ui/info-tip';
import {
    getSessionBriefingPreference,
    setSessionBriefingPreference,
} from '@/lib/actions/session-briefings.actions';
import { useT } from '@/lib/i18n/client';

/**
 * Interruptor de briefings de sesión. Si el data-engine tiene el flag
 * apagado, no pinta nada: la página de alertas queda como estaba.
 */
export default function SessionBriefingsToggle() {
    const ti = useT();
    const [available, setAvailable] = useState(false);
    const [enabled, setEnabled] = useState(false);
    const [failed, setFailed] = useState(false);
    const [busy, setBusy] = useState(false);

    const load = useCallback(async () => {
        try {
            const state = await getSessionBriefingPreference();
            setAvailable(Boolean(state?.available));
            setEnabled(Boolean(state?.enabled));
            setFailed(false);
        } catch {
            setFailed(true);
        }
    }, []);

    useEffect(() => {
        queueMicrotask(() => {
            void load();
        });
    }, [load]);

    async function toggle(next: boolean) {
        if (busy) return;
        setBusy(true);
        setFailed(false);
        const previous = enabled;
        setEnabled(next);
        try {
            const state = await setSessionBriefingPreference(next);
            if (!state?.available) {
                setAvailable(false);
                setEnabled(false);
                return;
            }
            setEnabled(Boolean(state.enabled));
        } catch {
            setEnabled(previous);
            setFailed(true);
        } finally {
            setBusy(false);
        }
    }

    if (!available && !failed) return null;

    if (!available && failed) {
        return (
            <section
                aria-label={ti('alerts.sessionBriefings.title')}
                className="surface-card rounded-lg border border-gray-700/60 bg-surface-1 p-4 sm:p-6"
            >
                <p role="alert" className="text-sm text-red-300">{ti('alerts.sessionBriefings.errorLoad')}</p>
                <Button type="button" variant="outline" className="mt-3 min-h-11" onClick={() => void load()} disabled={busy}>
                    {ti('alerts.sessionBriefings.retry')}
                </Button>
            </section>
        );
    }

    return (
        <section
            aria-label={ti('alerts.sessionBriefings.title')}
            className="surface-card rounded-lg border border-gray-700/60 bg-surface-1 p-4 sm:p-6"
        >
            <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-gray-100">{ti('alerts.sessionBriefings.title')}</h2>
                <InfoTip label={ti('alerts.sessionBriefings.title')}>{ti('alerts.sessionBriefings.info')}</InfoTip>
            </div>
            <label className="mt-3 flex min-h-11 cursor-pointer items-center gap-3 text-sm text-gray-200">
                <input
                    type="checkbox"
                    className="size-4 shrink-0 accent-teal-400"
                    checked={enabled}
                    disabled={busy}
                    onChange={(event) => void toggle(event.target.checked)}
                />
                <span>{ti('alerts.sessionBriefings.toggle')}</span>
            </label>
            {failed ? (
                <p role="alert" className="mt-2 text-sm text-red-300">{ti('alerts.sessionBriefings.errorSave')}</p>
            ) : null}
        </section>
    );
}

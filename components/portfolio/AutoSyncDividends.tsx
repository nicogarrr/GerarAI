'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

import { syncPortfolioDividends } from '@/lib/actions/portfolio.actions';
import { useT } from '@/lib/i18n/client';

// Todos los montajes activos esperan la misma ingesta, también en StrictMode.
const inFlight = new Map<string, Promise<void>>();

/**
 * Primera sincronización de dividendos automática.
 *
 * La proyección necesita una ingesta previa; sin ella la pestaña parecía
 * vacía hasta que el usuario descubría el botón. Se intenta una vez por
 * sesión y navegador: si falla, se retira la marca y queda el botón manual.
 */
export default function AutoSyncDividends({ userId }: { userId: string }) {
    const t = useT();
    const router = useRouter();
    const [state, setState] = useState<'working' | 'failed' | 'done'>('working');

    useEffect(() => {
        const key = `gerarai:dividends-auto-sync:${userId}`;
        let active = true;
        let task = inFlight.get(userId);
        if (!task) {
            try {
                if (sessionStorage.getItem(key) === 'done') {
                    setState('done');
                    return () => { active = false; };
                }
                sessionStorage.setItem(key, 'running');
            } catch {
                // Sin sessionStorage se comparte igualmente la promesa local.
            }
            task = (async () => {
                try {
                    const summary = await syncPortfolioDividends(userId);
                    // A15 flujos: un 200 con 0 empresas sincronizadas no es
                    // «hecho»: marcarlo done dejaba la pestaña vacía toda la
                    // sesión sin reintento. Cae al estado failed (botón manual).
                    if (summary && summary.companies > 0 && summary.synced === 0) {
                        throw new Error('dividends-auto-sync-zero-coverage');
                    }
                    try { sessionStorage.setItem(key, 'done'); } catch { /* sin storage */ }
                } catch (error) {
                    try { sessionStorage.removeItem(key); } catch { /* sin storage */ }
                    throw error;
                } finally {
                    inFlight.delete(userId);
                }
            })();
            inFlight.set(userId, task);
        }
        setState('working');
        void task.then(() => {
            if (active) {
                setState('done');
                router.refresh();
            }
        }, () => {
            if (active) setState('failed');
        });
        return () => { active = false; };
    }, [router, userId]);

    if (state === 'working') {
        return <p role="status" className="text-sm text-gray-400">{t('portfolio.dividends.autoSync')}</p>;
    }
    if (state === 'failed') {
        return <p role="status" className="text-sm text-amber-300">{t('portfolio.dividends.autoSyncFailed')}</p>;
    }
    return null;
}

'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

import { syncPortfolioDividends } from '@/lib/actions/portfolio.actions';
import { useT } from '@/lib/i18n/client';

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
        try {
            const previous = sessionStorage.getItem(key);
            if (previous === 'done' || previous === 'running') {
                setState('done');
                return () => { active = false; };
            }
            // Marca de intento en curso: evita dos montajes simultáneos.
            sessionStorage.setItem(key, 'running');
        } catch {
            // Sin sessionStorage (modo privado estricto) se intenta igual.
        }
        void (async () => {
            try {
                await syncPortfolioDividends(userId);
                try { sessionStorage.setItem(key, 'done'); } catch { /* sin storage */ }
                if (active) {
                    setState('done');
                    router.refresh();
                }
            } catch {
                try { sessionStorage.removeItem(key); } catch { /* sin storage */ }
                if (active) setState('failed');
            }
        })();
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

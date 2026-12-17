'use client';

import { useEffect, useState } from 'react';
import { AnalystTargetsView } from './AnalystTargetsView';
import { AnalystHistorySkeleton, AnalystHistoryView } from './AnalystHistoryView';
import type { AnalystTargets } from '@/lib/research/analyst-targets';
import type { AnalystHistory } from '@/lib/research/analyst-history';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { useT } from '@/lib/i18n/client';

// Cada panel lee su route handler GET propio: las server actions de un
// cliente se ejecutan EN SERIE (medido en prod 8-dic-2026: 7245ms + 1713ms
// frío en /research/KO) y con fetch paralelos cada panel pinta en cuanto
// llega. Mismo contrato {data, error} que app/api/home/* y null honesto
// (nunca un dato inventado) cuando la sección no está disponible.
async function readSection<T>(url: string, timeoutMs: number): Promise<T | null> {
    try {
        const response = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(timeoutMs) });
        if (!response.ok) return null;
        const body = (await response.json()) as { data?: T | null } | null;
        return body?.data ?? null;
    } catch {
        return null;
    }
}

// Un peldaño por encima del presupuesto del motor (14s/25s en lib/research/*).
const readAnalystTargets = (symbol: string) =>
    readSection<AnalystTargets>(`/api/companies/${encodeURIComponent(symbol)}/analyst-targets`, 16000);
const readAnalystHistory = (symbol: string) =>
    readSection<AnalystHistory>(`/api/companies/${encodeURIComponent(symbol)}/analyst-history`, 27000);

function usePanel<T>(symbol: string, read: (symbol: string) => Promise<T | null>, initial?: Promise<T | null>) {
    const [loaded, setLoaded] = useState<{ symbol: string; value: T | null } | null>(null);
    useEffect(() => {
        let active = true;
        // RSC Flight thenables are awaitable but catch() need not return a Promise.
        // Assimilate before chaining, including rejected server reads.
        void Promise.resolve(initial ?? read(symbol)).catch(() => null).then((value) => {
            if (active) setLoaded({ symbol, value });
        });
        return () => { active = false; };
    }, [symbol, read, initial]);
    return loaded?.symbol === symbol ? loaded : null;
}

const noQuote = async (): Promise<ExtendedQuote | null> => null;

/** `quote`: la cotización de la cabecera (nunca rechaza); el panel espera a que resuelva para no cambiar de precio después de pintar. */
export function DeferredAnalystTargets({ symbol, currency, initial, quote }: { symbol: string; currency?: string | null; initial?: Promise<AnalystTargets | null>; quote?: Promise<ExtendedQuote | null> }) {
    const data = usePanel(symbol, readAnalystTargets, initial);
    const header = usePanel(symbol, noQuote, quote);
    const t = useT();
    // Esqueleto con la forma del panel, no un «Cargando…» suelto: la
    // ausencia de objetivos solo se declara cuando la lectura resolvió.
    return data && header ? <AnalystTargetsView data={data.value} currency={currency} headerQuote={header.value} />
        : (
            <section aria-busy="true" className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="analyst-targets-loading">
                <p className="text-sm text-gray-400" role="status">{t('common.states.loading')}</p>
                <div aria-hidden="true" className="mt-3 space-y-2">
                    <div className="h-3 w-2/3 animate-pulse rounded bg-gray-800" />
                    <div className="h-3 w-1/2 animate-pulse rounded bg-gray-800" />
                    <div className="h-3 w-3/5 animate-pulse rounded bg-gray-800" />
                </div>
            </section>
        );
}

export function DeferredAnalystHistory({ symbol, quote }: { symbol: string; quote?: Promise<ExtendedQuote | null> }) {
    const data = usePanel(symbol, readAnalystHistory);
    // Como el panel de objetivos: esperar a la cotización de la cabecera
    // antes de pintar, para que el potencial no cambie de precio después.
    const header = usePanel(symbol, noQuote, quote);
    return data && header ? <AnalystHistoryView data={data.value} headerQuote={header.value} /> : <AnalystHistorySkeleton />;
}

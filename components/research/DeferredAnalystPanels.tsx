'use client';

import { useEffect, useState } from 'react';
import { readAnalystHistory, readAnalystTargets } from '@/lib/actions/analyst-panels.actions';
import { AnalystTargetsView } from './AnalystTargetsView';
import { AnalystHistorySkeleton, AnalystHistoryView } from './AnalystHistoryView';
import type { AnalystTargets } from '@/lib/research/analyst-targets';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { useT } from '@/lib/i18n/client';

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
    return data && header ? <AnalystTargetsView data={data.value} currency={currency} headerQuote={header.value} />
        : <p role="status" className="p-3 text-xs text-gray-400">{t('common.states.loading')}</p>;
}

export function DeferredAnalystHistory({ symbol }: { symbol: string }) {
    const data = usePanel(symbol, readAnalystHistory);
    return data ? <AnalystHistoryView data={data.value} /> : <AnalystHistorySkeleton />;
}

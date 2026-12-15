'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2, Play } from 'lucide-react';

import { backfillLibraryIndex } from '@/lib/actions/research-tools.actions';
import { drainLibraryBackfill } from '@/lib/knowledge/backfill-loop';
import { useFormat, useT } from '@/lib/i18n/client';

/**
 * Botón del aviso «fragmentos pendientes» de Biblioteca, con progreso.
 *
 * Antes el aviso contaba los pendientes sin ninguna salida en la app: la
 * única reparación era un script de operador. Cada pulsación drena el
 * backlog lote a lote (backend acotado, sin borrar lo ya buscable) hasta
 * vaciarlo o hasta que un lote no progresa. La barra enseña el % buscable
 * de partida y se mueve con cada lote: con miles de pendientes, un texto
 * suelto no decía cuánto falta ni si aquello avanzaba.
 */
export function LibraryIndexBackfillButton({
    indexedChunks,
    totalChunks,
    pendingChunks,
}: {
    indexedChunks: number;
    totalChunks: number;
    pendingChunks: number;
}) {
    const t = useT();
    const f = useFormat();
    const router = useRouter();
    const [running, setRunning] = useState(false);
    const [message, setMessage] = useState<string | null>(null);
    const [liveRemaining, setLiveRemaining] = useState(pendingChunks);

    const searchable = Math.max(indexedChunks, Math.max(0, totalChunks - liveRemaining));
    const pct = totalChunks > 0 ? Math.min(100, Math.round(1000 * searchable / totalChunks) / 10) : 100;

    async function run() {
        if (running) return;
        setRunning(true);
        setMessage(null);
        const result = await drainLibraryBackfill(backfillLibraryIndex, (indexed, left) => {
            setLiveRemaining(left);
            setMessage(t('knowledge.indexBackfillDone', {
                indexed: f.formatNumber(indexed),
                remaining: f.formatNumber(left),
            }));
        });
        if (result.chunksMissingAfter !== null) setLiveRemaining(result.chunksMissingAfter);
        if (result.ok || result.chunksIndexed > 0) {
            setMessage(t('knowledge.indexBackfillDone', {
                indexed: f.formatNumber(result.chunksIndexed),
                remaining: f.formatNumber(result.chunksMissingAfter ?? 0),
            }));
            // Los totales de la página se recalculan en servidor.
            router.refresh();
        } else {
            setMessage(t('knowledge.indexBackfillError'));
        }
        setRunning(false);
    }

    return (
        <span className="mt-3 block min-w-0">
            <span className="flex min-w-0 flex-wrap items-center gap-3">
                <button
                    type="button"
                    onClick={run}
                    disabled={running}
                    aria-busy={running}
                    data-testid="library-index-backfill"
                    className="inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-lg bg-teal-500/15 px-5 py-3 text-base font-medium text-teal-200 ring-1 ring-inset ring-teal-500/40 transition hover:bg-teal-500/25 disabled:cursor-wait disabled:opacity-70 sm:w-auto"
                >
                    {running
                        ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                        : <Play aria-hidden="true" className="h-4 w-4" />}
                    {running ? t('knowledge.indexBackfilling') : t('knowledge.indexBackfill')}
                </button>
                <span className="min-w-0 flex-1 break-words text-base leading-7 text-gray-300">
                    {message ?? t('knowledge.indexBackfillHint')}
                </span>
            </span>
            <span className="mt-3 block min-w-0">
                <span className="block text-base font-medium tabular-nums text-gray-200">
                    {t('knowledge.indexSearchableProgress', {
                        pct: f.formatNumber(pct, { maximumFractionDigits: 1 }),
                        indexed: f.formatNumber(searchable),
                        chunks: f.formatNumber(totalChunks),
                    })}
                </span>
                <span
                    role="progressbar"
                    aria-label={t('knowledge.indexSearchableProgress', {
                        pct: f.formatNumber(pct, { maximumFractionDigits: 1 }),
                        indexed: f.formatNumber(searchable),
                        chunks: f.formatNumber(totalChunks),
                    })}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={pct}
                    data-testid="library-index-progress"
                    className="mt-2 block h-2.5 w-full overflow-hidden rounded-full bg-gray-800"
                >
                    <span
                        className="block h-full rounded-full bg-teal-400 transition-[width] duration-500"
                        style={{ width: `${pct}%` }}
                    />
                </span>
            </span>
            {message ? <span aria-live="polite" className="sr-only" role="status">{message}</span> : null}
        </span>
    );
}

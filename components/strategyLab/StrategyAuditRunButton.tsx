'use client';

import { useState } from 'react';
import { Loader2, Play } from 'lucide-react';
import { runStrategyAudit, type StrategyAuditRunResult } from '@/lib/actions/strategy-lab.actions';
import { useT } from '@/lib/i18n/client';

/**
 * Disparo de la auditoría de estrategias desde la propia página.
 *
 * Antes el vacío solo explicaba que faltaba ejecutar la auditoría, pero
 * no había forma de ejecutarla desde la app ni corrida programada: el
 * veredicto no podía llegar nunca. El motor es idempotente por huella
 * del panel, así que pulsar con los mismos datos devuelve el veredicto
 * ya calculado sin recalcular el lote.
 */
export function StrategyAuditRunButton() {
    const t = useT();
    const [running, setRunning] = useState(false);
    const [result, setResult] = useState<StrategyAuditRunResult | null>(null);

    async function run() {
        if (running) return;
        setRunning(true);
        setResult(null);
        try {
            const outcome = await runStrategyAudit();
            setResult(outcome);
            if (outcome.estado === 'ok' || outcome.estado === 'ya_calculado') {
                // La página es force-dynamic: recargar trae los veredictos
                // recién guardados sin inventar estado local.
                window.location.reload();
                return;
            }
        } catch {
            setResult({ estado: 'error' });
        }
        setRunning(false);
    }

    const message = result === null ? null
        : result.estado === 'historia_insuficiente' ? t('labels.backendValues.insufficient_data')
        : result.estado === 'datos_pendientes'
            ? t('propicks.audit.runMissing', { series: result.faltan.join(', ') || '—' })
            : result.estado === 'desactivada'
                ? t('propicks.audit.runDisabled')
                : result.estado === 'error'
                    ? t('propicks.audit.runError')
                    : t('propicks.audit.runDone');

    return (
        <span className="inline-flex flex-wrap items-center gap-2">
            <button
                type="button"
                onClick={run}
                disabled={running}
                aria-busy={running}
                data-testid="strategy-audit-run"
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-teal-500/15 px-4 text-sm font-medium text-teal-200 ring-1 ring-inset ring-teal-500/40 transition hover:bg-teal-500/25 disabled:cursor-wait disabled:opacity-70"
            >
                {running
                    ? <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                    : <Play aria-hidden="true" className="h-4 w-4" />}
                {running ? t('propicks.audit.running') : t('propicks.audit.runNow')}
            </button>
            {message ? (
                <span role="status" className="text-sm text-zinc-400">{message}</span>
            ) : null}
        </span>
    );
}

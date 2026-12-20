'use client';

import { useRef, useState, type SyntheticEvent } from 'react';
import { Button } from '@/components/ui/button';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { useT } from '@/lib/i18n/client';
import { lazyToast as toast } from '@/lib/lazy-toast';
import {
    archiveAlertBacklog,
    bulkSnoozeAutomaticRules,
    bulkUnsnoozeAutomaticRules,
    getAlertBacklogSummary,
    type AlertBacklogSummary,
} from '@/lib/actions/alerts.actions';
import { actionableCount, type OpenAlertsCount } from '@/lib/alerts/badge';

/**
 * «Qué cambió y si requiere acción», poda del backlog y pausa en bloque
 * de reglas automáticas (auditoría 2026-12-15: 4.661 hechos y 738 de
 * 741 reglas automáticas). El detalle vive plegado y su lectura (otra
 * proyección del motor, alcance abierto+reconocido) solo se pide al
 * desplegarlo: pedirla al montar competía con la bandeja exacta y sus
 * contadores por una cifra que nadie está mirando todavía. Archivar y
 * pausar piden confirmación con el conteo exacto y nunca tocan
 * crítica/alta efectiva ni reglas propias.
 */
export function AlertBacklogPanel({ onChanged, openCount }: {
    onChanged?: () => void;
    /**
     * Conteo abierto de la bandeja ya pintada (la misma lectura que el
     * cuerpo y la campana). Fuente única de los contadores de esta
     * cabecera: el resumen del backlog se lee aparte y en otro momento,
     * y pintar sus cifras junto a las de la bandeja daba 68/2.217 en la
     * cabecera frente a 67/2.216 en el cuerpo. Sin conteo de bandeja
     * (null) no se afirman contadores; el resumen solo aporta reglas,
     * poda, copias agrupadas y reconocidas.
     */
    openCount: OpenAlertsCount | null;
}) {
    const ti = useT();
    const [summary, setSummary] = useState<AlertBacklogSummary | null>(null);
    const [busy, setBusy] = useState(false);
    const [refreshFailed, setRefreshFailed] = useState(false);
    const [confirm, setConfirm] = useState<'archive' | 'pause' | null>(null);
    // Primera lectura pedida (al desplegar) o no: sin desplegar no hay
    // petición ni bloque de error; el resumen plegado no afirma cifras.
    const requested = useRef(false);
    const [loading, setLoading] = useState(false);
    // Despliegue controlado: al llegar el resumen el <details> se
    // sustituye por el completo y sin estado volvería a cerrarse en la
    // cara de quien acaba de abrirlo.
    const [open, setOpen] = useState(false);
    const onToggle = (event: SyntheticEvent<HTMLDetailsElement>) => {
        setOpen(event.currentTarget.open);
        if (event.currentTarget.open && !requested.current) void reload();
    };

    const reload = async () => {
        requested.current = true;
        setLoading(true);
        try {
            setSummary(await getAlertBacklogSummary());
            setRefreshFailed(false);
        } catch {
            setSummary(null);
            setRefreshFailed(true);
        } finally {
            setLoading(false);
        }
    };

    if (refreshFailed) {
        return (
            <section aria-label={ti('alerts.backlog.title')} className="mb-4 rounded-lg border border-gray-700/50 bg-surface-2 p-3">
                <p role="alert" className="text-sm text-gray-200">{ti('ui.system.failedDetail')}</p>
                <Button type="button" variant="outline" className="mt-2 min-h-11" disabled={busy} aria-busy={busy} onClick={async () => {
                    if (busy) return;
                    setBusy(true);
                    try {
                        await reload();
                    } finally {
                        setBusy(false);
                    }
                }}>
                    {ti('common.actions.retry')}
                </Button>
            </section>
        );
    }

    if (!summary) {
        // Plegado y sin leer (o leyendo tras desplegar): solo la línea
        // resumen; la lectura arranca en el primer despliegue.
        return (
            <section aria-label={ti('alerts.backlog.title')} className="mb-3 rounded-lg border border-gray-700/50 bg-surface-2 px-3 sm:mb-4">
              <details open={open} onToggle={onToggle}>
                <summary className="flex min-h-11 cursor-pointer flex-wrap items-center gap-x-2 py-1 text-sm text-gray-200">
                    <span className="font-semibold">{ti('alerts.backlog.title')}</span>
                    <span className="text-gray-400">· {ti('alerts.backlog.summaryHint')}</span>
                </summary>
                {loading ? (
                    <p role="status" aria-busy="true" className="pb-3 text-sm text-gray-400">
                        {ti('common.states.loading')}
                    </p>
                ) : null}
              </details>
            </section>
        );
    }

    const runArchive = async () => {
        setBusy(true);
        try {
            const result = await archiveAlertBacklog(false);
            toast.success(ti(result.archived === 1 ? 'alerts.backlog.archiveDoneOne' : 'alerts.backlog.archiveDone', { count: result.archived }));
            await reload();
            onChanged?.();
        } catch {
            toast.error(ti('alerts.backlog.archiveError'));
        } finally {
            setBusy(false);
        }
    };

    const runPause = async () => {
        setBusy(true);
        try {
            const result = await bulkSnoozeAutomaticRules(30);
            toast.success(ti(result.snoozed === 1 ? 'alerts.backlog.pauseDoneOne' : 'alerts.backlog.pauseDone', { count: result.snoozed }));
            await reload();
            onChanged?.();
        } catch {
            toast.error(ti('alerts.backlog.rulesError'));
        } finally {
            setBusy(false);
        }
    };

    const runResume = async () => {
        setBusy(true);
        try {
            const result = await bulkUnsnoozeAutomaticRules();
            toast.success(ti(result.restored === 1 ? 'alerts.backlog.resumeDoneOne' : 'alerts.backlog.resumeDone', { count: result.restored }));
            await reload();
            onChanged?.();
        } catch {
            toast.error(ti('alerts.backlog.rulesError'));
        } finally {
            setBusy(false);
        }
    };

    // Concordancia por cifra: con 1 salía «1 copias…», «hay 1 hechos» y
    // «Quedan 1 hechos». Cada nota elige su singular/plural (patrón
    // One/Other de #10387) y se comparte entre la rama con conteo de
    // bandeja y la que solo pinta copias/reconocidas.
    const groupedNote = summary.groupedCopies > 0
        ? ti(summary.groupedCopies === 1 ? 'alerts.backlog.groupedOne' : 'alerts.backlog.groupedOther', {
            count: summary.groupedCopies,
        })
        : '';
    const staleNote = summary.staleFacts > 0
        ? ti(summary.staleFacts === 1 ? 'alerts.backlog.staleOne' : 'alerts.backlog.staleOther', {
            count: summary.staleFacts,
        })
        : '';
    const acknowledgedNote = summary.acknowledgedFacts > 0
        ? ti(summary.acknowledgedFacts === 1 ? 'alerts.backlog.acknowledgedOne' : 'alerts.backlog.acknowledgedOther', {
            count: summary.acknowledgedFacts,
        })
        : '';

    // Plegado por defecto: tres párrafos y hasta tres botones empujaban
    // las disparadas fuera de la primera pantalla en móvil. La línea
    // resumen ya NO repite el «N por revisar»: ese titular accionable
    // vive una sola vez en la bandeja, justo debajo; aquí solo se anuncia
    // que el desglose completo (total abierto incluido) y la poda quedan
    // a un toque, sin desaparecer del DOM ni cambiar de sitio al cargar.
    return (
        <section aria-label={ti('alerts.backlog.title')} className="mb-3 rounded-lg border border-gray-700/50 bg-surface-2 px-3 sm:mb-4">
          <details open={open} onToggle={onToggle}>
            <summary className="flex min-h-11 cursor-pointer flex-wrap items-center gap-x-2 py-1 text-sm text-gray-200">
                <span className="font-semibold">{ti('alerts.backlog.title')}</span>
                <span className="text-gray-400">· {ti('alerts.backlog.summaryHint')}</span>
            </summary>
            <div className="pb-3">
            {openCount ? (
            <>
            <p className="text-sm text-gray-200">
                {actionableCount(openCount) > 0
                    ? ti('alerts.backlog.requiresAction', {
                        count: actionableCount(openCount),
                        critical: openCount.critical,
                        high: openCount.high,
                    })
                    : ti('alerts.backlog.noAction')}
                {groupedNote ? ` ${groupedNote}` : ''}
                {staleNote ? ` ${staleNote}` : ''}
                {acknowledgedNote ? ` ${acknowledgedNote}` : ''}
            </p>
            <p className="mt-1 text-sm text-gray-400">
                {ti(openCount.open === 1 ? 'alerts.backlog.severityBreakdownOne' : 'alerts.backlog.severityBreakdownOther', {
                    total: openCount.open,
                    critical: openCount.critical,
                    high: openCount.high,
                    medium: openCount.medium,
                    low: openCount.low,
                    info: openCount.info,
                })}
            </p>
            </>
            ) : summary.groupedCopies > 0 || summary.staleFacts > 0 || summary.acknowledgedFacts > 0 ? (
            <p className="text-sm text-gray-200">
                {[groupedNote, staleNote, acknowledgedNote].filter(Boolean).join(' ')}
            </p>
            ) : null}
            <p className="mt-1 text-sm text-gray-400">
                {summary.rules.unknown > 0
                    ? ti('alerts.backlog.rulesSummaryUnknown', {
                        total: summary.rules.total,
                        mine: summary.rules.mine,
                        automatic: summary.rules.automatic,
                        unknown: summary.rules.unknown,
                    })
                    : ti('alerts.backlog.rulesSummary', {
                        total: summary.rules.total,
                        mine: summary.rules.mine,
                        automatic: summary.rules.automatic,
                    })}
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-2">
                {summary.archiveCandidates > 0 ? (
                    <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => setConfirm('archive')}
                        className="min-h-[44px] px-3 text-sm sm:min-h-11"
                    >
                        {ti('alerts.backlog.archiveButton')}
                    </Button>
                ) : null}
                {summary.rules.automatic > summary.rules.automaticBulkSnoozed ? (
                    <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => setConfirm('pause')}
                        className="min-h-[44px] px-3 text-sm sm:min-h-11"
                    >
                        {ti('alerts.backlog.pauseAutomatic')}
                    </Button>
                ) : null}
                {summary.rules.automaticBulkSnoozed > 0 ? (
                    <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => void runResume()}
                        className="min-h-[44px] px-3 text-sm sm:min-h-11"
                    >
                        {ti('alerts.backlog.resumeAutomatic', { count: summary.rules.automaticBulkSnoozed })}
                    </Button>
                ) : null}
            </div>
            {summary.archiveCandidates > 0 ? (
                <p className="mt-2 text-sm text-gray-400">
                    {ti('alerts.backlog.archiveHint', { days: summary.archiveMinAgeDays })}
                </p>
            ) : null}
            </div>
          </details>
            <ConfirmDialog
                open={confirm === 'archive'}
                onOpenChange={(next) => { if (!next) setConfirm(null); }}
                title={ti('alerts.backlog.archiveConfirmTitle')}
                description={ti(summary.archiveCandidates === 1 ? 'alerts.backlog.archiveConfirmOne' : 'alerts.backlog.archiveConfirm', {
                    count: summary.archiveCandidates,
                    days: summary.archiveMinAgeDays,
                })}
                confirmLabel={ti('alerts.backlog.confirm')}
                cancelLabel={ti('alerts.backlog.cancel')}
                tone="default"
                onConfirm={() => { setConfirm(null); void runArchive(); }}
            />
            <ConfirmDialog
                open={confirm === 'pause'}
                onOpenChange={(next) => { if (!next) setConfirm(null); }}
                title={ti('alerts.backlog.pauseConfirmTitle')}
                description={ti(summary.rules.automatic - summary.rules.automaticBulkSnoozed === 1 ? 'alerts.backlog.pauseConfirmOne' : 'alerts.backlog.pauseConfirm', { count: summary.rules.automatic - summary.rules.automaticBulkSnoozed })}
                confirmLabel={ti('alerts.backlog.confirm')}
                cancelLabel={ti('alerts.backlog.cancel')}
                tone="default"
                onConfirm={() => { setConfirm(null); void runPause(); }}
            />
        </section>
    );
}

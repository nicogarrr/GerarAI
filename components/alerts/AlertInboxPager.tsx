import { ChevronLeft, ChevronRight } from 'lucide-react';

import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import { actionableCount, severitySummary } from '@/lib/alerts/badge';
import { inboxSize, type AlertInboxMeta } from '@/lib/alerts/inbox';

const LABELS = {
    critical: 'alerts.triggered.groupSeverityCritical',
    high: 'alerts.triggered.groupSeverityHigh',
    medium: 'alerts.triggered.groupSeverityMedium',
    low: 'alerts.triggered.groupSeverityLow',
    info: 'alerts.triggered.groupSeverityInfo',
} as const;

const button = 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:bg-surface-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300 disabled:opacity-50 aria-disabled:opacity-50 aria-disabled:hover:bg-transparent aria-pressed:border-teal-400 aria-pressed:bg-teal-950/50 aria-pressed:text-teal-200';

export default function AlertInboxPager({ page, busy, stale, onChange }: {
    page: AlertInboxMeta;
    busy: boolean;
    stale: boolean;
    onChange: (offset: number, priorityOnly: boolean) => void;
}) {
    const t = useT();
    const locale = useLocale();
    const { formatNumber } = useFormat();
    const { offset, limit, priorityOnly, openCount } = page;
    const pending = actionableCount(openCount);
    // Sin cifra en el botón: «Historial completo (4.661)» abrumaba antes
    // de leer nada (auditoría 2026-12-15); el total exacto se ve en el
    // rango de página cuando el usuario entra al historial.
    const history = priorityOnly
        ? t('alerts.triggered.showHistory')
        : t('alerts.triggered.allCount');
    const size = inboxSize(page);
    const end = Math.min(offset + limit, size);
    // Conserva el foco al pedir otra página y al alcanzar un extremo.
    const previousUnavailable = busy || offset === 0;
    const nextUnavailable = busy || end >= size;
    return <>
        {/* Titular accionable primero y UNA sola vez: «68 por revisar
            (Crítica ×a · Alta ×b)». Antes el mismo 68 se repetía en el
            panel de backlog, en el botón de filtro y en un párrafo de
            resumen, y el total abierto (miles) asomaba en cada conteo:
            abrumaba antes de leer la primera alerta. El resto queda
            agrupado tras «Ver historial», donde el rango de página sí
            declara su total porque el usuario lo ha pedido. */}
        {openCount.open > 0 && pending > 0 ? (
            <p className="mt-2 text-base font-semibold tabular-nums text-gray-100" data-testid="triggered-severity-summary">
                {t('alerts.triggered.globalSummary', {
                    pending: formatNumber(pending),
                    // Solo el desglose accionable: contar también media/
                    // baja/info (miles) convertía el resumen en el ruido
                    // que la bandeja ya pliega tras el historial.
                    summary: severitySummary(
                        { ...openCount, medium: 0, low: 0, info: 0 },
                        (level) => t(LABELS[level]), formatNumber),
                })}
            </p>
        ) : pending === 0 && !stale ? (
            <p role="status" className="mt-2 text-base font-semibold text-teal-200">
                {t('alerts.triggered.reviewEmpty')}
            </p>
        ) : null}
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 text-sm tabular-nums">
                <button className={button} type="button" disabled={busy}
                    title={busy ? t('alerts.triggered.busyReason') : undefined}
                    aria-pressed={priorityOnly} onClick={() => !priorityOnly && onChange(0, true)}>
                    {t('alerts.triggered.reviewFilter')}
                </button>
                {/* En prioridad total = hechos abiertos (el historial exacto
                    se calcula al pedirlo): el acceso al historial no puede
                    depender de comparar pending con total, o con 0 abiertas
                    el historial quedaría inalcanzable. */}
                <button className={button} type="button" disabled={busy}
                    title={busy ? t('alerts.triggered.busyReason') : undefined}
                    aria-pressed={!priorityOnly} onClick={() => priorityOnly && onChange(0, false)}>
                    {history}
                </button>
            </div>
            {size > limit ? (
                <nav className="flex flex-wrap items-center gap-2" aria-label={t('alerts.triggered.title')}>
                    <span className="text-sm tabular-nums text-gray-300" aria-live="polite">
                        {t('alerts.triggered.pageRange', {
                            start: formatNumber(offset + 1), end: formatNumber(end), total: formatNumber(size),
                        })}
                    </span>
                    <button className={button} type="button" aria-disabled={previousUnavailable}
                        title={busy ? t('alerts.triggered.busyReason') : offset === 0 ? t('alerts.triggered.firstPage') : undefined}
                        aria-label={t('alerts.triggered.previousPage')}
                        onClick={() => { if (!previousUnavailable) onChange(Math.max(offset - limit, 0), priorityOnly); }}>
                        <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                    </button>
                    <button className={button} type="button" aria-disabled={nextUnavailable}
                        title={busy ? t('alerts.triggered.busyReason') : end >= size ? t('alerts.triggered.lastPage') : undefined}
                        aria-label={t('alerts.triggered.nextPage')} onClick={() => { if (!nextUnavailable) onChange(end, priorityOnly); }}>
                        <ChevronRight className="h-4 w-4" aria-hidden="true" />
                    </button>
                </nav>
            ) : null}
        </div>
        {page.stale && page.asOf ? (
            <p className="mt-2 text-sm tabular-nums text-gray-400" role="status">
                {t('alerts.triggered.asOf', {
                    time: new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
                        hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Madrid',
                    }).format(new Date(page.asOf)),
                })}
            </p>
        ) : null}
    </>;
}

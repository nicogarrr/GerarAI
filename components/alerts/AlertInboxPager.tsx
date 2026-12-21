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

// Hora de la copia fechada; con día y mes si no es de hoy en Madrid:
// «Datos de las 23:41» de ayer se leía como de hoy.
function formatAsOf(asOf: string, locale: string): string {
    const date = new Date(asOf);
    const day = new Intl.DateTimeFormat('en-CA', {
        year: 'numeric', month: '2-digit', day: '2-digit', timeZone: 'Europe/Madrid',
    });
    const sameDay = day.format(date) === day.format(new Date());
    return new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
        ...(sameDay ? {} : { day: 'numeric', month: 'short' }),
        hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Madrid',
    }).format(date);
}

// Edad de la copia fechada («hace 12 minutos»): la hora sola obligaba a
// restar de cabeza para saber si el dato era de hace un minuto o de ayer.
function formatAge(asOf: string, locale: string): string {
    const seconds = Math.max(0, Math.floor((Date.now() - new Date(asOf).getTime()) / 1000));
    const relative = new Intl.RelativeTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', { numeric: 'always' });
    if (seconds < 60) return relative.format(-seconds, 'second');
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return relative.format(-minutes, 'minute');
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return relative.format(-hours, 'hour');
    return relative.format(-Math.floor(hours / 24), 'day');
}

const button = 'inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:bg-surface-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-300 disabled:opacity-50 aria-disabled:opacity-50 aria-disabled:hover:bg-transparent aria-pressed:border-teal-400 aria-pressed:bg-teal-950/50 aria-pressed:text-teal-200';

export default function AlertInboxPager({ page, busy, stale, updating = true, onChange }: {
    page: AlertInboxMeta;
    busy: boolean;
    stale: boolean;
    /** false cuando el sondeo de frescura se agotó: ya no se anuncia
     *  «actualizando…» y se ofrece reintentar la misma página. */
    updating?: boolean;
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
    // Actualizar no bloquea la navegación: la lectura de la bandeja puede
    // tardar decenas de segundos y deshabilitar historial/paginación
    // mientras tanto dejaba la pantalla muerta. Pedir otra vista en
    // vuelo la sustituye (el gestor descarta la respuesta tardía por
    // secuencia); solo los extremos reales impiden paginar. `busy` solo
    // se anuncia (aria-busy), no deshabilita.
    const previousUnavailable = offset === 0;
    const nextUnavailable = end >= size;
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
        ) : pending === 0 && !stale && !page.stale ? (
            <p role="status" className="mt-2 text-base font-semibold text-teal-200">
                {t('alerts.triggered.reviewEmpty')}
            </p>
        ) : null}
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 text-sm tabular-nums">
                <button className={button} type="button" aria-busy={busy}
                    aria-pressed={priorityOnly} onClick={() => !priorityOnly && onChange(0, true)}>
                    {t('alerts.triggered.reviewFilter')}
                </button>
                {/* En prioridad total = hechos abiertos (el historial exacto
                    se calcula al pedirlo): el acceso al historial no puede
                    depender de comparar pending con total, o con 0 abiertas
                    el historial quedaría inalcanzable. */}
                <button className={button} type="button" aria-busy={busy}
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
                    <button className={button} type="button" aria-disabled={previousUnavailable} aria-busy={busy}
                        title={offset === 0 ? t('alerts.triggered.firstPage') : undefined}
                        aria-label={t('alerts.triggered.previousPage')}
                        onClick={() => { if (!previousUnavailable) onChange(Math.max(offset - limit, 0), priorityOnly); }}>
                        <ChevronLeft className="h-4 w-4" aria-hidden="true" />
                    </button>
                    <button className={button} type="button" aria-disabled={nextUnavailable} aria-busy={busy}
                        title={end >= size ? t('alerts.triggered.lastPage') : undefined}
                        aria-label={t('alerts.triggered.nextPage')} onClick={() => { if (!nextUnavailable) onChange(end, priorityOnly); }}>
                        <ChevronRight className="h-4 w-4" aria-hidden="true" />
                    </button>
                </nav>
            ) : null}
        </div>
        {/* Criterio de orden a la vista, una línea: sin él, que una
            alta propia vaya tras una crítica ajena o que las fechas no
            bajen en orden se leía como un orden incoherente. */}
        <p className="mt-2 text-sm text-gray-400">{t('alerts.triggered.orderNote')}</p>
        {page.stale && page.asOf ? (
            <p className="mt-1 flex flex-wrap items-center gap-2 text-sm tabular-nums text-gray-400" role="status">
                {t(updating ? 'alerts.triggered.asOf' : 'alerts.triggered.asOfSettled', { time: formatAsOf(page.asOf, locale), age: formatAge(page.asOf, locale) })}
                {!updating ? (
                    <button className={button} type="button" aria-busy={busy}
                        onClick={() => onChange(offset, priorityOnly)}>
                        {t('common.actions.retry')}
                    </button>
                ) : null}
            </p>
        ) : null}
    </>;
}

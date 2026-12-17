import Link from 'next/link';

import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { getCatalystCalendar, type CatalystCalendar, type CatalystEvent } from '@/lib/actions/catalysts.actions';
import { dedupeSortCatalystEvents } from '@/lib/calendar/catalyst-events';
import { getFormat, getT } from '@/lib/i18n/server';
import type { TranslateFn } from '@/lib/i18n/translate';
import { researchHref } from '@/lib/research/research-href';

const WEEK_DAYS = 7;
const MAX_EVENTS = 6;
const EVENT_TYPES = new Set<CatalystEvent['type']>(['earnings', 'dividend_ex', 'dividend_payment']);
const TYPE_ORDER: Record<CatalystEvent['type'], number> = {
    earnings: 0,
    dividend_ex: 1,
    dividend_payment: 2,
    filing_deadline: 3,
    corporate_action: 4,
};

function todayInMadrid(): string {
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
}

function addDaysIso(iso: string, days: number): string {
    const date = new Date(`${iso}T00:00:00Z`);
    date.setUTCDate(date.getUTCDate() + days);
    return date.toISOString().slice(0, 10);
}

function eventTypeLabel(event: CatalystEvent, t: TranslateFn): string {
    switch (event.type) {
        case 'earnings': return t('discover.week.earnings');
        case 'dividend_ex': return t('discover.week.dividendEx');
        case 'dividend_payment': return t('discover.week.dividendPayment');
        default: return event.type.replaceAll('_', ' ');
    }
}

function originLabel(event: CatalystEvent, t: TranslateFn): string | null {
    if (event.origin === 'cartera') return t('discover.week.originPortfolio');
    if (event.origin === 'watchlist') return t('discover.week.originWatchlist');
    return null;
}

function WeekUnavailable({ t }: { t: TranslateFn }) {
    // El bloque vive en Inicio. Refrescar la ruta conserva ?panel=1 y la
    // posición; llevar a Explorar no volvía a consultar este calendario.
    return (
        <>
            <span>{t('discover.week.unavailable')}</span>{' '}
            <ResearchRetryButton
                className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200 disabled:opacity-60"
                label={t('discover.week.retry')}
            />
        </>
    );
}

/**
 * «Esta semana»: resultados y dividendos de cartera/watchlist desde el
 * calendario de catalizadores existente (misma fuente NASDAQ + historial de
 * dividendos, sin proveedores nuevos). Un fallo del backend solo degrada este
 * bloque.
 */
export default async function DiscoverWeekBlock() {
    const [t, fmt] = await Promise.all([getT(), getFormat()]);
    const today = todayInMadrid();
    const calendar: CatalystCalendar | null = await getCatalystCalendar({
        desde: today, hasta: addDaysIso(today, WEEK_DAYS - 1),
    }).catch(() => null);
    if (!calendar || !Array.isArray(calendar.events)) {
        return (
            <section aria-labelledby="discover-week-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
                <h2 id="discover-week-title" className="text-lg font-semibold tracking-tight text-gray-100">{t('discover.week.title')}</h2>
                <p className="mt-2 text-sm text-gray-500">
                    <WeekUnavailable t={t} />
                </p>
            </section>
        );
    }

    // Las seis plazas y el enlace de «más» cuentan hechos, no copias de
    // una misma cita. Mantener el desempate de Inicio por tipo y ticker.
    const events = dedupeSortCatalystEvents(calendar.events.filter((event) => EVENT_TYPES.has(event.type)))
        .sort((left, right) => left.date.localeCompare(right.date) || TYPE_ORDER[left.type] - TYPE_ORDER[right.type] || left.ticker.localeCompare(right.ticker, 'es'));
    const visible = events.slice(0, MAX_EVENTS);
    const noFollowed = calendar.held_count === 0 && calendar.watchlist_count === 0;
    const partial = calendar.status !== 'ok' || (calendar.stale_days?.length ?? 0) > 0;
    // Qué falta exactamente: los días servidos
    // desde copia guardada, no un «parcial» genérico que no explica nada.
    const staleDays = calendar.stale_days ?? [];

    return (
        <section aria-labelledby="discover-week-title" className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
            <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <div className="min-w-0">
                    <h2 id="discover-week-title" className="text-xl font-semibold tracking-tight text-gray-100">{t('discover.week.title')}</h2>
                    <p className="mt-1 text-sm text-gray-400">{t('discover.week.subtitle')}</p>
                </div>
                <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href="/calendar">
                    {t('discover.week.open')}
                </Link>
            </div>

            {/* El aviso parcial se muestra también con la lista vacía: sin él,
                «Sin resultados ni dividendos» afirmaría que no hay eventos
                cuando en realidad faltan fuentes o días (auditoría 6, hallazgo
                10). Con eventos, el aviso va encima de la lista como antes. */}
            {partial ? (
                <p className="mb-3 text-sm text-warn">
                    {staleDays.length > 0
                        ? t('discover.week.partialStale', { days: staleDays.map((day) => fmt.formatMarketDate(day)).join(', ') })
                        : t('discover.week.partial')}
                </p>
            ) : null}

            {visible.length === 0 ? (
                <p className="text-sm text-gray-500">
                    {calendar.status === 'unavailable' ? (
                        <WeekUnavailable t={t} />
                    ) : partial ? t('discover.week.emptyPartial')
                        : noFollowed ? t('discover.week.emptyNoFollow')
                            : t('discover.week.empty')}
                </p>
            ) : (
                <ul className="divide-y divide-gray-700/40">
                    {visible.map((event) => {
                        const origin = originLabel(event, t);
                        return (
                            <li key={`${event.date}-${event.ticker}-${event.type}-${event.title}`} className="flex items-start justify-between gap-3 py-3.5">
                                <div className="min-w-0">
                                    <p className="text-sm text-gray-400">
                                        {fmt.formatMarketDate(event.date)} · {eventTypeLabel(event, t)}
                                        {origin ? ` · ${origin}` : ''}
                                    </p>
                                    <Link className="relative text-base font-semibold text-teal-300 hover:text-teal-200 before:absolute before:-inset-3.5 before:content-['']" href={researchHref(event.ticker)}>
                                        {event.ticker}
                                    </Link>
                                    <p className="line-clamp-1 text-sm text-gray-400" title={event.title}>{event.title}</p>
                                </div>
                            </li>
                        );
                    })}
                </ul>
            )}

            {events.length > visible.length ? (
                <p className="mt-3 text-sm text-gray-400">
                    <Link className="inline-flex min-h-11 items-center text-teal-300 hover:text-teal-200" href="/calendar">
                        {t('discover.week.more', { count: events.length - visible.length })}
                    </Link>
                </p>
            ) : null}
        </section>
    );
}

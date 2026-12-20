import Link from 'next/link';
import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { Badge } from '@/components/ui/badge';
import BackendOffline from '@/components/system/BackendOffline';
import { DegradedState } from '@/components/ui/degraded-state';
import type { CatalystCalendar, CatalystEvent } from '@/lib/actions/catalysts.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { randomUUID } from 'node:crypto';
import ResearchRateLimited from '@/components/research/ResearchRateLimited';
import { researchRateLimitWaitSeconds } from '@/lib/research/rate-limit';
import { catalystActionTitle, catalystDetailParts } from '@/lib/calendar/catalyst-text';
import { CalendarInfoTip } from '@/components/calendar/CalendarSectionHeading';
import { getT, getFormat } from '@/lib/i18n/server';
import { prepareCatalystCalendarEvents, summarizeCatalystEvents } from '@/lib/calendar/catalyst-events';

// Extraido de app/(root)/calendar/page.tsx (31-oct-2026): Next solo admite
// exports de page en page.tsx y el build de produccion rechazaba
// `export async function CalendarEvents`. La pagina y los tests lo importan
// desde aqui.

function groupByDate(events: readonly CatalystEvent[]): [string, CatalystEvent[]][] {
    const groups = new Map<string, CatalystEvent[]>();
    for (const event of events) {
        const group = groups.get(event.date);
        if (group) group.push(event);
        else groups.set(event.date, [event]);
    }
    return [...groups.entries()];
}


export async function CalendarEvents({ calendarPromise }: { calendarPromise: Promise<CatalystCalendar> }) {
    const ti = await getT();
    const f = await getFormat();
    const TYPE_LABEL: Record<CatalystEvent['type'], string> = {
        earnings: ti('calendar.catalysts.typeEarnings'),
        dividend_ex: ti('calendar.catalysts.typeDividendEx'),
        dividend_payment: ti('calendar.catalysts.typeDividendPayment'),
        filing_deadline: ti('calendar.catalysts.typeFilingDeadline'),
        corporate_action: ti('calendar.catalysts.typeCorporateAction'),
    };
    let calendar: CatalystCalendar;
    try {
        calendar = await calendarPromise;
    } catch (error) {
        // Un 429 del gate de admisión es transitorio: la pantalla completa de
        // error hacía parecer roto el calendario. Se ofrece reintento sin
        // disfrazarlo de backend caído ni de calendario vacío.
        const waitSeconds = researchRateLimitWaitSeconds(error);
        if (waitSeconds !== null) {
            // Misma cuenta atrás que la ficha y las subpáginas del
            // calendario: el texto dice «espera a que termine la cuenta
            // atrás», así que tiene que haber cuenta atrás y el reintento
            // debe esperar a que acabe (antes era un enlace inmediato que
            // volvía a chocar con el 429). Clave fresca: cada 429 del
            // servidor rearma su propio plazo, como en renderWithRateLimit.
            return <ResearchRateLimited key={randomUUID()} waitSeconds={waitSeconds} inline />;
        }
        if (isBackendUnavailableError(error)) {
            return <BackendOffline as="section" headingLevel={2} feature={ti('calendar.catalysts.offlineFeature')} retryHref="/calendar" />;
        }
        // Nunca relanzar: un error inesperado de datos tumbaba la ruta
        // entera (pantalla en blanco al recargar). La cabecera y las
        // pestañas quedan vivas y el fallo se declara con reintento.
        return (
            <DegradedState
                description={ti('ui.system.failedDetail')}
                retryHref="/calendar"
                retryLabel={ti('common.actions.retry')}
                title={ti('ui.rootError.title')}
            />
        );
    }

    // Mismo universo que se pinta: sin duplicados y en orden cronológico
    // (antes, orden de llegada: el día 12 salía antes que el 10).
    const events = await prepareCatalystCalendarEvents(calendarPromise);
    const groups = groupByDate(events);
    const summary = summarizeCatalystEvents(events, calendar.desde);
    const degraded = calendar.status !== 'ok';
    const sources = calendar.incomplete_sources ?? [];
    const affected = [
        sources.includes('earnings') && `${TYPE_LABEL.earnings} (NASDAQ)`,
        sources.includes('dividends') && `${TYPE_LABEL.dividend_ex} (NASDAQ)`,
        sources.includes('filings') && `${TYPE_LABEL.filing_deadline} (SEC)`,
    ].filter(Boolean);

    const notices = [
        degraded
            ? (affected.length > 0
                ? ti('calendar.catalysts.incompleteSources', { sources: affected.join(' · ') })
                : ti(calendar.status === 'unavailable'
                    ? 'calendar.catalysts.degradedUnavailable'
                    : 'calendar.catalysts.degradedPartial'))
            : null,
        calendar.stale_days?.length
            ? ti('calendar.catalysts.staleCopy', {
                days: calendar.stale_days.map((day) => f.formatMarketDate(day, { day: 'numeric', month: 'short' })).join(', '),
            })
            : null,
    ].filter((notice): notice is string => notice !== null);

    // Degradado y sin eventos: antes solo quedaba la viñeta (i) con el
    // aviso dentro y la lista en blanco (parecía rota tras recargar).
    // El vacío degradado se declara en el cuerpo, con reintento, y sin
    // duplicar el aviso en la viñeta.
    // Solo con cobertura ok: un unavailable con conteos a cero (deadline
    // al leer cartera/watchlist) no es «no sigues a nadie», es un hueco
    // degradado con su rango y reintento.
    const noFollow = calendar.status === 'ok' && calendar.held_count === 0 && !calendar.watchlist_count;
    const degradedEmpty = degraded && groups.length === 0 && !noFollow;

    return (
        <>
            {notices.length > 0 && !degradedEmpty ? (
                <div className="flex justify-end">
                    <CalendarInfoTip
                        label={ti('calendar.catalysts.headerTitle')}
                        alert
                        alertLabel={ti('calendar.notices.alertLabel')}
                    >
                        {notices.map((notice) => <p key={notice} role="status">{notice}</p>)}
                    </CalendarInfoTip>
                </div>
            ) : null}

            {groups.length > 0 ? (
                <p className="rounded-lg border border-gray-800 bg-surface-1 px-3 py-2 text-sm text-gray-300" role="status">
                    {ti('calendar.catalysts.summary', {
                        next7: summary.next7,
                        portfolio: summary.fromPortfolio,
                        watchlist: summary.fromWatchlist,
                    })}{' '}
                    {summary.needsReview > 0
                        ? ti(summary.needsReview === 1 ? 'calendar.catalysts.summaryReviewOne' : 'calendar.catalysts.summaryReview', { n: summary.needsReview })
                        : ti('calendar.catalysts.summaryNoAction')}
                    {summary.next ? (
                        <> {ti('calendar.catalysts.summaryNext', {
                            ticker: summary.next.ticker,
                            type: TYPE_LABEL[summary.next.type] ?? summary.next.title,
                            date: f.formatMarketDate(summary.next.date, { day: 'numeric', month: 'short' }),
                        })}</>
                    ) : null}
                </p>
            ) : null}

            {noFollow ? (
                <div className="rounded-lg border border-gray-800 p-4 text-sm text-gray-400">
                    <p>{ti('calendar.catalysts.emptyNoFollow1')}</p>
                    <p className="mt-1">{ti('calendar.catalysts.emptyNoFollow2')}</p>
                    <div className="mt-3 flex flex-wrap gap-2">
                        <Link href="/watchlist?anadir=1" className="inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                            {ti('calendar.catalysts.addWatchlist')}
                        </Link>
                        <Link href="/portfolio?anadir=1" className="inline-flex min-h-11 items-center rounded-lg px-3 font-medium text-gray-300 hover:bg-gray-800 hover:text-gray-100">
                            {ti('calendar.catalysts.addInvestment')}
                        </Link>
                    </div>
                </div>
            ) : groups.length === 0 ? (
                degraded ? (
                    <div role="status" className="rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm text-gray-300">
                        {notices.length > 0
                            ? notices.map((notice) => <p key={notice}>{notice}</p>)
                            : <p>{ti('calendar.catalysts.degradedPartial')}</p>}
                        <Link href="/calendar" className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                            {ti('common.actions.retry')}
                        </Link>
                    </div>
                ) : (
                    <p className="rounded-lg border border-gray-800 p-4 text-sm text-gray-400">
                        {ti('calendar.catalysts.emptyRange', { desde: f.formatMarketDate(calendar.desde), hasta: f.formatMarketDate(calendar.hasta) })}
                    </p>
                )
            ) : (
                <ol className="flex flex-col gap-3">
                    {groups.map(([day, events]) => (
                        <li key={day} className="rounded-lg border border-gray-800 bg-surface-1 p-3">
                            <h2 className="text-sm font-semibold text-gray-200 first-letter:uppercase">
                                {f.formatMarketDate(day, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}
                                <span className="ml-2 font-normal text-gray-500">
                                    {events.length} {events.length === 1 ? ti('calendar.catalysts.countSingular') : ti('calendar.catalysts.countPlural')}
                                </span>
                            </h2>
                            <ul className="mt-2 flex flex-col gap-2">
                                {events.map((event, index) => {
                                    const detail = catalystDetailParts(event, f.locale);
                                    const eventTitle = event.type === 'corporate_action' ? catalystActionTitle(event.title, f.locale) : (TYPE_LABEL[event.type] ?? event.title);
                                    return (
                                    <li
                                        key={`${event.type}-${event.ticker}-${event.date}-${event.title}-${index}`}
                                        className="flex items-start gap-3"
                                    >
                                        <CompanyLogo ticker={event.ticker} name={event.ticker} className="size-9 shrink-0 rounded-lg" />
                                        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                                        <Link
                                            href={`/research/${encodeURIComponent(event.ticker)}`}
                                            className="inline-flex min-h-11 min-w-11 items-center font-mono font-semibold text-teal-300 hover:underline"
                                        >
                                            {event.ticker}
                                        </Link>
                                        <span className="text-gray-100">{eventTitle}</span>
                                        {detail.visible ? <span className="text-gray-400">{detail.visible}</span> : null}
                                        {detail.info ? (
                                            <CalendarInfoTip label={`${event.ticker} · ${eventTitle}`}>
                                                <p>{detail.info}</p>
                                            </CalendarInfoTip>
                                        ) : null}
                                        {degraded && event.type === 'dividend_payment' ? (
                                            <span className="text-gray-400">{ti('calendar.catalysts.importedPayment')}</span>
                                        ) : null}
                                        {event.origin === 'watchlist' ? (
                                            <Badge variant="outline" className="border-gray-700 font-normal text-gray-400">Watchlist</Badge>
                                        ) : null}
                                        </div>
                                    </li>
                                    );
                                })}
                            </ul>
                        </li>
                    ))}
                </ol>
            )}
        </>
    );
}

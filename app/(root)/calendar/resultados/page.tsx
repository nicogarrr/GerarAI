import type { Metadata } from 'next';
import Link from 'next/link';
import { CalendarInfoTip } from '@/components/calendar/CalendarSectionHeading';
import { Suspense } from 'react';
import BackendOffline from '@/components/system/BackendOffline';
import ResearchRateLimited from '@/components/research/ResearchRateLimited';
import { EventMaterialsLine, FollowedEarningsRow, MaterialsLineSkeleton, dayHeading } from '@/components/calendar/FollowedEarningsList';
import { getFollowedEarnings, type FollowedEarningsCalendar } from '@/lib/actions/catalysts.actions';
import { getEarningsMaterials } from '@/lib/actions/earnings-materials.actions';
import { HISTORY_DAYS, type EventMaterials } from '@/lib/earnings-materials';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { researchRateLimitWaitSeconds } from '@/lib/research/rate-limit';
import { getT, getFormat } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('calendar.meta.earningsTitle', 'calendar.meta.earningsDescription');
}

function addDays(iso: string, days: number): string {
    const date = new Date(`${iso}T00:00:00Z`);
    date.setUTCDate(date.getUTCDate() + days);
    return date.toISOString().slice(0, 10);
}

function todayInMadrid(): string {
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
}

export default async function FollowedEarningsPage() {
    const ti = await getT();
    const f = await getFormat();
    const today = todayInMadrid();
    // Material de la SEC de resultados ya publicados: se lanza en paralelo al
    // calendario y nunca rechaza (la acción traga fallos); cada fila la espera
    // dentro de Suspense, así la página sale al instante y un fallo de tercero no la rompe.
    const materialsPromise: Promise<Record<string, EventMaterials>> = getEarningsMaterials();
    let calendar: FollowedEarningsCalendar;
    try {
        calendar = await getFollowedEarnings({ desde: addDays(today, -HISTORY_DAYS), hasta: addDays(today, 60) });
    } catch (error) {
        const waitSeconds = researchRateLimitWaitSeconds(error);
        if (waitSeconds !== null) return <ResearchRateLimited waitSeconds={waitSeconds} />;
        if (isBackendUnavailableError(error)) {
            return <BackendOffline feature={ti('calendar.earnings.offlineFeature')} retryHref="/calendar/resultados" />;
        }
        throw error;
    }
    const upcoming = calendar.days.filter((day) => day.date >= today);
    const recent = calendar.days.filter((day) => day.date < today).reverse();
    const staleDates = calendar.stale_date_in_range ?? [];
    const withoutDate = calendar.without_date_in_range.filter((t) => !staleDates.includes(t));
    const renderDay = (day: FollowedEarningsCalendar['days'][number]) => (
        <section key={day.date} aria-labelledby={`d-${day.date}`}>
            <h2 id={`d-${day.date}`} className="mb-2 text-lg font-semibold text-gray-100 first-letter:uppercase">
                {dayHeading(day.date, today, ti, f)}
            </h2>
            <ul className="divide-y divide-gray-800 overflow-hidden rounded-2xl bg-surface-1">
                {day.events.map((event) => (
                    <FollowedEarningsRow
                        key={`${event.ticker}-${event.date}`}
                        ti={ti}
                        event={event}
                        today={today}
                        materialsSlot={
                            event.date <= today ? (
                                <Suspense fallback={<MaterialsLineSkeleton />}>
                                    <EventMaterialsLine ti={ti} f={f} promise={materialsPromise} eventKey={`${event.ticker}|${event.date}`} />
                                </Suspense>
                            ) : null
                        }
                    />
                ))}
            </ul>
        </section>
    );

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-2xl flex-col gap-6">
            <header>
                <h1 className="flex items-center gap-1 text-2xl font-bold text-gray-100">
                    {ti('calendar.earnings.pageTitle')}
                    <CalendarInfoTip
                        label={ti('calendar.earnings.pageTitle')}
                        alert={calendar.without_date_in_range.length > 0 && calendar.days.length > 0}
                        alertLabel={ti('calendar.notices.alertLabel')}
                    >
                        <p>{ti('calendar.earnings.pageSubtitle')}</p>
                        {calendar.without_date_in_range.length > 0 && calendar.days.length > 0 ? (
                            <>
                                {withoutDate.length > 0 ? <p>{ti('calendar.earnings.withoutDate', { tickers: withoutDate.join(', ') })}</p> : null}
                                {staleDates.length > 0 ? <p>{ti('calendar.earnings.staleDates', { tickers: staleDates.join(', ') })}</p> : null}
                            </>
                        ) : null}
                    </CalendarInfoTip>
                </h1>
            </header>

            {calendar.followed_count === 0 ? (
                <div className="rounded-2xl border border-gray-800 p-4 text-sm text-gray-400">
                    <p>{ti('calendar.earnings.emptyNoFollow')}</p>
                    {/* Siguiente paso, como en el calendario principal: el
                        vacío sin acción dejaba la pantalla muerta. */}
                    <div className="mt-3 flex flex-wrap gap-2">
                        <Link href="/watchlist?anadir=1" className="inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                            {ti('calendar.catalysts.addWatchlist')}
                        </Link>
                        <Link href="/portfolio?anadir=1" className="inline-flex min-h-11 items-center rounded-lg px-3 font-medium text-gray-300 hover:bg-gray-800 hover:text-gray-100">
                            {ti('calendar.catalysts.addInvestment')}
                        </Link>
                    </div>
                </div>
            ) : calendar.days.length === 0 ? (
                <div className="rounded-2xl border border-gray-800 p-4 text-sm text-gray-400" role="status">
                    <p>{ti('calendar.earnings.emptyRange')}</p>
                    {/* Sin días fechados, las seguidas sin fecha o con fecha
                        caducada solo se declaraban en la viñeta (i) cuando
                        había días: en el vacío quedaban ocultas y el
                        «sin fechas» parecía un callejón sin explicación. */}
                    {withoutDate.length > 0 ? <p className="mt-1">{ti('calendar.earnings.withoutDate', { tickers: withoutDate.join(', ') })}</p> : null}
                    {staleDates.length > 0 ? <p className="mt-1">{ti('calendar.earnings.staleDates', { tickers: staleDates.join(', ') })}</p> : null}
                </div>
            ) : (
                <div className="flex flex-col gap-6">
                    {upcoming.map((day) => renderDay(day))}
                    {recent.length > 0 ? (
                        <>
                            <h2 className="mt-2 text-sm font-semibold uppercase tracking-wide text-gray-500">
                                {ti('calendar.earnings.recentTitle', { days: String(HISTORY_DAYS) })}
                            </h2>
                            {recent.map((day) => renderDay(day))}
                        </>
                    ) : null}
                </div>
            )}

        </main>
    );
}

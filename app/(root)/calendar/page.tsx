import { Suspense } from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { CalendarDays } from 'lucide-react';
import { redirect } from 'next/navigation';
import { PageHeader } from '@/components/ui/page-header';
import { Skeleton } from '@/components/ui/skeleton';
import { CalendarEvents } from '@/components/calendar/CalendarEvents';
import { TimedFallback } from '@/components/ui/degraded-state';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { CalendarInfoTip } from '@/components/calendar/CalendarSectionHeading';
import { getCatalystCalendar, type CatalystCalendar } from '@/lib/actions/catalysts.actions';
import { getT, getFormat } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { dedupeSortCatalystEvents } from '@/lib/calendar/catalyst-events';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('calendar.meta.catalystsTitle', 'calendar.meta.catalystsDescription');
}



async function CalendarDescription({ calendarPromise }: { calendarPromise: Promise<CatalystCalendar> }) {
    const calendar = await calendarPromise.catch(() => null);
    if (!calendar) return null;
    const ti = await getT();
    const f = await getFormat();
    const desde = f.formatMarketDate(calendar.desde);
    const hasta = f.formatMarketDate(calendar.hasta);
    return (
        <>
            {ti('calendar.catalysts.headerRange', { desde, hasta })}
            <CalendarInfoTip label={ti('calendar.catalysts.headerTitle')}>
                <p>{ti('calendar.catalysts.headerDescription', { desde, hasta })}</p>
            </CalendarInfoTip>
        </>
    );
}

async function CalendarCount({ calendarPromise }: { calendarPromise: Promise<CatalystCalendar> }) {
    const calendar = await calendarPromise.catch(() => null);
    // Sin cobertura suficiente, una lista vacía no confirma «0 eventos».
    if (!calendar || (calendar.status !== 'ok' && calendar.count === 0)) return null;
    const ti = await getT();
    const f = await getFormat();
    // Cuenta lo que la lista enseña (sin duplicados). Si el backend
    // anuncia más de los que sirve, se dice «N de M» en vez de anunciar
    // un total que no aparece en pantalla.
    const shown = dedupeSortCatalystEvents(Array.isArray(calendar.events) ? calendar.events : []).length;
    const label = calendar.count > shown
        ? ti('calendar.catalysts.countOf', {
            shown: f.formatNumber(shown, { maximumFractionDigits: 0 }),
            total: f.formatNumber(calendar.count, { maximumFractionDigits: 0 }),
        })
        : `${f.formatNumber(shown, { maximumFractionDigits: 0 })} ${shown === 1 ? ti('calendar.catalysts.countSingular') : ti('calendar.catalysts.countPlural')}`;
    return (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-gray-800 bg-surface-1 px-3 py-2 text-sm text-gray-300">
            <CalendarDays aria-hidden="true" className="h-4 w-4 text-teal-300" />
            {/* Alcance junto al conteo: «1 evento» en 30 días parecía un
                calendario roto; es 1 evento de N empresas seguidas. */}
            {label}
            {(calendar.held_count ?? 0) + (calendar.watchlist_count ?? 0) > 0 ? (
                <span className="text-gray-500">
                    {ti('calendar.catalysts.countScope', {
                        held: f.formatNumber(calendar.held_count ?? 0, { maximumFractionDigits: 0 }),
                        watchlist: f.formatNumber(calendar.watchlist_count ?? 0, { maximumFractionDigits: 0 }),
                    })}
                </span>
            ) : null}
        </div>
    );
}

function CalendarListSkeleton() {
    return (
        <ol aria-hidden="true" className="flex flex-col gap-4">
            {[0, 1, 2].map((i) => (
                <li className="rounded-lg border border-gray-800 bg-surface-1 p-4" key={i}>
                    <Skeleton className="h-4 w-40" />
                    <Skeleton className="mt-3 h-10 w-full" />
                    <Skeleton className="mt-2 h-10 w-full" />
                </li>
            ))}
        </ol>
    );
}

export default async function CalendarPage({
    searchParams,
}: {
    searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
    const ti = await getT();
    const params = await searchParams;
    if (params.view === 'alertas') {
        // Los enlaces antiguos conservan sus filtros y parámetros repetidos.
        const target = new URLSearchParams();
        for (const [key, value] of Object.entries(params)) {
            if (key === 'view' || value === undefined) continue;
            for (const item of Array.isArray(value) ? value : [value]) target.append(key, item);
        }
        redirect(`/alerts${target.size ? `?${target.toString()}` : ''}`);
    }

    const tabs = (
        <nav aria-label={ti('calendar.catalysts.navAria')} className="flex gap-2 text-sm">
            <Link href="/calendar" aria-current="page" className="inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300">
                {ti('calendar.catalysts.tabCalendar')}
            </Link>
            <Link href="/alerts" className="inline-flex min-h-11 items-center rounded-lg px-3 font-medium text-gray-400 hover:bg-gray-800 hover:text-gray-100">
                {ti('calendar.catalysts.tabAlerts')}
            </Link>
        </nav>
    );


    // Una sola petición al backend, compartida por cabecera y lista: la
    // promesa se crea sin await y cada sección la resuelve dentro de su
    // <Suspense> (antes toda la página esperaba al calendario: LCP 6,6 s
    // medido en prod a 390px, 31-oct-2026).
    const calendarPromise = getCatalystCalendar();

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-4xl flex-col gap-4">
            <PageHeader
                kicker={ti('calendar.catalysts.kicker')}
                title={ti('calendar.catalysts.headerTitle')}
                // Inline como dividendos/IPOs: el rango es alcance vivo y la
                // descripción larga ya va tras la viñeta (i) interior. Con el
                // modo por defecto («info») este <Suspense> quedaba dentro del
                // popover cerrado de InfoTip (no montado en el DOM) y al
                // resolver el streaming la página quedaba en blanco tras
                // cargar/recargar (auditoría 6041149c: 2,5, fallo total).
                descriptionMode="inline"
                description={(
                    // El skeleton es un <span> de frase: un <div> dentro del
                    // <p> de PageHeader rompía la hidratación (React #418).
                    <Suspense fallback={<span className="block h-4 w-72 max-w-full animate-pulse rounded-md bg-muted" />}>
                        <CalendarDescription calendarPromise={calendarPromise} />
                    </Suspense>
                )}
                actions={(
                    <Suspense fallback={<Skeleton className="h-9 w-28 rounded-lg" />}>
                        <CalendarCount calendarPromise={calendarPromise} />
                    </Suspense>
                )}
            >
                {tabs}
            </PageHeader>

            {/* Con plazo: el esqueleto de catalizadores aguantaba 5-20 s sin
                decir nada; pasado el plazo se declara y se ofrece reintento
                en vez de seguir fingiendo carga. */}
            <Suspense fallback={(
                <TimedFallback
                    description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
                    retryLabel={ti('common.actions.retry')}
                    skeleton={<CalendarListSkeleton />}
                    title={ti('ui.system.timedOutTitle')}
                />
            )}>
                <CalendarEvents calendarPromise={calendarPromise} />
            </Suspense>
        </main>
    );
}

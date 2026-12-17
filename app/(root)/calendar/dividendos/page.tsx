import type { Metadata } from 'next';
import Link from 'next/link';
import { CalendarDays } from 'lucide-react';

import BackendOffline from '@/components/system/BackendOffline';
import ResearchRateLimited from '@/components/research/ResearchRateLimited';
import { DividendCalendarEvents } from '@/components/calendar/DividendCalendarEvents';
import { Button } from '@/components/ui/button';
import { PageHeader } from '@/components/ui/page-header';
import { CalendarInfoTip } from '@/components/calendar/CalendarSectionHeading';
import { getDividendCalendar, type DividendCalendar } from '@/lib/actions/catalysts.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { researchRateLimitWaitSeconds } from '@/lib/research/rate-limit';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
const MAX_RANGE_DAYS = 31;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('calendar.meta.dividendsTitle', 'calendar.meta.dividendsDescription');
}

function validDay(value: string | undefined): string | null {
  if (!value || !ISO_DAY.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value ? null : value;
}

function rangeInDays(desde: string, hasta: string): number {
  return Math.round((Date.parse(`${hasta}T00:00:00Z`) - Date.parse(`${desde}T00:00:00Z`)) / 86_400_000);
}

/** Un rango solo se usa si ambos extremos son fechas reales y caben en NASDAQ. */
function requestedRange(params: Record<string, string | string[] | undefined>): { desde?: string; hasta?: string; invalid: boolean } {
  if (params.desde === undefined && params.hasta === undefined) return { invalid: false };
  if (typeof params.desde !== 'string' || typeof params.hasta !== 'string') return { invalid: true };
  const desde = validDay(params.desde);
  const hasta = validDay(params.hasta);
  if (!desde || !hasta || desde > hasta || rangeInDays(desde, hasta) + 1 > MAX_RANGE_DAYS) {
    return { invalid: true };
  }
  return { desde, hasta, invalid: false };
}

export default async function DividendCalendarPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const ti = await getT();
  const f = await getFormat();
  const range = requestedRange(await searchParams);
  let calendar: DividendCalendar;
  try {
    calendar = await getDividendCalendar({ desde: range.desde, hasta: range.hasta });
  } catch (error) {
    const waitSeconds = researchRateLimitWaitSeconds(error);
    if (waitSeconds !== null) return <ResearchRateLimited waitSeconds={waitSeconds} />;
    if (isBackendUnavailableError(error)) {
      const retryHref = range.desde && range.hasta
        ? `/calendar/dividendos?${new URLSearchParams({ desde: range.desde, hasta: range.hasta })}`
        : '/calendar/dividendos';
      return <BackendOffline feature={ti('calendar.dividends.offlineFeature')} retryHref={retryHref} />;
    }
    throw error;
  }

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-4xl flex-col gap-4">
      <PageHeader
        kicker={ti('calendar.dividends.kicker')}
        title={ti('calendar.dividends.headerTitle')}
        descriptionMode="inline"
        description={(
          <>
            {ti('calendar.dividends.headerRange', {
              desde: f.formatMarketDate(calendar.desde),
              hasta: f.formatMarketDate(calendar.hasta),
            })}
            <CalendarInfoTip label={ti('calendar.dividends.headerTitle')}>
              <p>{ti('calendar.dividends.headerDescription', {
                desde: f.formatMarketDate(calendar.desde),
                hasta: f.formatMarketDate(calendar.hasta),
              })}</p>
              <p>{ti('calendar.dividends.scopeNote')}</p>
              <p>{ti('calendar.dividends.footnote')}</p>
              <p>{ti('calendar.dividends.source')} · {ti('calendar.dividends.amountMissing')}</p>
            </CalendarInfoTip>
          </>
        )}
        // Degradado y vacío: «0 dividendos» afirmaría un hecho que la
        // fuente no confirma (paridad con catalizadores e IPOs, que ya
        // ocultan el contador en ese estado); el cuerpo declara el vacío.
        actions={calendar.status !== 'ok' && calendar.count === 0 ? undefined : (
          <div className="flex items-center gap-2 rounded-lg border border-gray-800 bg-surface-1 px-3 py-2 text-sm text-gray-300">
            <CalendarDays aria-hidden="true" className="h-4 w-4 text-teal-300" />
            {f.formatNumber(calendar.count, { maximumFractionDigits: 0 })}{' '}
            {calendar.count === 1 ? ti('calendar.dividends.countSingular') : ti('calendar.dividends.countPlural')}
          </div>
        )}
      />

      {range.invalid ? (
        <p role="status" className="rounded-lg border border-gray-700/50 bg-gray-800/20 p-3 text-sm text-gray-300">
          {ti('calendar.dividends.invalidRange')}
        </p>
      ) : null}

      <form aria-label={ti('calendar.dividends.filterFormAria')} action="/calendar/dividendos" className="flex flex-wrap items-end gap-3 rounded-lg border border-gray-800 bg-surface-1 p-4" method="get">
        <div className="flex flex-col gap-1">
          <label className="text-xs font-semibold uppercase tracking-wide text-gray-500" htmlFor="dividends-desde">
            {ti('calendar.dividends.rangeFrom')}
          </label>
          <input
            className="min-h-11 rounded-lg border border-gray-700 bg-black/20 px-3 text-base text-gray-100 sm:text-sm"
            defaultValue={calendar.desde}
            id="dividends-desde"
            name="desde"
            type="date"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-semibold uppercase tracking-wide text-gray-500" htmlFor="dividends-hasta">
            {ti('calendar.dividends.rangeTo')}
          </label>
          <input
            className="min-h-11 rounded-lg border border-gray-700 bg-black/20 px-3 text-base text-gray-100 sm:text-sm"
            defaultValue={calendar.hasta}
            id="dividends-hasta"
            name="hasta"
            type="date"
          />
        </div>
        <Button type="submit" variant="outline">{ti('calendar.dividends.rangeApply')}</Button>
      </form>

      <div className="flex flex-wrap gap-3 text-sm">
        <Link className="inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20" href="/calendar/suscripcion">
          {ti('calendar.dividends.subscribe')}
        </Link>
        <Link className="inline-flex min-h-11 items-center rounded-lg px-3 font-medium text-gray-300 hover:bg-gray-800 hover:text-gray-100" href="/calendar">
          {ti('calendar.dividends.portfolioLink')}
        </Link>
      </div>

      <DividendCalendarEvents calendar={calendar} />

    </main>
  );
}

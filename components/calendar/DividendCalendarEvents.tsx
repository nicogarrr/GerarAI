import Link from 'next/link';

import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { Badge } from '@/components/ui/badge';
import type { DividendCalendar, DividendCalendarEvent } from '@/lib/actions/catalysts.actions';
import { getFormat, getT } from '@/lib/i18n/server';

function groupByDate(events: DividendCalendarEvent[]): [string, DividendCalendarEvent[]][] {
  const groups = new Map<string, DividendCalendarEvent[]>();
  for (const event of events) {
    groups.set(event.date, [...(groups.get(event.date) ?? []), event]);
  }
  return [...groups.entries()];
}

/**
 * Lista del calendario de dividendos de NASDAQ, agrupada por fecha ex.
 * Solo pinta lo que devuelve la fuente: importe ausente = "no publicado",
 * nunca 0. El alcance es todo el mercado US (ver nota de la pagina).
 */
export async function DividendCalendarEvents({ calendar }: { calendar: DividendCalendar }) {
  const ti = await getT();
  const f = await getFormat();
  const groups = groupByDate(calendar.events);
  const degraded = calendar.status !== 'ok';

  return (
    <>
      {degraded ? (
        <p role="status" className="rounded-lg border border-amber-900/50 bg-amber-950/20 p-3 text-sm text-amber-200">
          {calendar.status === 'unavailable'
            ? ti('calendar.dividends.degradedUnavailable')
            : ti('calendar.dividends.degradedPartial')}
        </p>
      ) : null}

      {calendar.stale_days?.length ? (
        <p role="status" className="rounded-lg border border-amber-900/50 bg-amber-950/20 p-3 text-sm text-amber-200">
          {ti('calendar.dividends.staleCopy', {
            days: calendar.stale_days.map((day) => f.formatMarketDate(day, { day: 'numeric', month: 'short' })).join(', '),
          })}
        </p>
      ) : null}

      {groups.length === 0 ? (
        degraded ? null : <p className="rounded-lg border border-gray-800 p-4 text-sm text-gray-400">{ti('calendar.dividends.emptyRange')}</p>
      ) : (
        <ol className="flex flex-col gap-4">
          {groups.map(([day, events]) => (
            <li className="rounded-lg border border-gray-800 bg-surface-1 p-4" key={day}>
              <h2 className="text-sm font-semibold text-gray-200 first-letter:uppercase">
                {f.formatMarketDate(day, { weekday: 'long', day: 'numeric', month: 'long' })}
              </h2>
              <ul className="mt-3 flex flex-col gap-3">
                {events.map((event, index) => (
                  <li className="flex items-start gap-3" key={`${event.symbol}-${event.date}-${event.amount ?? 'nd'}-${index}`}>
                    <CompanyLogo className="size-10 shrink-0 rounded-lg" name={event.company ?? event.symbol} ticker={event.symbol} />
                    <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                      <Link
                        className="inline-flex min-h-11 items-center -mx-1.5 px-1.5 font-mono font-semibold text-teal-300 hover:text-teal-200 sm:min-h-0"
                        href={`/research/${encodeURIComponent(event.symbol)}`}
                      >
                        {event.symbol}
                      </Link>
                      <span className="text-gray-100">{event.company ?? ti('calendar.dividends.companyMissing')}</span>
                      <span className="text-gray-400">
                        {event.amount != null
                          ? ti('calendar.dividends.amountPerShare', {
                              amount: f.formatNumber(event.amount, { minimumFractionDigits: 2, maximumFractionDigits: 4 }),
                            })
                          : ti('calendar.dividends.amountMissing')}
                      </span>
                      {event.payment_date ? (
                        <span className="text-gray-500">
                          {ti('calendar.dividends.paymentDate', { date: f.formatMarketDate(event.payment_date) })}
                        </span>
                      ) : null}
                      <Badge variant="outline" className="border-gray-700 font-normal text-gray-400">
                        {ti('calendar.dividends.source')}
                      </Badge>
                    </div>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

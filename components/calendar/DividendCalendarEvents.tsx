import Link from 'next/link';

import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import type { DividendCalendar, DividendCalendarEvent } from '@/lib/actions/catalysts.actions';
import { getFormat, getT } from '@/lib/i18n/server';
import { CalendarInfoTip } from '@/components/calendar/CalendarSectionHeading';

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

  const notices = [
    degraded
      ? ti(calendar.status === 'unavailable'
          ? 'calendar.dividends.degradedUnavailable'
          : 'calendar.dividends.degradedPartial')
      : null,
    calendar.stale_days?.length
      ? ti('calendar.dividends.staleCopy', {
          days: calendar.stale_days.map((day) => f.formatMarketDate(day, { day: 'numeric', month: 'short' })).join(', '),
        })
      : null,
  ].filter((notice): notice is string => notice !== null);

  // Degradado y sin eventos: antes el cuerpo quedaba en blanco y el aviso
  // solo vivía dentro de la viñeta (i) (misma causa raíz que el Calendario
  // en blanco de la auditoría 6041149c, ya corregida en CalendarEvents).
  // El vacío degradado se declara en el cuerpo, con reintento que conserva
  // el rango pedido, y sin duplicar el aviso en la viñeta.
  const degradedEmpty = degraded && groups.length === 0;
  const retryHref = `/calendar/dividendos?desde=${encodeURIComponent(calendar.desde)}&hasta=${encodeURIComponent(calendar.hasta)}`;

  return (
    <>
      {notices.length > 0 && !degradedEmpty ? (
        <div className="flex justify-end">
          <CalendarInfoTip label={ti('calendar.dividends.headerTitle')} alert alertLabel={ti('calendar.notices.alertLabel')}>
            {notices.map((notice) => <p key={notice} role="status">{notice}</p>)}
          </CalendarInfoTip>
        </div>
      ) : null}

      {groups.length === 0 ? (
        degraded ? (
          <div role="status" className="rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm text-gray-300">
            {notices.length > 0
              ? notices.map((notice) => <p key={notice}>{notice}</p>)
              : <p>{ti('calendar.dividends.degradedPartial')}</p>}
            {/* Una navegación Next a la misma URL puede ser un no-op. */}
            <a href={retryHref} className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
              {ti('common.actions.retry')}
            </a>
          </div>
        ) : <p className="rounded-lg border border-gray-800 p-4 text-sm text-gray-400">{ti('calendar.dividends.emptyRange')}</p>
      ) : (
        <ol className="flex flex-col gap-3">
          {groups.map(([day, events]) => (
            <li className="rounded-lg border border-gray-800 bg-surface-1 p-3" key={day}>
              <h2 className="text-sm font-semibold text-gray-200 first-letter:uppercase">
                {f.formatMarketDate(day, { weekday: 'long', day: 'numeric', month: 'long' })}
              </h2>
              <ul className="mt-2 flex flex-col gap-2">
                {events.map((event, index) => (
                  <li className="flex items-start gap-3" key={`${event.symbol}-${event.date}-${event.amount ?? 'nd'}-${index}`}>
                    <CompanyLogo className="size-9 shrink-0 rounded-lg" name={event.company ?? event.symbol} ticker={event.symbol} />
                    <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                      <Link
                        className="inline-flex min-h-11 items-center -mx-1.5 px-1.5 font-mono font-semibold text-teal-300 hover:text-teal-200 sm:min-h-0"
                        href={`/research/${encodeURIComponent(event.symbol)}`}
                      >
                        {event.symbol}
                      </Link>
                      <span className="text-gray-100">{event.company ?? ti('calendar.dividends.companyMissing')}</span>
                      {event.amount != null ? (
                        <span className="text-gray-400">
                          {ti('calendar.dividends.amountPerShare', {
                            amount: f.formatNumber(event.amount, { minimumFractionDigits: 2, maximumFractionDigits: 4 }),
                          })}
                        </span>
                      ) : null}
                      {event.payment_date ? (
                        <span className="text-gray-500">
                          {ti('calendar.dividends.paymentDate', { date: f.formatMarketDate(event.payment_date) })}
                        </span>
                      ) : null}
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

import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatGeneratedDate } from '@/lib/format';
import { formatResearchMetric } from '@/lib/research/metric-value';
import { factSourceUrl } from '@/components/research/FactSource';
import {
  formatPct,
  nonRecurringDirectionKey,
  nonRecurringMetricKey,
  type NonRecurringResponse,
} from '@/lib/research/non-recurring';

/**
 * Partidas no recurrentes (GET /api/companies/{ticker}/non-recurring).
 * Lo que el emisor etiqueta en su 10-K: importe con su % sobre el beneficio
 * neto, direccion (cargo / plusvalia / minusvalia) y enlace al documento
 * fuente. Sin partidas etiquetadas se declara el vacio con la nota de
 * cobertura del backend; nunca se infiere ninguna partida.
 */
export function NonRecurringPanel({ data, locale = DEFAULT_LOCALE }: { data: NonRecurringResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!data || data.items.length === 0) {
    return (
      <div>
        <p className="text-sm text-gray-400">{t('research.nonRecurring.noData')}</p>
        {data?.coverage_note ? <p className="mt-3 text-xs leading-5 text-gray-400">{data.coverage_note}</p> : null}
      </div>
    );
  }
  return (
    <div>
      <ul className="space-y-3">
        {data.items.map((item) => {
          const href = factSourceUrl(item.source_url);
          return (
            <li key={`${item.date}-${item.metric}`} className="rounded-lg border border-gray-800 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="min-w-0 break-words text-sm font-medium text-gray-200">{t(nonRecurringMetricKey(item.metric))}</span>
                <span className="shrink-0 rounded-full bg-surface-2 px-2 py-0.5 text-xs text-gray-400">
                  {t(nonRecurringDirectionKey(item.direction))}
                </span>
              </div>
              <div className="mt-2 text-sm tabular-nums text-gray-300">
                {formatResearchMetric(item.amount, item.unit, locale)}
                {item.pct_of_net_income !== null ? (
                  <span className="text-gray-400"> · {t('research.nonRecurring.pctOfNet', { pct: formatPct(item.pct_of_net_income, locale) })}</span>
                ) : null}
              </div>
              <div className="mt-1 text-xs text-gray-400 [overflow-wrap:anywhere]">
                {formatGeneratedDate(item.date, undefined, locale)}
                {href?.startsWith('https://') ? (
                  <>
                    {' · '}
                    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200">
                      {item.source?.trim() || t('research.facts.sourceTitle')}
                    </a>
                  </>
                ) : item.source?.trim() ? (
                  <span>{` · ${item.source.trim()}`}</span>
                ) : null}
                {item.reported_on ? <span>{` · ${formatGeneratedDate(item.reported_on, undefined, locale)}`}</span> : null}
              </div>
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-xs leading-5 text-gray-400">{data.coverage_note}</p>
    </div>
  );
}

import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatGeneratedDate } from '@/lib/format';
import { factSourceUrl } from '@/components/research/FactSource';
import {
  MARGIN_KEYS,
  MARGIN_NUMERATOR,
  formatPct,
  marginLabelKey,
  type MarginTrendResponse,
} from '@/lib/research/margin-trend';

/**
 * Evolucion de margenes anuales (GET /api/companies/{ticker}/margin-trend).
 * Por cierre: bruto, operativo y neto con su cambio en puntos frente al
 * ejercicio anterior consecutivo y el enlace al documento fuente del
 * numerador. Sin margen no se pinta cero: se declara N/D con el motivo.
 */
export function MarginTrendPanel({ data, locale = DEFAULT_LOCALE }: { data: MarginTrendResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!data || data.series.length === 0) {
    return (
      <div>
        <p className="text-sm text-gray-400">{t('research.marginTrend.noData')}</p>
        {data?.note ? <p className="mt-3 text-xs leading-5 text-gray-400">{data.note}</p> : null}
      </div>
    );
  }
  return (
    <div>
      <div className="overflow-x-auto" role="region" aria-label={t('research.marginTrend.title')} tabIndex={0}>
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead>
            <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
              <th className="py-2 pr-4" scope="col">{t('research.marginTrend.close')}</th>
              {MARGIN_KEYS.map((key) => (
                <th className="whitespace-nowrap px-3 py-2 text-right" key={key} scope="col">{t(marginLabelKey(key))}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.series.map((close) => (
              <tr className="border-b border-gray-900" key={close.date}>
                <th className="py-2 pr-4 text-left font-normal text-gray-200" scope="row">
                  {formatGeneratedDate(close.date, undefined, locale)}
                  <span className="block text-xs text-gray-500">
                    {close.prior_date
                      ? t('research.marginTrend.priorClose', { date: formatGeneratedDate(close.prior_date, undefined, locale) ?? '' })
                      : t('research.marginTrend.noPrior')}
                  </span>
                </th>
                {MARGIN_KEYS.map((key) => {
                  const point = close.margins[key];
                  const evidence = point.evidence?.[MARGIN_NUMERATOR[key]] ?? null;
                  const href = factSourceUrl(evidence?.source_url ?? null);
                  return (
                    <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300" key={key}>
                      {formatPct(point.pct, locale)}
                      <span className="block text-xs text-gray-500">
                        {point.change_pp !== null
                          ? `${t('research.marginTrend.change')}: ${formatPct(point.change_pp, locale)}`
                          : t('research.marginTrend.noPrior')}
                      </span>
                      {href?.startsWith('https://') ? (
                        <a href={href} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex min-h-11 items-center text-xs text-teal-300 underline underline-offset-2 hover:text-teal-200">
                          {evidence?.source?.trim() || t('research.facts.sourceTitle')}
                        </a>
                      ) : null}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {data.note ? <p className="mt-3 text-xs leading-5 text-gray-400">{data.note}</p> : null}
    </div>
  );
}

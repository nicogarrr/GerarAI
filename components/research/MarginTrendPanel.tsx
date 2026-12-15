import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatNumber, formatUserDate, naFor } from '@/lib/format';
import { factSourceUrl } from '@/components/research/FactSource';
import {
  MARGIN_KEYS,
  MARGIN_NUMERATOR,
  formatPct,
  marginLabelKey,
  type MarginTrendResponse,
} from '@/lib/research/margin-trend';
import { assessMarginRisk, coherenceText } from '@/lib/research/model-coherence';

function formatChange(points: number | null, locale: Locale): string {
  if (!Number.isFinite(points)) return naFor(locale);
  const value = formatNumber(points, {
    minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero',
  }, undefined, locale);
  return `${value} pp`;
}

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
        <p className="mt-3 text-xs leading-5 text-gray-400">{t('research.marginTrend.note')}</p>
      </div>
    );
  }
  const risk = assessMarginRisk(data);
  const ct = coherenceText(locale);
  const riskLabel = risk.level === 'low' ? ct.riskLow
    : risk.level === 'medium' ? ct.riskMedium
    : risk.level === 'high' ? ct.riskHigh : ct.riskUnknown;
  const pp = (value: number | null) => value === null ? null : formatChange(value, locale);
  const gapText = ct.gap(pp(risk.grossToNetPp), pp(risk.operatingToNetPp));
  return (
    <div className="min-w-0">
      <p className="mb-3 min-w-0 text-sm leading-6 text-gray-200 [overflow-wrap:anywhere]" data-testid="margin-risk">
        <span className="font-medium">{ct.marginRisk}: {riskLabel}</span>
        <span className="text-gray-400">{' · '}{risk.reasons.map((r) => ct.riskReasons[r]).join(' · ')}</span>
        {gapText ? <span className="block text-gray-400">{gapText}</span> : null}
      </p>
      {/* Una sola tabla. Por debajo de 42 rem de panel, apilar por cierre;
          con texto ampliado, pasar primero la etiqueta y luego la fuente
          a su propia línea para que nunca se aplaste el nombre del margen. */}
      <div className="@container min-w-0 overflow-x-hidden" role="region" aria-label={t('research.marginTrend.title')} tabIndex={0}>
        <table className="block w-full text-left text-sm @2xl:table">
          <thead className="@max-2xl:sr-only">
            <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-400">
              <th className="py-2 pr-4" scope="col">{t('research.marginTrend.close')}</th>
              {MARGIN_KEYS.map((key) => (
                <th className="px-3 py-2 text-right" key={key} scope="col">{t(marginLabelKey(key))}</th>
              ))}
            </tr>
          </thead>
          <tbody className="block @2xl:table-row-group">
            {data.series.map((close) => {
              const date = formatUserDate(close.date, undefined, undefined, locale);
              return (
                <tr className="block border-b border-gray-800 py-2 last:border-b-0 @2xl:table-row" key={close.date}>
                  <th className="flex flex-wrap items-baseline justify-between gap-x-2 py-2 text-left font-semibold text-gray-100 @2xl:table-cell @2xl:pr-4" scope="row">
                    {date}
                    <span className="block text-xs font-normal text-gray-400">
                      {close.prior_date
                        ? t('research.marginTrend.priorClose', { date: formatUserDate(close.prior_date, undefined, undefined, locale) })
                        : t('research.marginTrend.noPrior')}
                    </span>
                  </th>
                  {MARGIN_KEYS.map((key) => {
                    const point = close.margins[key];
                    const evidence = point.evidence?.[MARGIN_NUMERATOR[key]] ?? null;
                    const href = factSourceUrl(evidence?.source_url ?? null);
                    const source = evidence?.source?.trim() || t('research.facts.sourceTitle');
                    const label = t(marginLabelKey(key));
                    return (
                      <td
                        key={key}
                        className="block min-h-11 items-center gap-x-2 tabular-nums text-gray-100 [overflow-wrap:anywhere] @max-[13rem]:py-1 @[8rem]:grid @[8rem]:grid-cols-[minmax(0,1fr)_2.75rem] @[13rem]:grid-cols-[minmax(0,1fr)_auto_2.75rem] @[13rem]:text-right @2xl:table-cell @2xl:px-3 @2xl:py-2"
                      >
                        <span aria-hidden="true" className="block text-left text-gray-300 @max-[13rem]:col-span-full @2xl:hidden">{label}</span>
                        <span className="block">
                          {formatPct(point.pct, locale)}
                          {close.prior_date && Number.isFinite(point.pct) && Number.isFinite(point.change_pp) ? (
                            <span className="block text-xs text-gray-400">
                              <span className="@max-2xl:sr-only">{t('research.marginTrend.change')}: </span>
                              <span aria-hidden="true" className="@2xl:hidden">Δ </span>
                              {formatChange(point.change_pp, locale)}
                            </span>
                          ) : null}
                        </span>
                        {href?.startsWith('https://') ? (
                          <a
                            href={href}
                            target="_blank"
                            rel="noopener noreferrer"
                            aria-label={`${source}, ${label}, ${date}`}
                            className="inline-flex min-h-11 min-w-11 items-center justify-center text-xs text-teal-300 underline underline-offset-2 hover:text-teal-200 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-teal-300"
                          >
                            {source}
                          </a>
                        ) : null}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs leading-5 text-gray-400">{t('research.marginTrend.note')}</p>
    </div>
  );
}

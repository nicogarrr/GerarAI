import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatResearchMetric } from '@/lib/research/metric-value';
import { formatPlain, type ValuationHistoryResponse } from '@/lib/research/valuation-history';

/**
 * Historial de valoracion (GET /api/valuation/{ticker}/history).
 * Multiplos anuales point-in-time (PER, EV/FCF, EV/Ventas) con su mediana
 * historica y la cobertura por metrica. Un ano sin precio o sin fundamental
 * es N/D; las definiciones se pintan desde i18n (research.valuationHistory
 * .definition*): el backend las devuelve solo en inglés
 * (historical_valuation_service.definitions) y en la UI española salían
 * tal cual («Price / EPS (EPS of the listed class…»).
 */
export function ValuationHistoryPanel({ data, locale = DEFAULT_LOCALE }: { data: ValuationHistoryResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!data || data.series.length === 0) {
    return <p className="text-sm text-gray-400">{t('research.valuationHistory.noData')}</p>;
  }
  const currency = data.currency;
  return (
    <div>
      <div className="scroll-affordance-x overflow-x-auto" role="region" aria-label={t('research.valuationHistory.title')} tabIndex={0}>
        <table className="w-full min-w-[1080px] text-left text-sm">
          <thead>
            <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
              <th className="sticky left-0 bg-gray-900 py-2 pr-4" scope="col">{t('research.valuationHistory.year')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.price')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.eps')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.fcfPerShare')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.pe')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.evEbitda')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.pFcf')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.pRevenue')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.pBook')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.evFcf')}</th>
              <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.valuationHistory.evRevenue')}</th>
            </tr>
          </thead>
          <tbody>
            {data.series.map((point) => (
              <tr className="border-b border-gray-900" key={point.year}>
                <th className="sticky left-0 bg-gray-900 py-2 pr-4 text-left font-normal tabular-nums text-gray-200" scope="row">{point.year}</th>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatResearchMetric(point.price, currency, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatResearchMetric(point.eps, currency, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatResearchMetric(point.fcf_per_share, currency, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">
                  {formatPlain(point.pe, locale)}
                  {(point.pe === null || !Number.isFinite(point.pe) || point.pe <= 0) && point.eps !== null && Number.isFinite(point.eps) && point.eps <= 0 ? (
                    <span className="block text-xs text-gray-500">{t('research.valuationHistory.eps')} ≤ 0</span>
                  ) : null}
                </td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(point.ev_to_ebitda ?? null, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(point.price_to_fcf ?? null, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(point.price_to_revenue ?? null, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(point.price_to_book ?? null, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(point.ev_to_fcf, locale)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(point.ev_to_revenue, locale)}</td>
              </tr>
            ))}
            <tr className="border-t border-gray-700">
              <th className="sticky left-0 bg-gray-900 py-2 pr-4 text-left font-normal text-gray-200" scope="row">{t('research.valuationHistory.median')}</th>
              {/* Una celda por columna, como las filas de ejercicio: con un
                  colSpan la mediana quedaba desalineada de sus multiplos. */}
              <td className="px-3 py-2" />
              <td className="px-3 py-2" />
              <td className="px-3 py-2" />
              <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">{formatPlain(data.statistics.pe.median, locale)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">{formatPlain(data.statistics.ev_to_ebitda?.median, locale)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">{formatPlain(data.statistics.price_to_fcf?.median, locale)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">{formatPlain(data.statistics.price_to_revenue?.median, locale)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">{formatPlain(data.statistics.price_to_book?.median, locale)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">{formatPlain(data.statistics.ev_to_fcf.median, locale)}</td>
              <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-100">{formatPlain(data.statistics.ev_to_revenue.median, locale)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-gray-400">
        {t('research.valuationHistory.points', { points: data.coverage.points, complete: data.coverage.complete_valuation_points })}
        {data.split_basis.splits.length > 0 ? ` · ${t('research.valuationHistory.splitNote', { count: data.split_basis.splits.length })}` : ''}
      </p>
      <p className="mt-3 text-xs leading-5 text-gray-400">
        {t('research.valuationHistory.definitions')}: {t('research.valuationHistory.definitionPe')} · {t('research.valuationHistory.definitionEvEbitda')} · {t('research.valuationHistory.definitionPriceToFcf')} · {t('research.valuationHistory.definitionPriceToRevenue')} · {t('research.valuationHistory.definitionPriceToBook')} · {t('research.valuationHistory.definitionEvToFcf')} · {t('research.valuationHistory.definitionEvToRevenue')}
      </p>
    </div>
  );
}

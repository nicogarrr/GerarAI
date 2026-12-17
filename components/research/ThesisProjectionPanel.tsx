import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatGeneratedDate } from '@/lib/format';
import {
  PROJECTION_SCENARIOS,
  formatPct,
  formatPlain,
  projectionScenarioKey,
  type ThesisProjectionResponse,
} from '@/lib/research/thesis-5y';

function projectionDayLabel(value: unknown, locale: Locale): string | null {
  // The endpoint provides calendar dates, not JavaScript's lenient date strings.
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? formatGeneratedDate(value, undefined, locale)
    : null;
}

/**
 * Proyeccion de tesis a 5 anos (GET /api/companies/{ticker}/thesis-5y).
 * Por escenario: precio objetivo con su margen de seguridad contra el precio
 * fechado y la tabla anual de ingresos, FCF y BPA proyectados. Un N/D es un
 * ejercicio sin proyeccion valida, nunca un arrastre del ultimo dato. La
 * base (ingresos, FCF, resultado neto, acciones) y el aviso de coherencia
 * del motor se muestran tal cual los devuelve el backend.
 */
export function ThesisProjectionPanel({ data, locale = DEFAULT_LOCALE }: { data: ThesisProjectionResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!data || data.escenarios === undefined) {
    return <p className="text-sm text-gray-400">{t('research.thesis5y.noData')}</p>;
  }
  const hasRows = PROJECTION_SCENARIOS.some((scenario) => data.escenarios[scenario]?.proyecciones.length > 0);
  if (!hasRows) {
    return (
      <div>
        <p className="text-sm text-gray-400">{t('research.thesis5y.noData')}</p>
        {data.disclaimer ? <p className="mt-3 text-xs leading-5 text-gray-400">{data.disclaimer}</p> : null}
      </div>
    );
  }
  const hasReportDay = projectionDayLabel(data.as_of, locale) !== null;
  return (
    <div className="space-y-5">
      {PROJECTION_SCENARIOS.map((scenario) => {
        const entry = data.escenarios[scenario];
        if (!entry) return null;
        const target = entry.precio_objetivo_5y;
        const price = target.precio_actual;
        const quoteDay = hasReportDay && typeof target.precio_fecha === 'string' && target.precio_fecha <= data.as_of
          ? projectionDayLabel(target.precio_fecha, locale)
          : null;
        const hasDatedQuote = price !== null && Number.isFinite(price) && price > 0 && quoteDay !== null;
        // The current model anchors the target and margin to this same dated quote.
        const targetValue = hasDatedQuote ? target.valor : null;
        const mos = target.mos;
        const margin = Number.isFinite(targetValue) && mos !== null && Number.isFinite(mos) ? mos : null;
        return (
          <div key={scenario} className="rounded-lg border border-gray-800 p-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="text-sm font-medium text-gray-200">{t(projectionScenarioKey(scenario))}</span>
              <span className="text-sm tabular-nums text-gray-100">
                {t('research.thesis5y.target')}: {formatPlain(targetValue, locale)}
                {margin !== null ? ` · ${t('research.thesis5y.mos', { mos: formatPct(margin * 100, locale) })}` : ''}
              </span>
            </div>
            {hasDatedQuote ? (
              <p className="mt-1 text-xs text-gray-400">
                {t('research.thesis5y.currentPrice', { price: formatPlain(price, locale), date: quoteDay })}
              </p>
            ) : null}
            {target.base ? <p className="mt-1 text-xs leading-5 text-gray-400">{target.base}</p> : null}
            {target.bloqueos.length > 0 ? (
              <p className="mt-1 text-xs leading-5 text-gray-400/80">
                {target.bloqueos.map((blocker) => String(blocker)).join(' · ')}
              </p>
            ) : null}
            {entry.proyecciones.length > 0 ? (
              <div className="mt-3 scroll-affordance-x overflow-x-auto" role="region" aria-label={t(projectionScenarioKey(scenario))} tabIndex={0}>
                <table className="w-full min-w-[560px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
                      <th className="sticky left-0 bg-gray-900 py-2 pr-4" scope="col">{t('research.thesis5y.year')}</th>
                      <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.thesis5y.revenue')}</th>
                      <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.thesis5y.fcf')}</th>
                      <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.thesis5y.eps')}</th>
                      <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.thesis5y.growth')}</th>
                      <th className="whitespace-nowrap px-3 py-2 text-right" scope="col">{t('research.thesis5y.fcfMargin')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {entry.proyecciones.map((row) => (
                      <tr className="border-b border-gray-900" key={row.ejercicio}>
                        <th className="sticky left-0 bg-gray-900 py-2 pr-4 text-left font-normal tabular-nums text-gray-200" scope="row">{row.ejercicio}</th>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(row.ingresos, locale, 0)}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(row.fcf, locale, 0)}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{formatPlain(row.bps, locale)}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{row.crecimiento.valor !== null ? formatPct(row.crecimiento.valor * 100, locale) : t('research.thesis5y.notAvailable')}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300">{row.margen_fcf.valor !== null ? formatPct(row.margen_fcf.valor * 100, locale) : t('research.thesis5y.notAvailable')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : null}
          </div>
        );
      })}
      {data.aviso_coherencia ? (
        <p className="text-xs leading-5 text-gray-400/80">{t('research.thesis5y.warning')}: {data.aviso_coherencia}</p>
      ) : null}
      {data.persistido ? (
        <p className="text-xs text-gray-400">
          {t('research.thesis5y.persisted', {
            version: data.persistido.version,
            date: formatGeneratedDate(data.persistido.created_at, undefined, locale) ?? t('research.thesis5y.notAvailable'),
          })}
        </p>
      ) : null}
      <p className="text-xs leading-5 text-gray-400">{t('research.thesis5y.currencyNote')}</p>
      {data.disclaimer ? <p className="text-xs leading-5 text-gray-400">{data.disclaimer}</p> : null}
    </div>
  );
}

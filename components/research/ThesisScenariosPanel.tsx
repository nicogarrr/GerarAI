import { Panel } from '@/components/ui/panel';
import { naFor } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import { formatScenarioMoney, scenarioCurrency } from '@/lib/research/scenario-format';
import { scenarioCoherenceText, scenarioNameText, scenarioReasonText } from '@/lib/research/thesis-scenarios-text';
import type { ScenarioKey, ScenarioMetric, ThesisScenarios } from '@/lib/actions/thesis-scenarios.actions';

const KEYS: ScenarioKey[] = ['bear', 'base', 'bull'];
/** Etiqueta de procedencia de celda: nunca el token crudo del backend. */
function etiquetaText(etiqueta: string | null | undefined, t: TranslateFn): string | null {
  if (!etiqueta || etiqueta === 'N/D') return null;
  if (etiqueta === 'INFERIDO') return t('research.scenarios.inferred');
  if (etiqueta === 'OFICIAL') return t('research.scenarios.official');
  if (etiqueta === 'DERIVADO') return t('research.scenarios.derived');
  return null;
}
const METRICS: { key: ScenarioMetric; label: (t: TranslateFn) => string; digits: number }[] = [
  { key: 'ingresos', label: (t) => t('research.scenarios.revenue'), digits: 1 },
  { key: 'fcf', label: (t) => t('research.scenarios.fcf'), digits: 1 },
  { key: 'bps', label: (t) => t('research.scenarios.eps'), digits: 2 },
];

export function ThesisScenariosPanel({
  data,
  currency,
  adrRatio,
  locale = 'es',
}: {
  data: ThesisScenarios | null;
  currency: string | null | undefined;
  adrRatio: number | null | undefined;
  locale?: Locale;
}) {
  const t = createTranslator(locale);
  const NA = naFor(locale);
  const money = scenarioCurrency(currency, adrRatio);
  if (!data || data.estado !== 'persistido') return null;
  const years = Array.from(
    new Set(KEYS.flatMap((key) => data.escenarios[key].proyecciones.map((row) => row.ejercicio))),
  ).sort((a, b) => a - b);
  if (!years.length) return null;
  return (
    <Panel title={t('research.scenarios.title')}>
      <div className="space-y-4">
        {METRICS.map((metric) => (
          <div className="min-w-0" key={metric.key}>
            <div className="space-y-3 md:hidden">
              <h3 className="text-xs font-medium uppercase text-gray-400">{metric.label(t)}</h3>
              {years.map((year) => (
                <section aria-label={`${t('research.scenarios.title')} · ${metric.label(t)} · ${year}`} className="min-w-0 rounded-lg border border-gray-800 p-3" key={year}>
                  <h4 className="text-sm font-semibold text-gray-200">{year}</h4>
                  <dl className="mt-2 space-y-3">
                    {KEYS.map((key) => {
                      const cell = data.escenarios[key].proyecciones.find((row) => row.ejercicio === year)?.[metric.key];
                      const text = formatScenarioMoney(cell?.valor ?? null, money, metric.digits, locale);
                      const reason = cell?.motivo ? scenarioReasonText(cell.motivo, locale) : (cell?.valor != null && !text ? t('research.scenarios.unverifiedCurrency') : null);
                      return (
                        <div className="min-w-0" key={key}>
                          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                            <dt className="text-sm text-gray-400 [overflow-wrap:anywhere]">{scenarioNameText(data.escenarios[key].nombre, locale)}</dt>
                            <dd className="text-sm tabular-nums text-gray-200 [overflow-wrap:anywhere]">
                              {text ?? etiquetaText(cell?.etiqueta, t) ?? NA}
                            </dd>
                          </div>
                          {reason ? <p className="mt-1 text-xs leading-5 text-gray-400 [overflow-wrap:anywhere]">{reason}</p> : null}
                        </div>
                      );
                    })}
                  </dl>
                </section>
              ))}
            </div>
            <div className="hidden overflow-x-auto md:block">
            <table className="w-full min-w-[360px] text-left text-sm">
              <caption className="pb-1 text-left text-xs font-medium uppercase text-gray-500">{metric.label(t)}</caption>
              <thead className="text-xs text-gray-500">
                <tr>
                  <th className="border-b border-gray-800 py-1" scope="col">{t('research.scenarios.year')}</th>
                  {KEYS.map((key) => (
                    <th className="border-b border-gray-800 px-3 py-1 text-right" key={key} scope="col">{scenarioNameText(data.escenarios[key].nombre, locale)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {years.map((year) => (
                  <tr className="border-b border-gray-900 last:border-0" key={year}>
                    <th className="py-1 font-normal text-gray-400" scope="row">{year}</th>
                    {KEYS.map((key) => {
                      const cell = data.escenarios[key].proyecciones.find((row) => row.ejercicio === year)?.[metric.key];
                      const text = formatScenarioMoney(cell?.valor ?? null, money, metric.digits, locale);
                      const reason = cell?.motivo ? scenarioReasonText(cell.motivo, locale) : (cell?.valor != null && !text ? t('research.scenarios.unverifiedCurrency') : null);
                      return (
                        <td className="px-3 py-1 text-right tabular-nums text-gray-200" key={key} title={reason ?? undefined}>
                          {text ?? etiquetaText(cell?.etiqueta, t) ?? NA}
                          {reason ? <span className="sr-only"> {reason}</span> : null}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        ))}
      </div>
      {data.aviso_coherencia ? <p className="mt-3 text-xs text-gray-400">{scenarioCoherenceText(data.aviso_coherencia, locale)}</p> : null}
      {(() => {
        // Margen FCF implícito (FCF/ingresos) del último ejercicio: si el
        // pesimista implica más margen que el central, se avisa en vez de
        // dejar dos tablas que se contradicen sin decirlo.
        const lastYear = years[years.length - 1];
        const margin = (key: ScenarioKey) => {
          const row = data.escenarios[key].proyecciones.find((r) => r.ejercicio === lastYear);
          const rev = row?.ingresos?.valor; const fcf = row?.fcf?.valor;
          return typeof rev === 'number' && rev > 0 && typeof fcf === 'number' ? fcf / rev : null;
        };
        const bear = margin('bear'); const base = margin('base'); const bull = margin('bull');
        const unordered = (bear !== null && base !== null && bear > base + 0.005)
          || (base !== null && bull !== null && base > bull + 0.005);
        return unordered ? <p className="mt-3 text-xs text-gray-400">{t('research.scenarios.marginCoherence', { year: lastYear })}</p> : null;
      })()}
      <p className="mt-3 text-xs text-gray-500">
        {t('research.scenarios.source', { model: data.fuente.modelo ?? NA, version: data.fuente.version ?? NA, date: data.fuente.fecha ?? NA })}
      </p>
    </Panel>
  );
}

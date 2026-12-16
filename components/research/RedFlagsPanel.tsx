import { TriangleAlert } from 'lucide-react';

import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatUserDate } from '@/lib/format';
import { formatFlagComparison, formatFlagInput, redFlagStatusKey, type RedFlagsResponse, type RedFlagStatus } from '@/lib/research/red-flags';
import { metricLabel } from '@/lib/research/metric-labels';
import { sourceDisplay } from '@/lib/research/source-display';

// Conservar el orden del motor dentro de cada estado, sin alterar sus resultados.
const PRIORITY: Record<RedFlagStatus, number> = { alerta: 0, sin_datos: 1, ok: 2, no_aplica: 3 };

/**
 * Red flags contables de la ficha (GET /api/companies/{ticker}/red-flags).
 * Checklist determinista sobre los dos ultimos ejercicios fiscales comunes:
 * cada flag muestra su valor frente a su umbral, su formula, sus entradas
 * con fuente y fecha, y los huecos declarados. Sin flags no se inventa
 * ninguna comprobacion: se declara el vacio.
 */
export function RedFlagsPanel({ data, locale = DEFAULT_LOCALE }: { data: RedFlagsResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!data || data.flags.length === 0) {
    return (
      <div>
        <p className="text-sm text-gray-400">{t('research.redFlags.noData')}</p>
        <p className="mt-3 text-xs leading-5 text-gray-400">{t('research.redFlags.note')}</p>
      </div>
    );
  }
  const summary = data.summary;
  const flags = [...data.flags].sort((a, b) => PRIORITY[a.status] - PRIORITY[b.status]);
  return (
    <div className="min-w-0 [overflow-wrap:anywhere]">
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-sm tabular-nums text-gray-300">
        <span>{t('research.redFlags.statusAlert')}: {summary.alertas}</span>
        <span>{t('research.redFlags.statusMissing')}: {summary.sin_datos}</span>
        <span>{t('research.redFlags.statusNotApplicable')}: {summary.no_aplica}</span>
      </p>
      {data.sector_model?.note ? (
        <p className="mt-2 text-sm leading-6 text-gray-300">{data.sector_model.note}</p>
      ) : null}
      <ul className="mt-3 space-y-3">
        {flags.map((flag) => {
          const inputs = Object.entries(flag.inputs);
          const { value, threshold } = formatFlagComparison(flag, locale);
          const disclosure = inputs.length
            ? `${t('research.redFlags.formula')} · ${t('research.sources')}`
            : t('research.redFlags.formula');
          return (
            <li key={flag.key} className="rounded-lg border border-gray-800 px-3 pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="min-w-0 text-sm font-semibold text-gray-100">{flag.label}</h3>
                <span
                  className={
                    flag.status === 'alerta'
                      ? 'inline-flex items-center gap-1 rounded-full bg-surface-2 px-2 py-0.5 text-xs font-semibold text-bad'
                      : flag.status === 'ok'
                        ? 'rounded-full bg-teal-950/60 px-2 py-0.5 text-xs text-teal-300'
                        : 'rounded-full bg-surface-2 px-2 py-0.5 text-xs text-gray-300'
                  }
                >
                  {flag.status === 'alerta' ? <TriangleAlert className="size-4" aria-hidden="true" /> : null}
                  {t(redFlagStatusKey(flag.status))}
                </span>
              </div>
              <div className="mt-2 text-sm tabular-nums text-gray-300">
                {t('research.redFlags.value')}: {value}
                {threshold !== null ? ` · ${t('research.redFlags.threshold')}: ${threshold}` : ''}
              </div>
              {flag.detail ? <p className="mt-1 text-xs leading-5 text-gray-400">{flag.detail}</p> : null}
              {flag.missing_inputs.length > 0 ? (
                <p className="mt-1 text-xs leading-5 text-gray-300">
                  {t('research.redFlags.missingInputs')}: {flag.missing_inputs.map((m) => metricLabel(m, locale)).join(', ')}
                </p>
              ) : null}
              <details>
                <summary className="min-h-11 cursor-pointer py-3 text-xs font-medium text-teal-300 focus-visible:outline-2 focus-visible:outline-teal-300">
                  {disclosure}
                  <span className="sr-only">: {flag.label}</span>
                </summary>
                <div className="space-y-2 pb-3 text-xs leading-5 text-gray-300">
                  <p>{flag.formula}</p>
                  {inputs.length > 0 ? (
                    <ul className="space-y-1 tabular-nums text-gray-400">
                      {inputs.map(([metric, input]) => (
                        <li key={metric}>
                          {metricLabel(metric, locale)}
                          {input.fiscal_year !== null ? ` · FY${input.fiscal_year}` : ''}
                          {input.value !== null ? ` · ${formatFlagInput(metric, input.value, locale)}` : ''}
                          {input.source ? ` · ${sourceDisplay(input.source, t)}` : ''}
                          {input.filed ? ` · ${formatUserDate(input.filed, undefined, undefined, locale)}` : ''}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              </details>
            </li>
          );
        })}
      </ul>
      <p className="mt-3 text-xs leading-5 text-gray-400">{t('research.redFlags.note')}</p>
    </div>
  );
}

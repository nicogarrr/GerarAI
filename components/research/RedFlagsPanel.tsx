import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatGeneratedDate } from '@/lib/format';
import { formatPlain, redFlagStatusKey, type RedFlagsResponse } from '@/lib/research/red-flags';
import { metricLabel } from '@/lib/research/metric-labels';
import { sourceDisplay } from '@/lib/research/source-display';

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
  return (
    <div>
      <p className="text-sm text-gray-300">
        {t('research.redFlags.summary', { alerts: summary.alertas, missing: summary.sin_datos, notApplicable: summary.no_aplica })}
      </p>
      {data.sector_model?.note ? (
        <p className="mt-2 text-sm leading-6 text-amber-200/90">{data.sector_model.note}</p>
      ) : null}
      <ul className="mt-3 space-y-3">
        {data.flags.map((flag) => (
          <li key={flag.key} className="rounded-lg border border-gray-800 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="min-w-0 break-words text-sm font-medium text-gray-200">{flag.label}</span>
              <span
                className={
                  flag.status === 'alerta'
                    ? 'shrink-0 rounded-full bg-gray-800/60 px-2 py-0.5 text-xs text-gray-400'
                    : flag.status === 'ok'
                      ? 'shrink-0 rounded-full bg-teal-950/60 px-2 py-0.5 text-xs text-teal-300'
                      : 'shrink-0 rounded-full bg-surface-2 px-2 py-0.5 text-xs text-gray-400'
                }
              >
                {t(redFlagStatusKey(flag.status))}
              </span>
            </div>
            <div className="mt-2 text-sm tabular-nums text-gray-300">
              {t('research.redFlags.value')}: {formatPlain(flag.value, locale)}
              {flag.threshold !== null ? ` · ${t('research.redFlags.threshold')}: ${formatPlain(flag.threshold, locale)}` : ''}
            </div>
            <p className="mt-1 text-xs leading-5 text-gray-400">{t('research.redFlags.formula')}: {flag.formula}</p>
            {flag.detail ? <p className="mt-1 text-xs leading-5 text-gray-400">{flag.detail}</p> : null}
            {flag.missing_inputs.length > 0 ? (
              <p className="mt-1 text-xs leading-5 text-gray-400/80">
                {t('research.redFlags.missingInputs')}: {flag.missing_inputs.map((m) => metricLabel(m, locale)).join(', ')}
              </p>
            ) : null}
            {Object.keys(flag.inputs).length > 0 ? (
              <ul className="mt-2 space-y-1">
                {Object.entries(flag.inputs).map(([metric, input]) => (
                  <li key={metric} className="text-xs tabular-nums text-gray-500">
                    {metricLabel(metric, locale)}
                    {input.fiscal_year !== null ? ` · FY${input.fiscal_year}` : ''}
                    {input.value !== null ? ` · ${formatPlain(input.value, locale)}` : ''}
                    {input.source ? ` · ${sourceDisplay(input.source, t)}` : ''}
                    {input.filed ? ` · ${formatGeneratedDate(input.filed, undefined, locale)}` : ''}
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs leading-5 text-gray-400">{t('research.redFlags.note')}</p>
    </div>
  );
}

import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { formatGeneratedDate } from '@/lib/format';
import type { DataDepthResponse } from '@/lib/research/data-depth';
import { assessDataCompleteness, coherenceText } from '@/lib/research/model-coherence';

/**
 * Profundidad de datos (GET /api/companies/{ticker}/data-depth).
 * Tres filas medidas: ejercicios anuales guardados, sesiones con cierre y
 * transcripciones importadas. Cada fila declara su estado (disponible o
 * sin datos) con su nota; nunca se compara con otra herramienta ni se
 * promete lo que no hay guardado.
 */
export function DataDepthPanel({ data, locale = DEFAULT_LOCALE }: { data: DataDepthResponse | null; locale?: Locale }) {
  const t = createTranslator(locale);
  if (!data) {
    return <p className="text-sm text-gray-400">{t('research.dataDepth.noData')}</p>;
  }
  const rows: { label: string; status: string; figures: string; note: string }[] = [
    {
      label: t('research.dataDepth.financials'),
      status: data.financials.status,
      figures:
        data.financials.fiscal_years > 0 && data.financials.first_fiscal_year !== null && data.financials.last_fiscal_year !== null
          ? t('research.dataDepth.years', { count: data.financials.fiscal_years, first: data.financials.first_fiscal_year, last: data.financials.last_fiscal_year })
          : t('research.dataDepth.statusMissing'),
      note: data.financials.note,
    },
    {
      label: t('research.dataDepth.prices'),
      status: data.prices.status,
      figures:
        data.prices.days > 0
          ? t('research.dataDepth.days', {
              count: data.prices.days,
              first: data.prices.first_date ? (formatGeneratedDate(data.prices.first_date, undefined, locale) ?? '') : t('research.dataDepth.statusMissing'),
              last: data.prices.last_date ? (formatGeneratedDate(data.prices.last_date, undefined, locale) ?? '') : t('research.dataDepth.statusMissing'),
            })
          : t('research.dataDepth.statusMissing'),
      note: data.prices.note,
    },
    {
      label: t('research.dataDepth.transcripts'),
      status: data.transcripts.status,
      figures: t('research.dataDepth.count', { count: data.transcripts.count }),
      note: data.transcripts.note,
    },
  ];
  const completeness = assessDataCompleteness(data);
  const ct = coherenceText(locale);
  return (
    <div className="min-w-0">
      <p className="text-sm leading-6 text-gray-200 [overflow-wrap:anywhere]" data-testid="data-completeness">
        <span className="font-medium">{ct.completeness(completeness.present, completeness.total, completeness.pct)}</span>
        {' '}<span className="text-gray-400">{ct.completenessHow}</span>
        {completeness.missing.length ? (
          <span className="block text-gray-300">{ct.missingSection(completeness.missing.map((m) => ct.sections[m]).join(', '))}</span>
        ) : null}
        {completeness.priceAgeDays !== null ? (
          <span className="block text-gray-400">{ct.priceAge(completeness.priceAgeDays)}</span>
        ) : null}
      </p>
    <ul className="mt-3 space-y-3">
      {rows.map((row) => (
        <li key={row.label} className="min-w-0 rounded-lg border border-gray-800 p-3 [overflow-wrap:anywhere]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-medium text-gray-200">{row.label}</span>
            <span
              className={
                row.status === 'ok'
                  ? 'shrink-0 rounded-full bg-teal-950/60 px-2 py-0.5 text-xs text-teal-300'
                  : 'shrink-0 rounded-full bg-surface-2 px-2 py-0.5 text-xs text-gray-400'
              }
            >
              {row.status === 'ok' ? t('research.dataDepth.statusOk') : t('research.dataDepth.statusMissing')}
            </span>
          </div>
          <p className="mt-2 text-sm tabular-nums text-gray-300">{row.figures}</p>
          <p className="mt-1 text-xs leading-5 text-gray-400">{row.note}</p>
        </li>
      ))}
    </ul>
    </div>
  );
}

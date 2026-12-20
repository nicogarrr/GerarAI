import { isUnofficialSource } from '@/lib/research/source-quality';
import { SlidersHorizontal } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { OverflowScrollRegion } from '@/components/ui/overflow-scroll-region';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';
import { Input } from '@/components/ui/input';
import { Stat } from '@/components/ui/stat';
import { getFinancialTerminal } from '@/lib/actions/research-tools.actions';
import { financialDefinition, financialFormula, financialPeriod, financialSegment, loadedFinancialRange } from '@/lib/research/financial-display';
import { metricLabel } from '@/lib/research/metric-labels';
import { formatConfidence, formatGeneratedDate, formatPercent, naFor } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import type { TranslationKey } from '@/lib/i18n/t';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import { formatProvenanceValue } from '@/lib/research/provenance-format';
import { hasUnverifiedResearchMoneyUnit } from '@/lib/research/monetary-unit';
import { annualSummary, precedingThreeAnnualCloses } from '@/lib/research/terminal-summary';
import { sortTerminalSeries, terminalMetricProvenance, terminalSourceCategory, type TerminalSourceCategory } from '@/lib/research/terminal-provenance';
import FundamentalOverlayChart from '@/components/research/FundamentalOverlayChart';

/** TACC con signo: el helper compartido pone el espacio duro en es-ES («+8,4 %») y nada en inglés («+8.4%»). */
function pctText(raw: number, locale: Locale): string {
  return formatPercent(raw, { fromRatio: false, digits: 1, signDisplay: 'always' }, undefined, locale);
}

/** Media, mínimo, máximo y TACC de los ejercicios cargados (determinista, sin modelo). */
function AnnualSummaryLine({ series, t, locale }: { series: FinancialTerminalData['metrics'][number]['series']; t: TranslateFn; locale: Locale }) {
  const summary = annualSummary(series);
  if (!summary || summary.years < 2) return null;
  const fmt = (n: number) => formatProvenanceValue(n, summary.unit, locale);
  const cagr = summary.cagr !== null
    ? t('research.terminalSection.summaryCagr', { from: String(summary.firstYear), to: String(summary.lastYear), pct: pctText(summary.cagr, locale) })
    : summary.cagrReason === 'ratio' ? t('research.terminalSection.summaryCagrRatio') : t('research.terminalSection.summaryCagrSign');
  return <p className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-sm text-gray-400" data-testid="terminal-annual-summary">
    <span className="font-medium text-gray-200">{cagr}</span>
    <span>{t('research.terminalSection.summaryStats', { years: summary.years, from: String(summary.firstYear), to: String(summary.lastYear), mean: fmt(summary.mean) })}</span>
    <span>{t('research.terminalSection.summaryRange', { min: fmt(summary.min.value), minYear: String(summary.min.year), max: fmt(summary.max.value), maxYear: String(summary.max.year) })}</span>
  </p>;
}

function AnnualClosesComparison({ series, t }: { series: FinancialTerminalData['metrics'][number]['series']; t: TranslateFn }) {
  const comparison = precedingThreeAnnualCloses(series);
  if (!comparison) return null;
  return <p className="mt-2 text-sm tabular-nums text-gray-300" data-testid="terminal-preceding-annual-closes">
    {t('research.ttm.basisFy')} {comparison.year}: {formatProvenanceValue(comparison.value, comparison.unit, 'es')}
    {' · '}{t('research.terminalSection.summaryStats', {
      years: 3, from: String(comparison.from), to: String(comparison.to),
      mean: formatProvenanceValue(comparison.mean, comparison.unit, 'es'),
    })}
  </p>;
}

const SOURCE_CATEGORY_KEYS: Record<TerminalSourceCategory, TranslationKey> = {
  official: 'research.terminalSection.sourceCategory.official',
  unofficial: 'research.terminalSection.sourceCategory.unofficial',
  calculated: 'research.terminalSection.sourceCategory.calculated',
  other: 'research.terminalSection.sourceCategory.other',
  unknown: 'research.terminalSection.sourceCategory.unknown',
};

function evidenceUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null;
  } catch {
    return null;
  }
}

/**
 * Frescura y fuente de la métrica en una línea: último periodo, amplitud
 * del historial cargado, mezcla de categorías de fuente (sin marcas de
 * proveedor, #5748) y fecha de publicación más reciente conocida. Sin
 * fecha conocida lo dice; nunca la sustituye por ingesta ni por cierre.
 */
function ProvenanceLine({ series, t, locale }: { series: FinancialTerminalData['metrics'][number]['series']; t: TranslateFn; locale: Locale }) {
  const provenance = terminalMetricProvenance(series);
  if (!provenance.latest) return null;
  const sources = (Object.entries(provenance.sourceMix) as Array<[TerminalSourceCategory, number]>)
    .sort((a, b) => b[1] - a[1])
    .map(([category, count]) => `${t(SOURCE_CATEGORY_KEYS[category])} (${count})`)
    .join(' · ');
  const period = financialPeriod(provenance.latest.period, locale);
  const line = provenance.firstFiscalYear !== null && provenance.lastFiscalYear !== null && provenance.fiscalYears > 1
    ? t('research.terminalSection.provenanceLine', { period, years: provenance.fiscalYears, from: provenance.firstFiscalYear, to: provenance.lastFiscalYear, sources })
    : t('research.terminalSection.provenanceLineNoRange', { period, sources });
  // Sin edad conocida (publicación en el futuro o sin fecha legible) no se
  // dice «hace 0 días», que leía una fecha futura como si fuera de hoy:
  // se publica la fecha sin el paréntesis de edad (FICHA-12).
  const publishedDate = provenance.latestPublishedAt
    ? formatGeneratedDate(provenance.latestPublishedAt, undefined, locale) ?? provenance.latestPublishedAt
    : null;
  const published = publishedDate
    ? provenance.publishedAgeDays !== null
      ? t('research.terminalSection.provenancePublished', { date: publishedDate, days: provenance.publishedAgeDays })
      : t('research.terminalSection.provenancePublishedNoAge', { date: publishedDate })
    : t('research.terminalSection.provenancePublishedUnknown');
  return <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-sm text-gray-400" data-testid="terminal-provenance">
    <span>{line}</span>
    <span>{published}</span>
    {provenance.freshness === 'stale' ? <span className="font-medium text-gray-300">{t('research.terminalSection.provenanceStale')}</span> : null}
  </p>;
}

function PublishedCell({ point, t, locale }: { point: FinancialTerminalData['metrics'][number]['series'][number]; t: TranslateFn; locale: Locale }) {
  const published = formatGeneratedDate(point.published_at, undefined, locale);
  if (published) return <>{published}</>;
  const computed = formatGeneratedDate(point.computed_at, undefined, locale);
  if (computed) return <>{t('research.terminalSection.computedOn', { date: computed })}</>;
  return <>{t('research.terminalSection.publishedUnknown')}</>;
}

export type FinancialTerminalData = Awaited<ReturnType<typeof getFinancialTerminal>>;

/** Estados persistidos por el backend con etiqueta traducida (research.terminalSection.status). */
const STATUS_KEYS: Record<string, TranslationKey> = { reported: 'research.terminalSection.status.reported', normalized: 'research.terminalSection.status.normalized', calculated: 'research.terminalSection.status.calculated', unknown: 'research.terminalSection.status.unknown', annual: 'research.terminalSection.status.annual', quarterly: 'research.terminalSection.status.quarterly', all: 'research.terminalSection.status.all', available: 'research.terminalSection.status.available', partial: 'research.terminalSection.status.partial', missing: 'research.terminalSection.status.missing', unavailable: 'research.terminalSection.status.unavailable', blocked: 'research.terminalSection.status.blocked', ok: 'research.terminalSection.status.ok' };

function label(value: string | null | undefined, t: TranslateFn): string {
  if (!value) return '—';
  return STATUS_KEYS[value] ? t(STATUS_KEYS[value]) : value.replaceAll('_', ' ');
}

function value(raw: string | number | null, unit: string, t: TranslateFn, locale: Locale) {
  if (raw === null || String(raw).trim() === '' || !Number.isFinite(Number(raw))) return naFor(locale);
  if (!unit?.trim()) return t('research.terminalSection.noUnit');
  const amount = formatProvenanceValue(raw, unit, locale);
  return hasUnverifiedResearchMoneyUnit(unit) ? <>
    <span>{amount}</span>
    <span className="mt-1 block text-xs font-medium text-amber-200">{t('research.monetaryUnitUnverified')}</span>
  </> : amount;
}

/**
 * Terminal financiero como sección de la pestaña Finanzas (antes página
 * propia `/financial-terminal`, que ahora redirige aquí). El formulario de
 * controles es un GET a la propia ficha: el hidden `view=valoracion` mantiene
 * la pestaña al aplicar.
 */
export function FinancialTerminalSection({ terminal, metrics, years, periodicity, locale = DEFAULT_LOCALE, ticker }: { terminal: FinancialTerminalData; metrics?: string; years: number; periodicity: string; locale?: Locale; ticker?: string }) {
  const t = createTranslator(locale);
  return <div className="grid min-w-0 gap-6">
    <section className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">{[[t('research.terminalSection.coverage'), formatPercent(terminal.coverage.percent, { fromRatio: false, digits: 0 }, undefined, locale)], [t('research.terminalSection.available'), `${terminal.coverage.available}/${terminal.coverage.requested}`], [t('research.terminalSection.yearsLoaded'), loadedFinancialRange(terminal.metrics) ?? naFor(locale)], [t('research.terminalSection.periodicity'), label(terminal.periodicity, t)]].map(([label, data]) => <Stat key={label} label={label} size="sm" value={data} />)}</section>
    <p className="-mt-3 text-xs text-gray-500" data-testid="terminal-coverage-explainer">{t('research.terminalSection.coverageExplainer')}</p>
    <FundamentalOverlayChart ticker={ticker} locale={locale} metrics={terminal.metrics.map((metric) => ({ metric: metric.metric, series: metric.series }))} />
    <form aria-label={t('research.terminalSection.formAria')} className="rounded-xl border border-gray-800 bg-surface-1 p-4" action="#terminal" method="get">
      <input type="hidden" name="view" value="valoracion" />
<div className="mb-3 flex items-center gap-2"><SlidersHorizontal aria-hidden="true" className="h-4 w-4 text-teal-300" /><h3 className="font-semibold text-gray-200">{t('research.terminalSection.controls')}</h3></div><div className="grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_120px_160px_auto]"><label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('research.terminalSection.metrics')}</span><Input className="min-h-11" defaultValue={metrics} name="metrics" placeholder={t('research.terminalSection.metricsPlaceholder')} /></label><label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('research.terminalSection.yearsLabel')}</span><Input className="min-h-11" defaultValue={years} max="20" min="1" name="years" type="number" inputMode="numeric" /></label><label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('research.terminalSection.periodicity')}</span><select className="h-11 rounded-md border border-gray-800 bg-black px-3 text-base text-gray-200 sm:h-9 sm:text-sm" defaultValue={periodicity} name="periodicity"><option value="annual">{t(STATUS_KEYS.annual)}</option><option value="quarterly">{t(STATUS_KEYS.quarterly)}</option><option value="all">{t(STATUS_KEYS.all)}</option></select></label><Button type="submit">{t('research.terminalSection.apply')}</Button></div><div className="mt-3 flex flex-wrap items-center gap-2 text-sm text-gray-400"><span>{t('research.terminalSection.historyPresets')}</span>{[5, 10, 20].map((preset) => { const params = new URLSearchParams({ view: 'valoracion', years: String(preset), periodicity }); if (metrics?.trim()) params.set('metrics', metrics.trim()); return <a aria-current={years === preset ? 'true' : undefined} className={years === preset ? 'inline-flex min-h-11 items-center rounded-md border border-teal-800 px-3 font-medium text-teal-300' : 'inline-flex min-h-11 items-center rounded-md border border-gray-800 px-3 text-gray-300 hover:text-teal-200'} data-testid={`terminal-history-preset-${preset}`} href={`?${params}#terminal`} key={preset}>{t('research.terminalSection.historyPresetYears', { years: preset })}</a>; })}</div></form>
    <section className="grid min-w-0 gap-5">{terminal.metrics.map((metric) => <article className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-5" key={metric.metric}>
<div className="flex min-w-0 flex-col gap-3 md:flex-row md:items-start"><div className="min-w-0 [overflow-wrap:anywhere]"><div className="flex flex-wrap items-center gap-2"><h3 className="text-lg font-semibold text-gray-100">{metricLabel(metric.metric, locale)}</h3><Badge className={metric.status === 'available' ? 'border-teal-800 text-teal-300' : 'border-gray-700 text-gray-400'} variant="outline">{label(metric.status, t)}</Badge></div><p className="mt-2 text-sm text-gray-400">{financialDefinition(metric.definition, locale)}</p>{metric.canonical_formula ? <code className="mt-2 block text-xs text-teal-300">{financialFormula(metric.canonical_formula, locale)}</code> : null}</div><div className="flex flex-wrap gap-2 md:ml-auto"><Badge variant="outline">{t(metric.periods === 1 ? 'research.terminalSection.periodOne' : 'research.terminalSection.periodMany', { count: metric.periods })}</Badge>{metric.segments.map((segment) => <Badge key={segment} variant="outline">{financialSegment(segment, locale)}</Badge>)}</div></div><AnnualSummaryLine locale={locale} series={metric.series} t={t} /><ProvenanceLine locale={locale} series={metric.series} t={t} />{metric.metric === 'total_assets' && locale === 'es' ? <AnnualClosesComparison series={metric.series} t={t} /> : null}{metric.series.some(point => isUnofficialSource(point.source.type)) ? <p className="mt-2 text-xs text-gray-300">{t('research.facts.unofficial')}</p> : null}{metric.series.some((point) => point.period !== 'unknown' || point.value !== null) ? <OverflowScrollRegion label={t('research.terminalSection.seriesLabel', { metric: metricLabel(metric.metric, locale) })} className="mt-4 w-full min-w-0 max-w-full" regionClassName="overscroll-x-contain"><table className="w-full min-w-[640px] sm:min-w-[1000px] text-left text-sm"><caption className="sr-only">{t('research.terminalSection.seriesCaption', { metric: metricLabel(metric.metric, locale) })}</caption><thead className="text-xs uppercase text-gray-500"><tr><th className="border-b border-gray-800 py-2 pr-3" scope="col">{t('research.terminalSection.colPeriod')}</th><th className="border-b border-gray-800 px-3 py-2 text-right" scope="col">{t('research.terminalSection.colValue')}</th><th className="border-b border-gray-800 px-3 py-2" scope="col">{t('research.terminalSection.colStatus')}</th><th className="border-b border-gray-800 px-3 py-2" scope="col">{t('research.terminalSection.colSegment')}</th><th className="border-b border-gray-800 px-3 py-2" scope="col">{t('research.terminalSection.colSource')}</th><th className="border-b border-gray-800 px-3 py-2" scope="col">{t('research.terminalSection.colPublished')}</th><th className="border-b border-gray-800 px-3 py-2 text-right" scope="col">{t('research.terminalSection.colConfidence')}</th></tr></thead><tbody>{sortTerminalSeries(metric.series.filter((point) => point.period !== 'unknown' || point.value !== null)).reverse().map((point) => <tr className="border-b border-gray-900" key={`${point.id}-${point.period}-${point.status}`}><th className="py-3 pr-3 text-left text-sm font-medium text-gray-300" scope="row">{financialPeriod(point.period, locale)}</th><td className="px-3 py-3 text-right font-semibold text-gray-100">{value(point.value, point.unit, t, locale)}</td><td className="px-3 py-3"><Badge variant="outline">{label(point.status, t)}</Badge></td><td className="px-3 py-3 text-gray-400">{financialSegment(point.segment, locale)}</td><td className="px-3 py-3 text-gray-400">{t(SOURCE_CATEGORY_KEYS[terminalSourceCategory(point.source?.type)])}{evidenceUrl(point.source?.url) ? <> · <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200" href={evidenceUrl(point.source?.url) ?? undefined} rel="noopener noreferrer" target="_blank">{t('research.terminalSection.viewDocument')}</a></> : null}</td><td className="px-3 py-3 text-gray-400"><PublishedCell locale={locale} point={point} t={t} /></td><td className="px-3 py-3 text-right text-gray-400">{formatConfidence(point.confidence)}</td></tr>)}</tbody></table></OverflowScrollRegion> : <EmptyState className="mt-4 p-4" description={metric.missing_reason ?? undefined} title={metric.missing_reason ? t('research.terminalSection.noData') : t('research.terminalSection.noObservations')} />}</article>)}</section>
  </div>;
}

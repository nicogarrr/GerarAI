import type { Metadata } from 'next';
import Link from 'next/link';
import { HistoryBackLink } from '@/components/common/HistoryBackLink';
import { notFound } from 'next/navigation';
import { ArrowLeft } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { EmptyLink, EmptyState } from '@/components/ui/empty-state';
import { getScreenerWorkspace, runSavedScreen } from '@/lib/actions/research-tools.actions';
import { formatNumber, formatPercent } from '@/lib/format';
import { getLocale, getT } from '@/lib/i18n/server';
import { formatScreenCriterionRight, formatScreenCriterionValue, formatScreenOperator, formatScreenRank, screenCriterionMetricLabel, screenMissingDataEntry, screenMissingFieldsLabel } from '@/lib/screener-results';

// Sin metadata propia la pestaña heredaba el título genérico de la app y
// todos los filtros guardados se llamaban igual (WCAG 2.4.2).
export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('screener.savedMetaTitle') };
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export default async function SavedScreenResultsPage({ params }: { params: Promise<{ screenId: string }> }) {
  const { screenId } = await params;
  const t = await getT();
  const locale = await getLocale();
  // Un id que no es un entero positivo (/screeners/abc) o un filtro que no
  // existe o no es tuyo (/screeners/999999) es un 404 honesto, no la página
  // genérica de error con «Reintentar» (reintentar nunca lo arregla).
  const id = /^\d+$/.test(screenId) ? Number(screenId) : Number.NaN;
  if (!Number.isSafeInteger(id) || id <= 0) notFound();
  const workspace = await getScreenerWorkspace();
  const screen = workspace.screens.find(item => item.id === id);
  if (!screen) notFound();
  const name = screen.name || t('screener.savedFallbackName');
  const result = await runSavedScreen(id);
  const newMatches = new Set(result.new_match_company_ids ?? []);
  // Explicación honesta del 0 coincidencias: si el filtro no coincide por
  // FALTA DE DATO (p.ej. roic >= wacc sin cobertura de wacc), se dice qué
  // métrica falta y en cuántas empresas; no se inventa el dato que falta.
  // Solo campos de CRITERIOS (el ranking nunca decide pertenencia).
  const missingCompanies = new Map<string, Set<number>>();
  for (const row of result.results) {
    for (const criterion of row.criteria) {
      for (const field of criterion.missing_fields ?? []) {
        const companies = missingCompanies.get(field) ?? new Set<number>();
        companies.add(row.company_id);
        missingCompanies.set(field, companies);
      }
    }
  }
  const topMissing = Array.from(missingCompanies, ([field, companies]) => [field, companies.size] as const)
    .sort((a, b) => b[1] - a[1]).slice(0, 3);
  const hasMissingData = topMissing.length > 0 || Boolean(result.metrics_without_data?.length);
  const noMatches = result.match_count === 0 && result.company_count > 0 && !hasMissingData;
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
      <header className="border-b border-gray-800 pb-5">
        <Button asChild className="mb-4" size="sm" variant="ghost">
          <HistoryBackLink href="/screener?tab=filtros">
            <ArrowLeft className="h-4 w-4" />Screeners
          </HistoryBackLink>
        </Button>
        <p className="text-sm font-semibold uppercase text-teal-300">{t('screener.savedKicker')}</p>
        <h1 className="mt-1 text-3xl font-bold text-gray-100">{name}</h1>
        <p className="mt-2 text-sm text-gray-400">
          {formatNumber(result.match_count, { maximumFractionDigits: 0 }, undefined, locale)}{' '}
          {result.match_count === 1 ? t('screener.matches.one') : t('screener.matches.other')} {t('screener.summaryIn')}{' '}
          {formatNumber(result.company_count, { maximumFractionDigits: 0 }, undefined, locale)}{' '}
          {result.company_count === 1 ? t('screener.companies.one') : t('screener.companies.other')}. {t('screener.savedSummaryNote')}
        </p>
        {screen.universe === 'watchlist' ? (
          <p className="mt-2"><Badge variant="outline">{t('screener.screens.universeWatchlist')}</Badge></p>
        ) : null}
      </header>
      {result.metrics_without_data && result.metrics_without_data.length > 0 ? (
        <p className="rounded-md border border-gray-700 bg-gray-800/30 p-3 text-sm text-gray-300" role="alert">
          {t('screener.metricsWithoutData', { metrics: screenMissingFieldsLabel(result.metrics_without_data, locale) })}
        </p>
      ) : null}
      {result.match_count === 0 && result.company_count > 0 && topMissing.length > 0 ? (
        <p className="rounded-md border border-gray-700 bg-gray-800/30 p-3 text-sm text-gray-300" role="alert">
          {t('screener.noMatchMissingData', { details: topMissing.map(([field, count]) => screenMissingDataEntry(field, count, result.company_count, locale)).join(', ') })}
        </p>
      ) : null}
      {result.match_count === 0 && !hasMissingData ? (
        <EmptyState
          title={t(noMatches ? 'screener.screens.noMatchesTitle' : 'common.states.noResults')}
          description={noMatches ? t('screener.screens.noMatchesBody') : undefined}
          action={<EmptyLink href="/screener?tab=filtros">{t('screener.screens.noMatchesAction')}</EmptyLink>}
        />
      ) : null}
      <section className="grid gap-3">
        {result.results.filter(row => row.matched).map((row) => (
          <article
            className={`rounded-xl border p-4 ${row.matched ? 'border-teal-900/70 bg-teal-950/10' : 'border-gray-800 bg-surface-1'}`}
            key={row.company_id}
          >
            <div className="flex flex-col gap-3 md:flex-row md:items-center">
              <div>
                <Link className="relative font-mono text-lg font-semibold text-teal-300 before:absolute before:-inset-x-1.5 before:-inset-y-2 before:content-[''] hover:text-teal-200 max-sm:inline-flex max-sm:min-h-11 max-sm:min-w-11 max-sm:items-center max-sm:before:content-none" href={`/research/${row.ticker}`}>
                  {row.ticker}
                </Link>
                <p className="text-sm text-gray-500">{row.name}</p>
              </div>
              <div className="flex flex-wrap gap-2 md:ml-auto">
                <Badge variant="outline">{row.matched ? t('screener.match') : t('screener.noMatch')}</Badge>
                {newMatches.has(row.company_id) ? <Badge>{t('screener.newMatch')}</Badge> : null}
                {result.ranking_formula ? <Badge variant="outline">
                  {t('screener.rank')}{' '}
                  {formatScreenRank(row.rank_value, result.ranking_formula, locale)}
                </Badge> : null}
                {row.pro_score?.score_0_100 != null ? (
                  <Badge variant="outline">
                    {t('screener.screens.colProScore')}{' '}
                    {formatNumber(row.pro_score.score_0_100, { maximumFractionDigits: 0 }, undefined, locale)}
                    {' · '}{t('screener.screens.proScoreCriteria', { scored: row.pro_score.scored_criteria, total: row.pro_score.total_criteria })}
                  </Badge>
                ) : null}
                <Badge variant="outline">
                  {t('screener.coverage')}{' '}
                  {formatPercent(row.coverage_percent, { fromRatio: false, digits: 0 }, undefined, locale)}
                </Badge>
                <Badge variant="outline">
                  {t('screener.confidence')} {formatPercent(Number(row.confidence), { digits: 0 }, undefined, locale)}
                </Badge>
              </div>
            </div>
            {row.missing_fields.length ? (
              <p className="mt-3 text-sm text-gray-400">
                {t('screener.missing')}: {screenMissingFieldsLabel(row.missing_fields, locale)}
              </p>
            ) : null}
            <div className="mt-3 grid gap-2 md:grid-cols-2">
              {row.criteria.map((criterion, index) => (
                <div className="flex flex-wrap items-baseline gap-2 rounded-md border border-gray-800 p-3 text-xs" key={index}>
                  {/* Sin dato (o no evaluable) no es incumplimiento: el motor devuelve
                      passed=false en ambos casos y «NO CUMPLE» afirmaba algo que no se sabe. */}
                  <span className={criterion.passed ? 'text-teal-300' : criterion.missing_fields?.length || criterion.status === 'unevaluable' ? 'text-gray-400' : 'text-red-300'}>
                    {criterion.passed ? t('screener.criterionPass') : criterion.missing_fields?.length || criterion.status === 'unevaluable' ? t('screener.criterionNoData') : t('screener.criterionFail')}
                  </span>
                  <span className="text-gray-300">
                    {screenCriterionMetricLabel(criterion.left, locale)}{' '}
                    {formatScreenCriterionValue(criterion.left_value, criterion.left, locale, criterion.left_unit)}{' '}
                    {formatScreenOperator(criterion.operator)}{' '}
                    {formatScreenCriterionRight(criterion.right, criterion.left, locale)}
                  </span>
                  {criterion.extraordinary ? <span className="text-gray-400">· {t('screener.extraordinaryValue')}</span> : null}
                </div>
              ))}
            </div>
          </article>
        ))}
      </section>
    </main>
  );
}

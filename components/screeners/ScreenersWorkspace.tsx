import { Suspense } from 'react';
import Link from 'next/link';
import { Calculator, ChevronDown, Filter, Play, Save } from 'lucide-react';

import { MutationForm } from '@/components/forms/MutationForm';
import { ResultsSectionSkeleton, SavedScreensSkeleton, ScreenersBodySkeleton } from '@/components/screeners/ScreenersSkeletons';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { DegradedState, TimedFallback } from '@/components/ui/degraded-state';
import { EmptyLink, EmptyState } from '@/components/ui/empty-state';
import { Badge } from '@/components/ui/badge';
import { InfoTip } from '@/components/ui/info-tip';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { CriterionFields, CustomMetricFields, FormulaField, RankingFields } from '@/components/screeners/FilterFields';
import {
  createCustomMetricResult,
  createSavedScreenResult,
  updateSavedScreenResult,
  deleteSavedScreen,
  getSavedScreens,
  getScreenerMetricCoverage,
  getScreenerMetrics,
  runAdHocScreen,
  type CustomMetric,
  type SavedScreen,
  type ScreenCriterion,
  type ScreenResult,
} from '@/lib/actions/research-tools.actions';
import BackendOffline from '@/components/system/BackendOffline';
import { BackendOfflineRetryScope } from '@/components/system/BackendOfflineAutoRetry';
import { OverflowScrollRegion } from '@/components/ui/overflow-scroll-region';
import { SubmitButton } from '@/components/screeners/SubmitButton';
import { ExportTableButtons } from '@/components/ui/ExportCsvButton';
import { SaveFilterForm } from '@/components/screeners/SaveFilterForm';
import ScreenerTabs from '@/components/screener/ScreenerTabs';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getErrorMessage } from '@/lib/types/errors';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import type { Formatters } from '@/lib/format';
import { getFormat, getT } from '@/lib/i18n/server';
import type { TranslateFn } from '@/lib/i18n/translate';
import { formatScreenCriterionRight, formatScreenCriterionValue, formatScreenOperator, formatScreenRank, screenCriterionMetricLabel, screenMissingFieldsLabel, screenRankingFormulaLabel } from '@/lib/screener-results';
import { screenerCatalogHref, visibleCatalogKeys } from '@/lib/screener-catalog';
import { SCREENER_PRESETS, screenerPresetHref } from '@/lib/screener-presets';

import { deriveScreenRunState, normalizeScreenRunQuery, screenFormKey, type RawScreenRunQuery } from '@/lib/screener-run-state';
import { summarizeScreenDataDates } from '@/lib/screener-freshness';
import { companyDisplayName } from '@/lib/company-display';

export type ScreenersQuery = RawScreenRunQuery;

const operators: ScreenCriterion['operator'][] = ['>', '>=', '<', '<=', '==', '!='];

const RESULTS_PAGE_SIZE = 25;

/** Dirección del ranking en palabras («desc»/«asc» crudos del backend no
 *  le dicen nada); un valor desconocido se muestra crudo antes que «null». */
function rankingDirectionLabel(direction: string | null | undefined, t: TranslateFn): string {
  if (direction === 'desc') return t('screener.screens.desc');
  if (direction === 'asc') return t('screener.screens.asc');
  return direction?.trim() ?? '';
}

/** Selector de universo compartido: todo el motor o solo Seguimiento.
 *  El mismo campo en ejecutar (GET ?universo=), crear y editar (POST
 *  universe) para que el filtro no se pierda entre pantallas. */
function UniverseSelect({ name, id, defaultValue, t }: {
  name: string;
  id: string;
  defaultValue?: string;
  t: TranslateFn;
}) {
  return (
    <div>
      <label className="mb-1.5 block text-sm font-medium text-gray-200" htmlFor={id}>{t('screener.screens.universeLabel')}</label>
      <select className="min-h-11 w-full rounded-md border border-gray-700 bg-black px-3 text-base text-gray-200 sm:text-sm" id={id} name={name} defaultValue={defaultValue === 'watchlist' ? 'watchlist' : 'all'}>
        <option value="all">{t('screener.screens.universeAll')}</option>
        <option value="watchlist">{t('screener.screens.universeWatchlist')}</option>
      </select>
    </div>
  );
}

function Results({ result, page, pageHref, t, fmt }: { result: ScreenResult; page: number; pageHref: (target: number) => string; t: TranslateFn; fmt: Formatters }) {
  const { formatDate, formatNumber, formatPercent, na: NA } = fmt;
  const count = (value: number) => formatNumber(value, { maximumFractionDigits: 0 });
  // Porcentajes 0-100 y confianza ratio 0-1: fuera de rango o vacía es
  // N/D. Number('') === 0 pintaba «0 %» de confianza donde no había dato.
  const pct100 = (value: number) => Number.isFinite(value) && value >= 0 && value <= 100
    ? formatPercent(value, { fromRatio: false, digits: 0 }) : NA;
  const confidencePct = (value: string) => {
    const parsed = typeof value === 'string' && value.trim() ? Number(value) : Number.NaN;
    return Number.isFinite(parsed) && parsed >= 0 && parsed <= 1
      ? formatPercent(parsed, { digits: 0 }) : NA;
  };
  const score100 = (value: number) => Number.isFinite(value) && value >= 0 && value <= 100
    ? formatNumber(value, { maximumFractionDigits: 0 }) : NA;
  const newMatches = new Set(result.new_match_company_ids ?? []);
  const matchedRows = result.results.filter(row => row.matched);
  // Mezcla de fechas declarada de un vistazo: los criterios pueden evaluarse
  // con hechos de años distintos según la empresa (cada fila declara su
  // rango, pero sin resumen la mezcla no se veía).
  const dataDates = summarizeScreenDataDates(matchedRows);
  // Filas a las que les falta uno de los dos extremos declarados: con
  // cualquiera > 0 el rango visible no es completo aunque haya oldest y
  // latest conocidos, y se avisa en lugar de darlo por cerrado.
  const missingExtremes = dataDates.partial + dataDates.missingLatest;
  // Paginación (preferencia del usuario) en vez de una tabla sin fin: el
  // móvil nunca ve una página de 980 px con scroll oculto.
  const totalPages = Math.max(1, Math.ceil(matchedRows.length / RESULTS_PAGE_SIZE));
  const currentPage = Math.min(totalPages, Math.max(1, page));
  const pageRows = matchedRows.slice((currentPage - 1) * RESULTS_PAGE_SIZE, currentPage * RESULTS_PAGE_SIZE);
  // Exportar CSV con TODAS las filas coincidentes, no solo la pagina
  // visible (vivo A12: 425 resultados obligaban a paginar 17 paginas de
  // 25). Se construye en el servidor con los mismos formateadores que la
  // tabla, asi que el CSV dice lo mismo que la pantalla.
  const exportHeaders = [
      t('screener.screens.colCompany'),
      t('screener.screens.colMatch'),
      t('screener.screens.colRanking'),
      t('screener.screens.colProScore'),
      t('screener.screens.colCoverage'),
      t('screener.screens.colConfidence'),
      t('screener.screens.colLatest'),
      t('screener.screens.colOldest'),
      t('screener.screens.colMissing'),
  ];
  const exportRows = matchedRows.map((row) => [
      `${row.ticker} — ${row.name}`,
      row.criteria.map((criterion) => `${screenCriterionMetricLabel(criterion.left, fmt.locale)} ${formatScreenCriterionValue(criterion.left_value, criterion.left, fmt.locale, criterion.left_unit)} ${formatScreenOperator(criterion.operator)} ${formatScreenCriterionRight(criterion.right, criterion.left, fmt.locale)}${criterion.extraordinary ? ` · ${t('screener.extraordinaryValue')}` : ''}`).join(' | '),
      formatScreenRank(row.rank_value, result.ranking_formula, fmt.locale),
      row.pro_score?.score_0_100 == null ? NA : score100(row.pro_score.score_0_100),
      pct100(row.coverage_percent),
      confidencePct(row.confidence),
      row.latest_data_at ? formatDate(row.latest_data_at) : NA,
      // El CSV decía lo mismo que la pantalla salvo el dato más viejo: la
      // frescura exportada era solo la del criterio más reciente.
      row.oldest_data_at ? formatDate(row.oldest_data_at) : NA,
      row.missing_fields.length ? screenMissingFieldsLabel(row.missing_fields, fmt.locale) : NA,
  ]);
  return (
    <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
      <div className="mb-4 flex flex-col gap-3 md:flex-row md:items-start">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold text-gray-100">{t('screener.screens.resultsTitle')}</h2>
          <p className="text-sm font-medium tabular-nums text-gray-200">
            {result.match_count === 1 ? t('screener.screens.matchesOne', { count: count(1) }) : t('screener.screens.matchesMany', { count: count(result.match_count) })}{' '}
            {result.company_count === 1 ? t('screener.screens.inCompaniesOne', { count: count(1) }) : t('screener.screens.inCompaniesMany', { count: count(result.company_count) })}
            {result.universe === 'watchlist' ? ` · ${t('screener.screens.resultsUniverseWatchlist')}` : result.universe === 'all' ? ` · ${t('screener.screens.resultsUniverseEngine')}` : ''}
          </p>
          {dataDates.oldest && dataDates.latest ? (
            <p className="mt-1 text-sm text-gray-300">
              {t('screener.screens.dataDatesRange', { from: formatDate(dataDates.oldest), to: formatDate(dataDates.latest) })}
              {missingExtremes > 0 ? ` ${missingExtremes === 1 ? t('screener.screens.dataDatesIncompleteOne') : t('screener.screens.dataDatesIncompleteMany', { count: count(missingExtremes) })}` : ''}
              {dataDates.undated > 0 ? ` ${dataDates.undated === 1 ? t('screener.screens.dataDatesUndatedOne') : t('screener.screens.dataDatesUndated', { count: count(dataDates.undated) })}` : ''}
            </p>
          ) : dataDates.latest ? (
            <p className="mt-1 text-sm text-gray-300">
              {t('screener.screens.dataDatesLatestOnly', { date: formatDate(dataDates.latest) })}
              {dataDates.undated > 0 ? ` ${dataDates.undated === 1 ? t('screener.screens.dataDatesUndatedOne') : t('screener.screens.dataDatesUndated', { count: count(dataDates.undated) })}` : ''}
            </p>
          ) : dataDates.oldest ? (
            <p className="mt-1 text-sm text-gray-300">
              {t('screener.screens.dataDatesOldestOnly', { date: formatDate(dataDates.oldest) })}
              {dataDates.undated > 0 ? ` ${dataDates.undated === 1 ? t('screener.screens.dataDatesUndatedOne') : t('screener.screens.dataDatesUndated', { count: count(dataDates.undated) })}` : ''}
            </p>
          ) : dataDates.undated > 0 ? (
            <p className="mt-1 text-sm text-gray-300">{dataDates.undated === 1 ? t('screener.screens.dataDatesUndatedOne') : t('screener.screens.dataDatesUndated', { count: count(dataDates.undated) })}</p>
          ) : null}
        </div>
        {result.criteria.length === 1 ? <div className="md:ml-auto md:text-right"><SaveFilterForm label={t('screener.screens.saveThisFilter')} successMessage={t('screener.screens.savedOk')} values={{ name: `${screenCriterionMetricLabel(result.criteria[0].left, fmt.locale)} ${formatScreenOperator(result.criteria[0].operator)} ${formatScreenCriterionRight(result.criteria[0].right, result.criteria[0].left, fmt.locale)}`, left: result.criteria[0].left, operator: result.criteria[0].operator, right: result.criteria[0].right, rankingFormula: result.ranking_formula, rankingDirection: result.ranking_direction, universe: result.universe }} /><p className="mt-1 text-xs text-gray-500">{t('screener.screens.saveHelp')}</p></div> : null}{result.ranking_formula ? <Badge className="md:ml-2" variant="outline">{t('screener.rankingBadge', { formula: screenRankingFormulaLabel(result.ranking_formula, fmt.locale), direction: rankingDirectionLabel(result.ranking_direction, t) })}</Badge> : null}{matchedRows.length > 0 ? <div className="md:ml-auto"><ExportTableButtons title={t('screener.screens.resultsTitle')} headers={exportHeaders} rows={exportRows} filename="screener-results" labels={{ csv: t('screener.screens.exportCsv'), excel: t('screener.screens.exportExcel'), pdf: t('screener.screens.exportPdf') }} /></div> : null}
      </div>
      <p className="mb-3 max-w-prose text-sm text-gray-400">{t('screener.screens.scoreExplain')}</p>
      {matchedRows.length > 0 ? (
        <div className="mb-3">
          <EmptyLink href="/screener?tab=filtros">{t('screener.screens.noMatchesAction')}</EmptyLink>
        </div>
      ) : null}
      {result.metrics_without_data && result.metrics_without_data.length > 0 ? <p className="mb-3 rounded-md border border-gray-700 bg-gray-800/30 p-3 text-sm text-gray-300" role="alert">{t('screener.screens.noDataFor', { fields: screenMissingFieldsLabel(result.metrics_without_data, fmt.locale) })}</p> : null}
      {/*
        Misma <table> en el DOM en todos los viewports (accesibilidad): en <md
        cada fila es una tarjeta apilada con etiquetas por dato; desde md es
        tabla con scroll horizontal ANUNCIADO (OverflowScrollRegion).
      */}
      {pageRows.length === 0 ? (
        <EmptyState
          action={<EmptyLink href="/screener?tab=filtros">{t('screener.screens.noMatchesAction')}</EmptyLink>}
          description={t('screener.screens.noMatchesBody')}
          title={t('screener.screens.noMatchesTitle')}
        />
      ) : (
      <>
      <OverflowScrollRegion label={t('screener.screens.resultsTitle')}>
        <table className="w-full text-left text-sm xl:min-w-[980px]"><caption className="sr-only">{t('screener.screens.caption')}</caption><thead className="hidden text-xs uppercase text-gray-500 xl:table-header-group"><tr><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap" scope="col">{t('screener.screens.colCompany')}</th><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap" scope="col">{t('screener.screens.colMatch')}</th><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap text-right" scope="col">{t('screener.screens.colRanking')}</th><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap text-right" scope="col">{t('screener.screens.colProScore')}</th><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap text-right" scope="col">{t('screener.screens.colCoverage')}</th><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap text-right" scope="col">{t('screener.screens.colConfidence')}</th><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap" scope="col">{t('screener.screens.colLatest')}</th><th className="border-b border-gray-800 px-3 py-2 whitespace-nowrap" scope="col">{t('screener.screens.colMissing')}</th></tr></thead><tbody className="block space-y-3 xl:table-row-group xl:space-y-0">
        {pageRows.map((row) => <tr className="block rounded-xl border border-gray-800 bg-gray-900/40 p-4 max-xl:[content-visibility:auto] max-xl:[contain-intrinsic-size:auto_220px] xl:table-row xl:rounded-none xl:border-0 xl:border-b xl:border-gray-900 xl:bg-transparent xl:p-0" key={row.company_id}><th className="block py-1 text-left text-sm font-normal xl:table-cell xl:px-3 xl:py-3" scope="row"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colCompany')}</span><Link className="font-semibold text-teal-300 hover:text-teal-200" href={`/research/${row.ticker}`}>{row.ticker}</Link><div className="text-sm text-gray-400" title={companyDisplayName(row.name, row.ticker, fmt.locale)}>{companyDisplayName(row.name, row.ticker, fmt.locale)}</div></th><td className="block py-1 text-xs text-gray-300 xl:table-cell xl:px-3 xl:py-3"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colMatch')}</span><ul className="flex flex-col gap-1">{row.criteria.map((criterion, index) => <li key={index}><span className="font-medium text-teal-300">{screenCriterionMetricLabel(criterion.left, fmt.locale)} {formatScreenCriterionValue(criterion.left_value, criterion.left, fmt.locale, criterion.left_unit)}</span>{criterion.extraordinary ? <span className="text-gray-400"> · {t('screener.extraordinaryValue')}</span> : null} <span className="text-gray-500">{formatScreenOperator(criterion.operator)} {formatScreenCriterionRight(criterion.right, criterion.left, fmt.locale)}</span></li>)}</ul>{newMatches.has(row.company_id) ? <Badge className="mt-1">{t('screener.newMatch')}</Badge> : null}</td><td className="block py-1 text-gray-300 xl:table-cell xl:px-3 xl:py-3 xl:text-right"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colRanking')}</span>{formatScreenRank(row.rank_value, result.ranking_formula, fmt.locale)}</td><td className="block py-1 text-gray-300 xl:table-cell xl:px-3 xl:py-3 xl:text-right"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colProScore')}</span>{row.pro_score?.score_0_100 == null ? NA : <><span className="font-semibold text-gray-100">{score100(row.pro_score.score_0_100)}</span><span className="block text-sm text-gray-500">{t('screener.screens.proScoreCriteria', { scored: count(row.pro_score.scored_criteria), total: count(row.pro_score.total_criteria) })}</span></>}</td><td className="block py-1 text-gray-300 xl:table-cell xl:px-3 xl:py-3 xl:text-right"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colCoverage')}</span>{pct100(row.coverage_percent)}</td><td className="block py-1 text-gray-300 xl:table-cell xl:px-3 xl:py-3 xl:text-right"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colConfidence')}</span>{confidencePct(row.confidence)}</td><td className="block py-1 text-gray-500 xl:table-cell xl:px-3 xl:py-3"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colLatest')}</span>{row.latest_data_at ? formatDate(row.latest_data_at) : NA}{row.oldest_data_at && row.oldest_data_at !== row.latest_data_at ? <span className="block text-xs text-gray-500">{t('screener.screens.oldestFrom', { date: formatDate(row.oldest_data_at) })}</span> : null}</td><td className="block py-1 text-gray-400 xl:table-cell xl:px-3 xl:py-3"><span className="mb-0.5 block text-xs uppercase text-gray-500 xl:hidden">{t('screener.screens.colMissing')}</span>{row.missing_fields.length ? screenMissingFieldsLabel(row.missing_fields, fmt.locale) : NA}</td></tr>)}
      </tbody></table>
      </OverflowScrollRegion>
      {totalPages > 1 ? (
        <nav aria-label={t('screener.screens.pagingAria')} className="mt-4 flex items-center gap-2 text-sm text-gray-400">
          {currentPage > 1 ? <Link className="inline-flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-300 hover:bg-gray-800" href={pageHref(currentPage - 1)}>{t('screener.screens.prev')}</Link> : null}
          <span>{t('screener.screens.pageOf', { page: count(currentPage), total: count(totalPages) })}</span>
          {currentPage < totalPages ? <Link className="inline-flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-300 hover:bg-gray-800" href={pageHref(currentPage + 1)}>{t('screener.screens.next')}</Link> : null}
        </nav>
      ) : null}
      <p className="mt-3 text-xs text-gray-500">{t('screener.screens.onlyMatches', { count: count(Math.max(0, result.company_count - result.match_count)) })}</p>
      </>
      )}
    </section>
  );
}


type ScreenRun =
  | { kind: 'completed'; result: ScreenResult | null }
  | { kind: 'offline' }
  | { kind: 'error'; error: unknown };

type WorkspacePromise = Promise<CustomMetric[]>;

function startScreenRun(probe: WorkspacePromise, input: Parameters<typeof runAdHocScreen>[0]): Promise<ScreenRun> {
  const execution = runAdHocScreen(input).then<ScreenRun, ScreenRun>(
    (result) => ({ kind: 'completed', result }),
    (error: unknown) => isBackendUnavailableError(error) ? { kind: 'offline' } : { kind: 'error', error },
  );
  // Solo una caída del backend puede adelantar la respuesta de la ejecución.
  // Un fallo de permisos o validación del workspace no es un error del filtro.
  const workspaceOffline = new Promise<ScreenRun>((resolve) => {
    void probe.then(undefined, (error: unknown) => {
      if (isBackendUnavailableError(error)) resolve({ kind: 'offline' });
    });
  });
  return Promise.race([execution, workspaceOffline]);
}

async function ResultsSection({ run, requestedPage, resultsPageHref }: {
  run: Promise<ScreenRun>;
  requestedPage: number;
  resultsPageHref: (target: number) => string;
}) {
  const [t, fmt, outcome] = await Promise.all([getT(), getFormat(), run]);
  if (outcome.kind === 'offline') {
    return <BackendOffline scopedRetry as="section" feature={t('screener.screens.runFeature')} retryHref={resultsPageHref(requestedPage)} />;
  }
  const result = outcome.kind === 'completed' ? outcome.result : null;
  let screenError: string | null = null;
  if (outcome.kind === 'error') {
    const { error } = outcome;
    screenError = (await backendMessageForRequest(getErrorMessage(error))) || t('screener.screens.formulaInvalid');
  }

  return (
    <>
      {screenError ? (
        <DegradedState
          description={screenError}
          retryLabel={t('common.actions.retry')}
          title={t('screener.screens.runFailed')}
        />
      ) : null}
      {result ? <Results page={requestedPage} pageHref={resultsPageHref} result={result} t={t} fmt={fmt} /> : null}
    </>
  );
}

async function SavedScreensSection({ savedPromise, retryHref }: {
  savedPromise: Promise<SavedScreen[]>;
  retryHref: string;
}) {
  const t = await getT();
  const { formatDate, formatNumber } = await getFormat();
  let screens: SavedScreen[];
  try {
    screens = await savedPromise;
  } catch (error) {
    if (!isBackendUnavailableError(error)) {
      // Igual que el constructor: un fallo que NO es backend caído degrada
      // en su sitio, con reintento, en vez de sustituir la página entera.
      return (
        <DegradedState
          description={t('ui.sectionError.generic')}
          retryLabel={t('common.actions.retry')}
          title={t('screener.screens.savedLoadFailed')}
        />
      );
    }
    return <BackendOffline scopedRetry as="section" feature={t('screener.screens.savedTitle')} retryHref={retryHref} />;
  }
  return (
    <div className="mt-4 grid gap-3">{screens.map((screen) => <article className="rounded-lg border border-gray-800 bg-black/30 p-4" key={screen.id}><div className="flex items-start gap-3"><div><h3 className="font-semibold text-gray-200">{screen.name}</h3>{screen.new_matches_today > 0 ? <Badge className="mt-1">{screen.new_matches_today === 1 ? t('screener.screens.newMatchesTodayOne', { count: formatNumber(1, { maximumFractionDigits: 0 }) }) : t('screener.screens.newMatchesTodayMany', { count: formatNumber(screen.new_matches_today, { maximumFractionDigits: 0 }) })}</Badge> : null}{screen.universe === 'watchlist' ? <Badge className="mt-1" variant="outline">{t('screener.screens.universeWatchlist')}</Badge> : null}<p className="mt-1 text-xs text-gray-500">{screen.criteria.length === 1 ? t('screener.screens.criteriaOne', { count: formatNumber(1, { maximumFractionDigits: 0 }) }) : t('screener.screens.criteriaMany', { count: formatNumber(screen.criteria.length, { maximumFractionDigits: 0 }) })} · {screen.alerts_enabled ? t('screener.screens.alertsOn') : t('screener.screens.alertsOff')} · {t('screener.screens.lastRun', { date: formatDate(screen.last_run_at, { day: 'numeric', month: 'short', year: 'numeric' }, t('screener.screens.notRun')) })}</p></div><Button asChild className="ml-auto" size="sm"><Link href={`/screeners/${screen.id}`}><Play aria-hidden="true" className="h-4 w-4" />{t('screener.screens.run')}</Link></Button></div>{screen.description ? <p className="mt-3 text-sm text-gray-400">{screen.description}</p> : null}
        <details className="mt-3"><summary className="flex min-h-11 cursor-pointer items-center py-2 text-sm text-teal-300">{t('screener.screens.editOrDelete')}</summary>
          <MutationForm aria-label={t('screener.screens.updateFormAria', { name: screen.name })} action={updateSavedScreenResult} className="mt-3 grid gap-3" showSuccessInline>
            <input type="hidden" name="screen_id" value={screen.id} />
            <label className="text-sm">{t('screener.screens.name')}<Input className="min-h-11" name="name" defaultValue={screen.name} required /></label>
            <label className="text-sm">{t('screener.screens.description')}<Input className="min-h-11" name="description" defaultValue={screen.description} /></label>
            {/* Editar usa el mismo constructor visual que crear: antes era un
                textarea con el JSON de criterios en crudo (A15 H3), ilegible
                y fácil de romper con una coma. Se renderizan al menos 3
                huecos y tantos como criterios tenga el filtro, para que un
                filtro con más de 3 no pierda ninguno al guardar. */}
            <div className="grid gap-4">{Array.from({ length: Math.max(3, screen.criteria.length) }, (_, index) => {
              const criterion = screen.criteria[index];
              return <CriterionFields initialLeft={criterion?.left ?? ''} initialOperator={criterion?.operator ?? '>='} initialRight={criterion?.right ?? ''} key={index} number={index + 1} required={index === 0} suffix={index === 0 ? '' : `_${index + 1}`} />;
            })}</div>
            <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(150px,190px)]"><FormulaField initial={screen.ranking_formula ?? ''} name="ranking_formula" title={t('screener.screens.rankMetric')} /><div><label className="mb-1.5 block text-sm font-medium text-gray-200" htmlFor={`saved-order-${screen.id}`}>{t('screener.screens.orderDirection')}</label><select className="min-h-11 w-full rounded-md border border-gray-700 bg-black px-3 text-base text-gray-200 sm:text-sm" id={`saved-order-${screen.id}`} name="ranking_direction" defaultValue={screen.ranking_direction}><option value="desc">{t('screener.screens.desc')}</option><option value="asc">{t('screener.screens.asc')}</option></select></div></div>
            <UniverseSelect name="universe" id={`saved-universe-${screen.id}`} defaultValue={screen.universe} t={t} />
            <label className="flex min-h-11 items-center gap-2 text-sm"><input className="size-5" type="checkbox" name="alerts_enabled" defaultChecked={screen.alerts_enabled} /> {t('screener.screens.notify')}</label>
            <Button type="submit" variant="outline">{t('screener.screens.saveChanges')}</Button>
          </MutationForm>
          <MutationForm aria-label={t('screener.screens.deleteFormAria', { name: screen.name })} action={deleteSavedScreen} className="mt-5 grid gap-3" showSuccessInline>
            <input type="hidden" name="screen_id" value={screen.id} />
            <label className="flex min-h-11 items-center gap-2 text-sm text-gray-400"><input className="size-5" type="checkbox" name="confirm" required /> {t('screener.screens.deleteConfirm')}</label>
            <Button type="submit" variant="outline">{t('screener.screens.deleteFilter')}</Button>
          </MutationForm>
        </details></article>)}{!screens.length ? (
          <EmptyState
            action={<EmptyLink href="#crear-filtro">{t('screener.screens.noSavedCta')}</EmptyLink>}
            description={t('screener.screens.noSavedBody')}
            title={t('screener.screens.noSavedTitle')}
          />
        ) : null}</div>
  );
}

async function WorkspaceSections({ query, operator, incompleteRun, metricsPromise, run, retryHref }: {
  query: { left?: string; operator?: string; right?: string; ranking?: string; direction?: string; universo?: string };
  operator: ScreenCriterion['operator'];
  incompleteRun: boolean;
  metricsPromise: WorkspacePromise;
  run: Promise<ScreenRun> | null;
  retryHref: string;
}) {
  const coveragePromise = getScreenerMetricCoverage();
  let metrics: CustomMetric[];
  try {
    metrics = await metricsPromise;
  } catch (error) {
    if (!isBackendUnavailableError(error)) {
      // Un fallo que NO es backend caído (p. ej. 4xx o respuesta inválida)
      // antes se relanzaba: el boundary de la ruta sustituía la página
      // entera y el esqueleto del constructor quedaba como único resto
      // visible mientras debajo ya se veía el error del motor (auditoría 6,
      // hallazgo 7). La sección degrada en su sitio, con reintento.
      const t = await getT();
      return (
        <DegradedState
          description={t('ui.sectionError.generic')}
          retryLabel={t('common.actions.retry')}
          title={t('screener.screens.builderLoadFailed')}
        />
      );
    }
    // Solo omitimos este aviso si sabemos que resultados ya muestra el suyo.
    if (run && (await run).kind === 'offline') return null;
    const t = await getT();
    return <BackendOffline scopedRetry as="section" feature={t('screener.screens.builderFeature')} retryHref={retryHref} />;
  }
  // Métricas con datos para sugerir en los datalist; null (engine caído o sin
  // endpoint) mantiene la lista estática completa.
  const metricCoverage = await coveragePromise;
  const t = await getT();
  const { locale } = await getFormat();
  const catalogKeys = visibleCatalogKeys(metricCoverage);
  return (
    <>
   <section className="rounded-xl border border-gray-800 bg-surface-1 p-5">
        <div className="mb-4 flex items-center gap-2"><Filter aria-hidden="true" className="h-5 w-5 text-teal-300" /><h2 className="font-semibold text-gray-100">{t('screener.screens.adhocTitle')}</h2></div>
        {incompleteRun ? (
          <p role="alert" className="mb-4 rounded-lg border border-gray-700 bg-gray-800/40 p-3 text-sm text-gray-300">
            {t('screener.screens.incomplete')}
          </p>
        ) : null}
        <form key={screenFormKey({ ...query, operator })} aria-label={t('screener.screens.adhocFormAria')} className="space-y-4" method="get">
          <input type="hidden" name="tab" value="filtros" />
          <CriterionFields availableMetrics={metricCoverage ?? undefined} customMetrics={metrics} initialLeft={query.left ?? ''} initialOperator={operator} initialRight={query.right ?? ''} required />
          <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(180px,240px)_auto] md:items-end"><RankingFields availableMetrics={metricCoverage ?? undefined} customMetrics={metrics} initialDirection={query.direction} initialFormula={query.ranking} /><UniverseSelect name="universo" id="adhoc-universe" defaultValue={query.universo} t={t} /><SubmitButton /></div>
        </form>
      </section>

      {catalogKeys.length > 0 ? (
        <section aria-labelledby="screener-catalog-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5">
          <h2 id="screener-catalog-title" className="flex items-center gap-1 text-lg font-semibold text-gray-100">{t('screener.screens.catalog.title', { count: catalogKeys.length })}<InfoTip label={t('screener.screens.catalog.title', { count: catalogKeys.length })}><p>{t('screener.screens.catalog.subtitle')}</p></InfoTip></h2>
          <ul className="scroll-affordance-x mt-3 flex flex-nowrap gap-2 overflow-x-auto pb-1 sm:flex-wrap sm:overflow-visible sm:pb-0">
            {catalogKeys.map((key) => (
              <li className="shrink-0" key={key}><Link className="inline-flex min-h-11 items-center rounded-full border border-gray-700 px-4 text-sm text-gray-200 hover:border-teal-300/50 hover:text-teal-100" href={screenerCatalogHref(key)}>{screenCriterionMetricLabel(key, locale)}</Link></li>
            ))}
          </ul>
        </section>
      ) : null}

      {/* Los dos formularios de creación son configuración, no consulta: van
          plegados para que no compitan con los resultados ni con la lista. */}
      <details className="scroll-mt-24 rounded-xl border border-gray-800 bg-surface-1 p-5" id="crear-filtro">
        <summary className="flex min-h-[44px] cursor-pointer list-none items-center gap-2 font-semibold text-gray-100"><Save aria-hidden="true" className="h-5 w-5 text-teal-300" />{t('screener.screens.builder')}<ChevronDown aria-hidden="true" className="ml-auto h-4 w-4 text-gray-500" /></summary>
        <div className="mt-4">
          <MutationForm aria-label={t('screener.screens.createFormAria')} action={createSavedScreenResult} resetOnSuccess successMessage={t('screener.screens.savedOk')}>
            <div className="grid gap-3 sm:grid-cols-2">
              <div><label className="mb-1.5 block text-sm font-medium text-gray-200" htmlFor="screen-name">{t('screener.screens.filterName')}</label><Input className="min-h-11" id="screen-name" name="name" placeholder={t('screener.screens.namePlaceholder')} required /></div>
              <div><label className="mb-1.5 block text-sm font-medium text-gray-200" htmlFor="screen-desc">{t('screener.screens.lookingFor')}</label><Input className="min-h-11" id="screen-desc" name="description" placeholder={t('screener.screens.descPlaceholder')} /></div>
            </div>
            <div className="mt-4 space-y-4">{([['', true], ['_2', false], ['_3', false]] as const).map(([suffix, required], index) => <CriterionFields availableMetrics={metricCoverage ?? undefined} customMetrics={metrics} key={suffix || 'one'} number={index + 1} required={required} suffix={suffix} />)}</div>
            <div className="mt-4 grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(150px,190px)]"><FormulaField availableMetrics={metricCoverage ?? undefined} customMetrics={metrics} name="ranking_formula" title={t('screener.screens.rankMetric')} /><div><label className="mb-1.5 block text-sm font-medium text-gray-200" htmlFor="saved-order">{t('screener.screens.orderDirection')}</label><select className="min-h-11 w-full rounded-md border border-gray-700 bg-black px-3 text-base text-gray-200 sm:text-sm" id="saved-order" name="ranking_direction" defaultValue="desc"><option value="desc">{t('screener.screens.desc')}</option><option value="asc">{t('screener.screens.asc')}</option></select></div></div>
            <div className="mt-4"><UniverseSelect name="universe" id="screen-universe" t={t} /></div>
            <label className="mt-4 flex items-center gap-2 text-sm text-gray-300"><input name="alerts_enabled" type="checkbox" />{t('screener.screens.notify')}</label>
            <Button className="mt-4" type="submit"><Save aria-hidden="true" className="h-4 w-4" />{t('screener.screens.saveFilter')}</Button>
          </MutationForm>
        </div>
      </details>

      <details className="rounded-xl border border-gray-800 bg-surface-1 p-5">
        <summary className="flex min-h-[44px] cursor-pointer list-none items-center gap-2 font-semibold text-gray-100"><Calculator aria-hidden="true" className="h-5 w-5 text-teal-300" />{t('screener.screens.customMetric')}<ChevronDown aria-hidden="true" className="ml-auto h-4 w-4 text-gray-500" /></summary>
        <div className="mt-4">
          <MutationForm aria-label={t('screener.screens.metricFormAria')} action={createCustomMetricResult} resetOnSuccess successMessage={t('screener.screens.metricSaved')}>
            <CustomMetricFields availableMetrics={metricCoverage ?? undefined} customMetrics={metrics} />
            <Button className="mt-4" type="submit">{t('screener.screens.saveMetric')}</Button>
          </MutationForm>
        </div>
      </details>

      <section className="rounded-xl border border-gray-800 bg-surface-1 p-5"><h2 className="font-semibold text-gray-100">{t('screener.screens.activeMetrics')}</h2><div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-3">{metrics.map((metric) => <article className="rounded-lg border border-gray-800 bg-black/30 p-4" key={metric.id}><div className="flex items-center justify-between gap-3"><span className="font-semibold text-gray-200">{metric.name}</span><Badge variant="outline">v{metric.version}</Badge></div><code className="mt-3 block text-sm text-teal-300">{metric.metric_key} = {metric.formula}</code><p className="mt-2 text-xs text-gray-500">{metric.unit} · {metric.description || t('screener.screens.noDescription')}</p></article>)}{!metrics.length ? <p className="text-sm text-gray-500">{t('screener.screens.noMetrics')}</p> : null}</div></section>
    </>
  );
}


export async function ScreenersWorkspace({ searchParams }: { searchParams: Promise<ScreenersQuery> }) {
  const { query, duplicateFilter } = normalizeScreenRunQuery(await searchParams);
  const t = await getT();
  // Página de resultados (?pagina=N); los enlaces conservan el filtro intacto.
  const parsedPage = Number(query.pagina);
  const requestedPage = Number.isInteger(parsedPage) && parsedPage >= 1 ? Math.floor(parsedPage) : 1;
  const resultsPageHref = (target: number) => {
    const params = new URLSearchParams();
    for (const key of ['left', 'operator', 'right', 'ranking', 'direction', 'universo'] as const) {
      const value = query[key];
      if (value) params.set(key, value);
    }
    if (target > 1) params.set('pagina', String(target));
    const qs = params.toString();
    return qs ? `/screener?tab=filtros&${qs}` : '/screener?tab=filtros';
  };
  const operator = operators.includes(query.operator as ScreenCriterion['operator']) ? query.operator as ScreenCriterion['operator'] : '>=';
  const { attemptedRun, incompleteRun, isPrefill } = deriveScreenRunState(query);
  const blockedRun = duplicateFilter || incompleteRun;
  const filterKey = screenFormKey({ ...query, operator });
  // Lecturas separadas por sección, en streaming: el constructor y la lista
  // de guardados resuelven (o declaran vacío/error) cada una por su cuenta;
  // antes compartían una sola lectura y un motor lento dejaba TODAS las
  // secciones inferiores en esqueleto (vivo A11, «Mis filtros»). Los
  // resultados usan la lectura de métricas como sonda de desconexión (si el
  // backend está caído, el error sale sin esperar a la corrida).
  // Sin dueño si la página termina antes: el rechazo no queda sin manejar.
  const metricsPromise = getScreenerMetrics();
  metricsPromise.catch(() => undefined);
  const savedPromise = getSavedScreens();
  savedPromise.catch(() => undefined);
  const run = attemptedRun && !blockedRun ? startScreenRun(metricsPromise, {
    left: query.left ?? '',
    operator,
    right: query.right ?? '',
    rankingFormula: query.ranking,
    rankingDirection: query.direction === 'asc' ? 'asc' : 'desc',
    universe: query.universo === 'watchlist' ? 'watchlist' : 'all',
  }) : null;

  // La cabecera y el layout pintan en el primer chunk; los datos del backend
  // llegan por streaming dentro de sus <Suspense> (antes el primer byte
  // útil esperaba a workspace + cobertura: LCP medido 15,5 s en prod).
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6 pb-28">
      {/* Ejecutar un filtro es explorar, no gestionar guardados: con un
          filtro en la URL la pestaña activa se queda en «Explorar»
          Sin filtro, la deduce la ruta. */}
      <ScreenerTabs active={attemptedRun || isPrefill || duplicateFilter ? 'explorar' : 'filtros'} />
      <header className="border-b border-gray-800 pb-5"><p className="text-sm font-semibold uppercase text-teal-300">{t('screener.screens.eyebrow')}</p><h1 className="mt-1 text-3xl font-bold text-gray-100">{t('nav.screeners')}</h1></header>

      <section aria-labelledby="screener-presets-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5">
        <h2 id="screener-presets-title" className="text-lg font-semibold text-gray-100">{t('screener.screens.presets.title')}</h2>
        <p className="mt-1 text-sm text-gray-400">{t('screener.screens.presets.subtitle')}</p>
        <ul className="scroll-affordance-x mt-3 flex flex-nowrap gap-2 overflow-x-auto pb-1 sm:flex-wrap sm:overflow-visible sm:pb-0">
          {SCREENER_PRESETS.map((preset) => (
            <li className="shrink-0" key={preset.key}>
              <Link
                className="inline-flex min-h-11 items-center rounded-full border border-teal-400/25 bg-teal-400/5 px-4 text-sm text-teal-200 hover:border-teal-300/50 hover:text-teal-100"
                href={screenerPresetHref(preset)}
              >
                {t(preset.labelKey)}
              </Link>
            </li>
          ))}
        </ul>
      </section>

      {/*
        Orden por lo que el usuario viene a ver: primero los resultados, luego
        el formulario que los produce. Antes los dos formularios de creación
        (ad-hoc y métrica) ocupaban la pantalla antes de cualquier resultado.
        Los presets ya no llevan su propio «Guardar este filtro» (la fila
        ocupaba 3 líneas): queda un único botón junto a los resultados, en
        <Results>, cuando el resultado es de un criterio.
      */}
      <BackendOfflineRetryScope>
      {/*
        La lista de guardados va en su propio <Suspense> con su propia
        lectura: el <section id="filtros-guardados"> existe desde el primer
        pintado, así el salto de la pestaña «Mis filtros» aterriza aunque el
        motor tarde; la lista resuelve sola (o declara vacío/error con
        reintento a los 15 s) sin esperar al constructor ni a las métricas.
        Antes la sección entera vivía dentro del Suspense del workspace y
        el ancla no existía hasta resolver (vivo A11: esqueleto sin fin y
        ninguna lista ni mensaje de vacío).
      */}
      <section className="scroll-mt-24 rounded-xl border border-gray-800 bg-surface-1 p-5" id="filtros-guardados">
        <h2 className="flex items-center gap-1 font-semibold text-gray-100">{t('screener.screens.savedTitle')}<InfoTip label={t('screener.screens.savedTitle')}><p>{t('screener.screens.newMatchesHelp')}</p></InfoTip></h2>
        <Suspense
          fallback={
            <TimedFallback
              description={t('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
              retryLabel={t('common.actions.retry')}
              skeleton={<SavedScreensSkeleton />}
              title={t('ui.system.timedOutTitle')}
            />
          }
        >
          <SavedScreensSection retryHref={resultsPageHref(requestedPage)} savedPromise={savedPromise} />
        </Suspense>
      </section>

      {run ? (
        <Suspense
          key={filterKey}
          fallback={
            <TimedFallback
              description={t('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
              retryLabel={t('common.actions.retry')}
              skeleton={<ResultsSectionSkeleton />}
              title={t('ui.system.timedOutTitle')}
            />
          }
        >
          <ResultsSection requestedPage={requestedPage} resultsPageHref={resultsPageHref} run={run} />
        </Suspense>
      ) : null}
      <Suspense
        fallback={
          <TimedFallback
            description={t('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
            retryLabel={t('common.actions.retry')}
            skeleton={<ScreenersBodySkeleton />}
            title={t('ui.system.timedOutTitle')}
          />
        }
      >
        <WorkspaceSections incompleteRun={blockedRun} metricsPromise={metricsPromise} operator={operator} query={query} retryHref={resultsPageHref(requestedPage)} run={run} />
      </Suspense>
      </BackendOfflineRetryScope>
    </main>
  );
}

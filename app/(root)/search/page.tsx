import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import { InfoTip } from '@/components/ui/info-tip';
import type { Metadata } from 'next';
import Link from 'next/link';
import { BookOpen, Filter, Search as SearchIcon } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ProvenanceLine } from '@/components/ui/data-state';
import { EmptyState } from '@/components/ui/empty-state';
import { BeginnerNote } from '@/components/ui/experience-mode';
import { Input } from '@/components/ui/input';
import BackendOffline from '@/components/system/BackendOffline';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { searchResearchLibrary } from '@/lib/actions/research-tools.actions';
import { groupSearchResultsByDocument } from '@/lib/knowledge/library-search';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { formatNumber, formatPercent } from '@/lib/format';
import { entityTypeDisplay, evidenceStatusDisplay, sourceDisplay, sourceTierDisplay } from '@/lib/research/source-display';
import { getLocale, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('search.title', 'search.metadataDescription');
}

type PageProps = {
  searchParams: Promise<{
    q?: string;
    ticker?: string;
    entity_types?: string;
    source_types?: string;
    statuses?: string;
    collection_id?: string;
    date_from?: string;
    date_to?: string;
    vector?: string;
  }>;
};

export default async function UniversalSearchPage({ searchParams }: PageProps) {
  const [t, locale] = await Promise.all([getT(), getLocale()]);
  const query = await searchParams;
  const searched = Boolean(query.q?.trim());
  const hasActiveFilters = [
    query.ticker,
    query.entity_types,
    query.source_types,
    query.statuses,
    query.collection_id,
    query.date_from,
    query.date_to,
  ].some((v) => Boolean(v?.trim()));
  // El botón «Reintentar» de BackendOffline vuelve a la MISMA consulta: sin
  // estos parámetros el usuario perdería los filtros al reintentar.
  const currentParams = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value) currentParams.set(key, value);
  }
  const currentHref = currentParams.toString() ? `/search?${currentParams.toString()}` : '/search';

  // Sin consulta no hay llamada al backend (searchResearchLibrary cortocircuita)
  // y no puede haber estado de error: la pantalla es el formulario y la ayuda.
  let response: Awaited<ReturnType<typeof searchResearchLibrary>> | null = null;
  if (searched) {
    try {
      response = await searchResearchLibrary({
        query: query.q ?? '',
        ticker: query.ticker,
        entityTypes: query.entity_types,
        sourceTypes: query.source_types,
        statuses: query.statuses,
        collectionId: Number(query.collection_id) || undefined,
        dateFrom: query.date_from,
        dateTo: query.date_to,
        includeVector: query.vector !== 'false',
      });
    } catch (error) {
      // Antes el error subía al ErrorBoundary global: el usuario veía «Se
      // produjo un error inesperado» y no podía saber si había escrito mal la
      // consulta o el motor estaba apagado. Cualquier fallo de la búsqueda
      // (backend caído O error de la consulta) pinta el estado local
      // accionable, no un crash de página: el detalle queda en los logs.
      if (!isBackendUnavailableError(error)) {
        console.error('[search] universal search request failed', error);
      }
      return <BackendOffline feature={t('search.title')} retryHref={currentHref} />;
    }
  }

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip">
      <header className="flex flex-col gap-4 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <p className="text-sm font-semibold uppercase text-teal-300">{t('search.kicker')}</p>
          <h1 className="mt-1 flex items-center gap-1 text-3xl font-bold text-gray-100">{t('search.title')}<InfoTip label={t('search.title')}><p>{t('search.subtitle')}</p></InfoTip></h1>
        </div>
        <Button asChild className="h-11 w-full sm:w-auto" variant="outline"><Link href="/knowledge"><BookOpen aria-hidden="true" className="h-4 w-4" />{t('search.libraryLink')}</Link></Button>
      </header>

      {/* Sin autoFocus: en móvil abría el teclado al llegar (p. ej. desde la
          fila de biblioteca de la paleta, ya con consulta) y tapaba los
          resultados que el usuario venía a ver. Tocar el campo es un gesto. */}
      <form className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5" method="get" role="search" aria-label={t('search.title')}>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400 flex-1"><span>{t('search.queryLabel')}</span><Input className="h-11 w-full text-base" defaultValue={query.q} name="q" placeholder={t('search.queryPlaceholder')} required /></label>
          <Button className="h-11 w-full shrink-0 sm:w-auto" type="submit"><SearchIcon aria-hidden="true" className="h-4 w-4" />{t('search.submitSearch')}</Button>
        </div>
        <details className="mt-4">
          <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 text-sm font-semibold text-gray-400"><Filter aria-hidden="true" className="h-4 w-4" />{t('search.advancedFilters')}</summary>
          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.tickerLabel')}</span><TickerSearchInput className="h-11 w-full" defaultValue={query.ticker} name="ticker" placeholder={t('search.tickerLabel')} /></label>
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.entityTypesLabel')}</span><Input className="h-11 w-full" defaultValue={query.entity_types} name="entity_types" placeholder={t('search.entityTypesPlaceholder')} /></label>
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.sourceTypesLabel')}</span><Input className="h-11 w-full" defaultValue={query.source_types} name="source_types" placeholder={t('search.sourceTypesPlaceholder')} /></label>
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.statusesLabel')}</span><Input className="h-11 w-full" defaultValue={query.statuses} name="statuses" placeholder={t('search.statusesPlaceholder')} /></label>
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.collectionIdLabel')}</span><Input className="h-11 w-full" defaultValue={query.collection_id} min="1" name="collection_id" placeholder={t('search.collectionIdLabel')} type="number" inputMode="numeric" /></label>
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.dateFrom')}</span><Input aria-label={t('search.dateFrom')} className="h-11 w-full" defaultValue={query.date_from} name="date_from" type="date" /></label>
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.dateTo')}</span><Input aria-label={t('search.dateTo')} className="h-11 w-full" defaultValue={query.date_to} name="date_to" type="date" /></label>
            <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('search.searchTypeLabel')}</span><select aria-label={t('search.searchTypeLabel')} className="h-11 w-full rounded-md border border-gray-800 bg-black px-3 text-base text-gray-200 md:text-sm" defaultValue={query.vector ?? 'true'} name="vector"><option value="true">{t('search.searchTypeHybrid')}</option><option value="false">{t('search.searchTypeLexical')}</option></select></label>
          </div>
        </details>
      </form>

      {response ? (
        // Un 200 con forma inesperada no puede volver a llevarse la página
        // entera (ref 760826059): el fallo de pintado se queda en la sección
        // de resultados con el mismo estado local accionable.
        <ErrorBoundary fallback={<BackendOffline as="section" feature={t('search.title')} retryHref={currentHref} />}>
        <section className="grid min-w-0 grid-cols-1 gap-4">
          <div className="flex min-w-0 flex-col gap-3 rounded-xl border border-gray-800 bg-surface-1 p-4 md:flex-row md:items-center">
            <div><div className="text-sm font-semibold text-gray-100">{t('search.resultsFor', { count: formatNumber(response.total, { maximumFractionDigits: 0 }, undefined, locale), query: response.query })}</div><div className="mt-1 text-xs text-gray-500">{t('search.rankingNote')}</div></div>
            {/* F322: los pares crudos de `retrieval` son diagnóstico interno
                del motor (fusiones, umbrales): visibles bajo demanda, no como
                badges primarios que parecen estado de la app. */}
            <details className="md:ml-auto">
              <summary className="min-h-11 cursor-pointer py-2 text-xs font-medium text-gray-400 hover:text-gray-200 sm:min-h-10">{t('search.techDetailsSearch')}</summary>
              <div className="mt-2 flex flex-wrap gap-2">
                {Object.entries(response.retrieval).filter(([, value]) => typeof value === 'string').map(([key, value]) => <Badge key={key} variant="outline">{key}: {String(value)}</Badge>)}
              </div>
            </details>
          </div>

          {response.results.length ? (
            <BeginnerNote>{t('ui.dataState.provenanceHint')}</BeginnerNote>
          ) : null}
          {groupSearchResultsByDocument(response.results).map((group) => (
            <section aria-label={t('search.resultsFor', { count: formatNumber(group.results.length, { maximumFractionDigits: 0 }, undefined, locale), query: group.title })} className="grid min-w-0 grid-cols-1 gap-4" key={group.key}>
              <h2 className="text-lg font-semibold text-gray-100">{t('search.resultsFor', { count: formatNumber(group.results.length, { maximumFractionDigits: 0 }, undefined, locale), query: group.title })}</h2>
              {group.results.map((result, index) => (
            <article className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 break-words sm:p-5" key={`${result.entity_type}-${result.entity_id}`}>
              <div className="flex flex-col gap-3 md:flex-row md:items-start">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-teal-950 text-sm font-semibold text-teal-300">{index + 1}</div>
                <div className="min-w-0 flex-1">
                  {/* F2: los ids internos del motor (document_chunk, tier_1_regulatory,
                      active) se etiquetan en es-ES; el localizador «entidad:id» y la
                      puntuación del reranker son diagnóstico y van plegados. */}
                  <div className="flex flex-wrap items-center gap-2"><Badge>{entityTypeDisplay(result.entity_type, t)}</Badge>{result.ticker ? <Badge variant="outline">{result.ticker}</Badge> : null}<Badge variant="outline">{sourceTierDisplay(result.source_tier, t)}</Badge><Badge variant="outline">{evidenceStatusDisplay(result.status, t)}</Badge></div>
                  <h2 className="mt-3 break-words text-lg font-semibold text-gray-100">{result.title}</h2>
                  <p className="mt-2 line-clamp-5 whitespace-pre-wrap text-sm leading-6 text-gray-300">{result.text}</p>
                  {/* Procedencia y antigüedad juntas: fuente, fecha exacta y
                      edad del documento. Un documento histórico no caduca
                      por edad (Infinity): se declara su antigüedad sin
                      marcarlo como dato viejo. */}
                  <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-1">
                    <ProvenanceLine locale={locale} asOf={result.as_of} source={result.collection ?? sourceDisplay(result.source_type, t)} staleAfterMs={Number.POSITIVE_INFINITY} />
                    <span className="text-xs text-gray-500">{t('search.confidence', { value: formatPercent(result.source_trust, { digits: 0 }, undefined, locale) })}</span>
                  </div>
                  {result.ticker ? <Link className="mt-2 inline-flex min-h-11 items-center text-sm font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200" href={`/research/${encodeURIComponent(result.ticker)}`}>{t('search.viewCompany', { ticker: result.ticker })}</Link> : null}
                  <details className="mt-2">
                    <summary className="min-h-11 cursor-pointer py-2 text-xs text-gray-500 hover:text-gray-300 sm:min-h-10">{t('search.techDetails')}</summary>
                    <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-xs text-gray-500"><span>{t('search.reference', { value: result.citation })}</span><span>{t('search.score', { value: formatNumber(result.scores.reranker, { minimumFractionDigits: 4, maximumFractionDigits: 4 }, undefined, locale) })}</span></div>
                  </details>
                </div>
              </div>
            </article>
              ))}
            </section>
          ))}
          {!response.results.length ? (
            <EmptyState
              action={hasActiveFilters ? (
                <Button asChild className="h-11" variant="outline"><Link href={`/search?q=${encodeURIComponent(query.q ?? '')}`}>{t('search.clearFilters')}</Link></Button>
              ) : undefined}
              description={response.status === 'not_found' && query.ticker
                ? t('search.tickerNotFoundHint')
                : <>{t('search.noEvidenceHint')}<br />{t('search.emptyExamples')}</>}
              icon={SearchIcon}
              testId="search-no-results"
              title={response.status === 'not_found' && query.ticker
                // «Sin evidencia» sería falso: el motor respondió not_found,
                // la empresa pedida no está en el universo.
                ? t('search.tickerNotFound', { ticker: query.ticker.trim().toUpperCase() })
                : t('search.noEvidence')}
            />
          ) : null}
        </section>
        </ErrorBoundary>
      ) : (
        <EmptyState description={t('search.emptyExamples')} icon={SearchIcon} title={t('search.emptyTitle')} titleAs="h2" />
      )}
    </main>
  );
}

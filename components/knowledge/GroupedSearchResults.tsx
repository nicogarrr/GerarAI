import Link from 'next/link';

import { Badge } from '@/components/ui/badge';
import { formatNumber } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import { libraryDocumentHref } from '@/lib/knowledge/document-ticker';
import {
  GROUPED_RESULTS_PREVIEW,
  explainSearchMatch,
  groupSearchResultsByDocument,
  partitionSearchResultGroups,
  type SearchResultGroup,
} from '@/lib/knowledge/library-search';
import type { UniversalSearchResult } from '@/lib/research/universal-search';
import { entityTypeDisplay, sourceTierDisplay } from '@/lib/research/source-display';

function GroupHeading({ group, query }: { group: SearchResultGroup; query: string }) {
  const first = group.results[0];
  const documentId = first?.document_id;
  // This search result knows the parent document, but not the exact passage offset.
  const href = first?.entity_type === 'knowledge_chunk' && first.status === 'ready' &&
    typeof documentId === 'number' && Number.isSafeInteger(documentId) && documentId > 0
    ? `${libraryDocumentHref(documentId)}&q=${encodeURIComponent(query)}#fragmentos`
    : null;
  return (
    <h2 className="mt-3 break-words text-lg font-semibold text-gray-100">
      {href ? <Link className="text-teal-300 underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-400" href={href} prefetch={false}>{group.title}</Link> : group.title}
    </h2>
  );
}

const MATCH_KEYS = {
  title: 'knowledge.search.matchTitle',
  author: 'knowledge.search.matchAuthor',
  ticker: 'knowledge.search.matchTicker',
  collection: 'knowledge.search.matchCollection',
  text: 'knowledge.search.matchText',
  semantic: 'knowledge.search.matchSemantic',
  ranking: 'knowledge.search.matchRanking',
} as const;

/**
 * Resultados de la búsqueda a texto completo, agrupados por documento:
 * antes /search devolvía fragmentos sueltos sin agrupar y mezclando
 * tickers; ahora cada documento es una sección con sus fragmentos dentro.
 * En la Biblioteca se enseñan los 3 primeros por documento y el enlace al
 * pie lleva a /search, donde el mismo componente enseña todos (preview).
 * No toca la lógica de búsqueda en sí (UX-9): solo agrupa lo que el motor
 * ya devolvió.
 */
export function GroupedSearchResults({
  results,
  total,
  query,
  locale,
  t,
  degraded = false,
  preview = GROUPED_RESULTS_PREVIEW,
}: {
  results: readonly UniversalSearchResult[];
  total: number;
  query: string;
  locale: Locale;
  t: TranslateFn;
  /** La híbrida agotó su presupuesto y estos fragmentos vienen del FTS. */
  degraded?: boolean;
  /** Fragmentos por documento sin desplegar; por defecto GROUPED_RESULTS_PREVIEW. */
  preview?: number;
}) {
  const groups = groupSearchResultsByDocument(results);
  if (!groups.length) return null;
  // Identidad (autor/título) y texto exacto primero; lo solo
  // semántico/relacionado queda plegado con conteo, sin descartarse.
  const { primary, weak } = partitionSearchResultGroups(groups, query);
  const renderGroup = (group: SearchResultGroup) => (
    <GroupCard group={group} key={group.key} locale={locale} preview={preview} query={query} t={t} />
  );
  return (
    <section aria-label={t('search.resultsFor', { count: formatNumber(groups.length, { maximumFractionDigits: 0 }, undefined, locale), query })} className="grid min-w-0 grid-cols-1 gap-4" id="resultados-texto">
      <div className="text-sm font-semibold text-gray-100">
        {t('search.resultsFor', { count: formatNumber(groups.length, { maximumFractionDigits: 0 }, undefined, locale), query })}
        {total > results.length ? (
          <span className="ml-2 text-sm font-normal text-gray-400">
            {t('search.rankingNote')}
          </span>
        ) : null}
      </div>
      {degraded ? (
        <p className="text-sm text-gray-400" data-testid="knowledge-search-lexical-fallback">
          {t('knowledge.search.lexicalFallback')}
        </p>
      ) : null}
      {primary.map(renderGroup)}
      {weak.length ? (
        <details className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5" data-testid="knowledge-search-weak-matches">
          <summary className="inline-flex min-h-11 cursor-pointer items-center text-sm font-semibold text-gray-200">
            {t('knowledge.search.weakMatches', { count: formatNumber(weak.length, { maximumFractionDigits: 0 }, undefined, locale) })}
          </summary>
          <p className="mt-1 text-sm text-gray-400">{t('knowledge.search.weakMatchesHint')}</p>
          <div className="mt-3 grid gap-4">{weak.map(renderGroup)}</div>
        </details>
      ) : null}
    </section>
  );
}

function GroupCard({
  group,
  query,
  locale,
  t,
  preview,
}: {
  group: SearchResultGroup;
  query: string;
  locale: Locale;
  t: TranslateFn;
  preview: number;
}) {
  return (
        <article className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 break-words sm:p-5" key={group.key}>
          <div className="flex flex-wrap items-center gap-2">
            <Badge>{entityTypeDisplay(group.results[0]?.entity_type ?? '', t)}</Badge>
            {group.ticker ? <Badge variant="outline">{group.ticker}</Badge> : null}
            {group.collection ? <Badge variant="outline">{group.collection}</Badge> : null}
            {group.results[0]?.author ? <Badge variant="outline">{group.results[0].author}</Badge> : null}
          </div>
          <GroupHeading group={group} query={query} />
          <div className="mt-2 grid gap-3">
            {group.results.slice(0, preview).map((result) => (
              <div className="min-w-0" key={`${result.entity_type}-${result.entity_id}`}>
                <p className="line-clamp-5 whitespace-pre-wrap text-sm leading-6 text-gray-300">{result.text}</p>
                {/* Fuente visible y estado de índice coherentes: el
                    fragmento se encontró por texto; si aún no está en el
                    índice que responde preguntas se dice, en vez de
                    contradecir la insignia del documento. */}
                <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-gray-400">
                  {typeof result.chunk_index === 'number' ? (
                    <span>{t('knowledge.chunk', { n: formatNumber(result.chunk_index + 1, { maximumFractionDigits: 0 }, undefined, locale) })}</span>
                  ) : null}
                  <span>{(() => {
                    const match = explainSearchMatch(result, query);
                    return t(MATCH_KEYS[match.kind], { terms: match.terms.join(', ') });
                  })()}</span>
                  <span>{sourceTierDisplay(result.source_tier, t)}</span>
                  {result.semantic_indexed === false ? (
                    <span>{t('knowledge.search.fragmentIndexPending')}</span>
                  ) : null}
                  {result.source_url && /^https?:\/\//i.test(result.source_url) ? (
                    <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200" href={result.source_url} rel="noreferrer" target="_blank">
                      {t('knowledge.search.sourceLink')}
                    </a>
                  ) : null}
                </p>
              </div>
            ))}
          </div>
          <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-sm text-gray-400">
            <Link className="inline-flex min-h-11 min-w-11 items-center rounded-md text-teal-300 underline underline-offset-2 hover:text-teal-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-400" href={`/search?q=${encodeURIComponent(query)}`}>
              {t('knowledge.searchAll')}
            </Link>
          </div>
        </article>
  );
}

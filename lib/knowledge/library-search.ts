/** Shared document grouping and pagination for Library search. */
import type { UniversalSearchResult } from '@/lib/research/universal-search';

/** Tamaño de página único de la Biblioteca (documentos y empresas). */
export const LIBRARY_PAGE_SIZE = 20;

/** Fragmentos que se muestran por documento agrupado sin desplegar. */
export const GROUPED_RESULTS_PREVIEW = 3;

export type SearchResultGroup = {
  key: string;
  /** Título del documento (o de la entidad) que agrupa los fragmentos. */
  title: string;
  ticker: string | null;
  collection: string | null;
  results: UniversalSearchResult[];
};

/** Use the backend parent ID, never a display title. Unidentified items stay separate. */
export function groupSearchResultsByDocument(
  results: readonly UniversalSearchResult[],
): SearchResultGroup[] {
  const groups: SearchResultGroup[] = [];
  const byKey = new Map<string, SearchResultGroup>();
  for (const result of results) {
    const title = result.title.trim() || result.citation.trim() || result.entity_type;
    const parent = (result.entity_type === 'document_chunk' || result.entity_type === 'knowledge_chunk') && result.document_id;
    const key = parent ? `${result.entity_type}:document:${parent}` : `${result.entity_type}:item:${result.entity_id}`;
    let group = byKey.get(key);
    if (!group) {
      group = { key, title, ticker: result.ticker, collection: result.collection, results: [] };
      byKey.set(key, group);
      groups.push(group);
    }
    group.results.push(result);
  }
  return groups;
}

/**
 * Ventana de números de página (como mucho 7, con la actual en el centro
 * cuando se puede): 1 … 4 5 [6] 7 8 … 12. Devuelve los números a pintar; el
 * llamador pinta «…» entre saltos.
 */
export function pageNumbers(current: number, totalPages: number): number[] {
  if (totalPages <= 1) return totalPages === 1 ? [1] : [];
  const currentClamped = Math.min(Math.max(1, current), totalPages);
  const start = Math.max(1, Math.min(currentClamped - 3, totalPages - 6));
  const end = Math.min(totalPages, start + 6);
  const pages: number[] = [];
  for (let page = start; page <= end; page += 1) pages.push(page);
  return pages;
}

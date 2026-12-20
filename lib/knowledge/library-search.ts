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

export type SearchMatchKind =
  | 'title' | 'author' | 'ticker' | 'collection' | 'text' | 'semantic' | 'ranking';

export type SearchMatchExplanation = {
  kind: SearchMatchKind;
  /** Términos de la consulta encontrados en ese campo (vacío si no aplica). */
  terms: string[];
};

const MATCH_STOPWORDS = new Set([
  'a', 'al', 'and', 'con', 'de', 'del', 'el', 'en', 'for', 'in', 'la', 'las',
  'los', 'of', 'para', 'por', 'que', 'the', 'to', 'un', 'una', 'y',
]);

function normalizeMatchText(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

/**
 * Por qué aparece un fragmento, con lo que el payload ya trae: un
 * resultado tangencial (p. ej. buscar un autor y ver fragmentos que
 * no lo nombran) se explica por el campo que coincidió —autor,
 * título, ticker, colección o texto— y, si ningún término exacto
 * aparece, se dice que la coincidencia es semántica cuando el motor
 * puntuó el vector, o del ranking cuando ni eso consta. Nunca se
 * inventa un término que no esté en el campo citado.
 */
export function explainSearchMatch(
  result: UniversalSearchResult,
  query: string,
): SearchMatchExplanation {
  const terms = [...new Map(
    query.split(/\s+/)
      .map((raw) => [normalizeMatchText(raw), raw.replace(/[^\p{L}\p{N}]+/gu, '')] as const)
      .filter(([normalized]) => normalized.length >= 2 && !MATCH_STOPWORDS.has(normalized)),
  ).entries()];
  const fields: Array<[SearchMatchKind, string | null | undefined]> = [
    ['author', result.author],
    ['title', result.title],
    ['ticker', result.ticker],
    ['collection', result.collection],
    ['text', result.text],
  ];
  for (const [kind, value] of fields) {
    if (!value) continue;
    const tokens = normalizeMatchText(value).split(' ').filter(Boolean);
    const matched = terms
      .filter(([normalized]) => tokens.some((token) => token === normalized
        || (normalized.length >= 4 && token.startsWith(normalized))
        || (token.length >= 4 && normalized.startsWith(token))))
      .map(([, display]) => display)
      .filter(Boolean);
    if (matched.length) return { kind, terms: matched };
  }
  if (typeof result.scores.vector === 'number' && result.scores.vector > 0) {
    return { kind: 'semantic', terms: [] };
  }
  return { kind: 'ranking', terms: [] };
}

/**
 * Orden de relevancia para pintar: identidad primero.
 *
 * El motor mezcla coincidencias exactas con vecinas semánticas y el
 * orden de llegada dejaba documentos que solo se parecen en el tema
 * entre los del autor/título buscado (re-test Biblioteca: tras los
 * buenos, semánticos poco relevantes con el mismo peso visual).
 * Aquí solo se reordena lo ya devuelto, sin descartar nada:
 * 0 autor/título con todos los términos, 1 autor/título/ticker
 * parcial, 2 texto exacto, 3 colección, 4 semántico/ranking.
 * El nivel 4 va aparte (`weak`) para plegarlo en la UI; dentro de
 * cada nivel se conserva el orden del motor (estable) y, dentro de
 * cada documento, el fragmento que mejor coincide va primero para
 * que la vista previa no enseñe el fragmento tangencial.
 */
function searchQueryTermCount(query: string): number {
  return new Set(
    query.split(/\s+/)
      .map(normalizeMatchText)
      .filter((term) => term.length >= 2 && !MATCH_STOPWORDS.has(term)),
  ).size;
}

function resultMatchTier(result: UniversalSearchResult, query: string, termCount: number): { tier: number; matched: number } {
  const match = explainSearchMatch(result, query);
  const matched = match.terms.length;
  if ((match.kind === 'author' || match.kind === 'title') && termCount > 0 && matched >= termCount) {
    return { tier: 0, matched };
  }
  if (match.kind === 'author' || match.kind === 'title' || match.kind === 'ticker') return { tier: 1, matched };
  if (match.kind === 'text') return { tier: 2, matched };
  if (match.kind === 'collection') return { tier: 3, matched };
  return { tier: 4, matched };
}

export function partitionSearchResultGroups(
  groups: readonly SearchResultGroup[],
  query: string,
): { primary: SearchResultGroup[]; weak: SearchResultGroup[] } {
  const termCount = searchQueryTermCount(query);
  if (!termCount) return { primary: [...groups], weak: [] };
  const ranked = groups.map((group, index) => {
    const scored = group.results.map((result, resultIndex) => ({
      result,
      resultIndex,
      ...resultMatchTier(result, query, termCount),
    }));
    const best = scored.reduce(
      (acc, entry) => (entry.tier < acc.tier || (entry.tier === acc.tier && entry.matched > acc.matched) ? entry : acc),
      scored[0] ?? { tier: 4, matched: 0 },
    );
    const sortedResults = [...scored]
      .sort((a, b) => a.tier - b.tier || b.matched - a.matched || a.resultIndex - b.resultIndex)
      .map((entry) => entry.result);
    return { group: { ...group, results: sortedResults }, index, tier: best.tier, matched: best.matched };
  });
  const primary = ranked
    .filter((entry) => entry.tier < 4)
    .sort((a, b) => a.tier - b.tier || b.matched - a.matched || a.index - b.index)
    .map((entry) => entry.group);
  const weak = ranked.filter((entry) => entry.tier >= 4).map((entry) => entry.group);
  // Si todo es débil, plegarlo todo escondería la única respuesta:
  // se devuelve como principal y la UI lo pinta sin desplegable.
  if (!primary.length) return { primary: weak, weak: [] };
  return { primary, weak };
}

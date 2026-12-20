/**
 * Adaptador del buscador universal (/search): traduce la respuesta cruda del
 * motor al contrato que pinta la página y RECHAZA las formas que rompen ese
 * contrato.
 *
 * Motivo (hallazgo 2026-11-08, ref 760826059): el backend respondía 200 y la
 * página reventaba igualmente al pintar (results.map sobre una forma
 * inesperada o un cuerpo vacío): el crash se llevaba la página entera al
 * ErrorBoundary global. Reglas de veracidad (nada de ceros inventados):
 * - El cuerpo debe ser un objeto con una LISTA real (`results` o `items`;
 *   una lista vacía sí es un cero legítimo). Cualquier otra forma es
 *   UniversalSearchContractError: la página lo loguea con [search] y muestra
 *   el estado local de error, nunca un «sin evidencia» falso.
 * - Un ítem inválido dentro de la lista es corrupción de datos, no un cero:
 *   UniversalSearchContractError, nunca un filtrado silencioso.
 * - Las métricas ausentes (source_trust, scores) se propagan como null y la
 *   ficha las pinta como N/D explícito; nunca se inventa un 0.
 * - Duplicados y deriva semántica (auditoría 2026-12-15, main-0c785c62):
 *   la misma entidad o el mismo fragmento llegaban repetidos y un acierto
 *   solo-vectorial sin ningún término de la consulta («Buffett» -> comida
 *   en Biblioteca) podía encabezar la lista por encima del acierto léxico.
 *   Aquí se deduplica y se reordena de forma estable: primero la frase o
 *   los términos en título/ticker, después en el texto, y al final —sin
 *   borrarlos, pueden ser sinónimos legítimos— los que no contienen
 *   ningún término. Dentro de cada nivel manda el orden del motor.
 */

// @ts-expect-error TS5097: node --test (--experimental-strip-types) necesita la extensión.
import { searchWordsMatch } from '../search-query.ts';

export type UniversalSearchScores = {
  lexical: number | null;
  vector: number | null;
  rrf: number | null;
  reranker: number | null;
};

export type UniversalSearchResult = {
  entity_type: string;
  entity_id: number;
  document_id?: number | null;
  /** Posición del fragmento dentro de su documento (orden de lectura). */
  chunk_index?: number | null;
  title: string;
  text: string;
  ticker: string | null;
  collection: string | null;
  status: string;
  source_type: string;
  /** URL de la fuente si consta; null si no (nunca inventada). */
  source_url?: string | null;
  /** Autor del documento de Biblioteca si consta. */
  author?: string | null;
  /** En el índice semántico que responde preguntas; null = no consta/no aplica. */
  semantic_indexed?: boolean | null;
  source_tier: string;
  source_trust: number | null;
  as_of: string | null;
  citation: string;
  scores: UniversalSearchScores;
};

export type UniversalSearchResponse = {
  query: string;
  status?: string;
  filters?: Record<string, unknown>;
  retrieval: Record<string, unknown>;
  total: number;
  results: UniversalSearchResult[];
};

// POST /api/search responde paginado ({ items, page_info, ... }) desde la
// paginación de endpoints; la página /search lee `results` y `total`. Sin este
// adaptador `results` llegaba undefined y la página reventaba al pintar.
export type UniversalSearchWire = {
  query?: unknown;
  status?: unknown;
  filters?: unknown;
  retrieval?: unknown;
  total?: unknown;
  results?: unknown;
  items?: unknown;
  page_info?: unknown;
};

export class UniversalSearchContractError extends Error {
  constructor(detail: string) {
    super(`POST /api/search returned an unexpected shape: ${detail}`);
    this.name = 'UniversalSearchContractError';
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function asFiniteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function asString(value: unknown): string {
  return typeof value === 'string' ? value : '';
}

function asStringOrNull(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

/**
 * Un ítem válido identifica su entidad (tipo + id). Las métricas que faltan
 * quedan en null (la ficha las pinta N/D); un ítem que no es objeto o no
 * identifica su entidad es corrupción: se rechaza la respuesta entera, no se
 * filtra en silencio.
 */
function asResultItem(value: unknown): UniversalSearchResult {
  if (!isRecord(value)) {
    throw new UniversalSearchContractError('a result item is not an object');
  }
  const entityId = asFiniteNumber(value.entity_id);
  if (typeof value.entity_type !== 'string' || value.entity_type === '' || entityId === null) {
    throw new UniversalSearchContractError('a result item lacks entity_type/entity_id');
  }
  const scores = isRecord(value.scores) ? value.scores : {};
  const metadata = isRecord(value.metadata) ? value.metadata : {};
  const documentId = asFiniteNumber(value.entity_type === 'document_chunk' ? metadata.document_id
    : value.entity_type === 'knowledge_chunk' ? metadata.knowledge_document_id : null);
  const chunkIndex = asFiniteNumber(metadata.chunk_index);
  return {
    entity_type: value.entity_type,
    ...(documentId !== null && Number.isSafeInteger(documentId) && documentId > 0 ? { document_id: documentId } : {}),
    ...(chunkIndex !== null && Number.isSafeInteger(chunkIndex) && chunkIndex >= 0 ? { chunk_index: chunkIndex } : {}),
    entity_id: entityId,
    title: asString(value.title),
    text: asString(value.text),
    ticker: asStringOrNull(value.ticker),
    collection: asStringOrNull(value.collection),
    status: asString(value.status),
    source_type: asString(value.source_type),
    source_url: asStringOrNull(value.source_url),
    author: asStringOrNull(value.author),
    semantic_indexed: typeof value.semantic_indexed === 'boolean' ? value.semantic_indexed : null,
    source_tier: asString(value.source_tier),
    source_trust: asFiniteNumber(value.source_trust),
    as_of: asStringOrNull(value.as_of),
    citation: asString(value.citation),
    scores: {
      lexical: asFiniteNumber(scores.lexical),
      vector: asFiniteNumber(scores.vector),
      rrf: asFiniteNumber(scores.rrf),
      reranker: asFiniteNumber(scores.reranker),
    },
  };
}

const SEARCH_STOPWORDS = new Set([
  'a', 'al', 'and', 'con', 'de', 'del', 'el', 'en', 'for', 'in', 'la', 'las',
  'los', 'of', 'para', 'por', 'que', 'the', 'to', 'un', 'una', 'y',
]);

function normalizeSearchText(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

function searchTerms(query: string): string[] {
  return [...new Set(normalizeSearchText(query).split(' '))]
    .filter((term) => term.length >= 2 && !SEARCH_STOPWORDS.has(term));
}

function resultScore(result: UniversalSearchResult): number {
  return result.scores.reranker ?? result.scores.rrf ?? result.scores.lexical
    ?? Number.NEGATIVE_INFINITY;
}

/** Una fila por entidad y por fragmento idéntico; gana la de mejor score. */
function dedupeResults(results: UniversalSearchResult[]): UniversalSearchResult[] {
  const kept: UniversalSearchResult[] = [];
  const positionByKey = new Map<string, number>();
  for (const result of results) {
    const keys = [`entity:${result.entity_type}:${result.entity_id}`];
    const text = normalizeSearchText(result.text);
    if (text) {
      keys.push(`content:${result.entity_type}:${result.document_id ?? normalizeSearchText(result.title)}:${text}`);
    }
    const existing = keys
      .map((key) => positionByKey.get(key))
      .find((position) => position !== undefined);
    if (existing === undefined) {
      for (const key of keys) positionByKey.set(key, kept.length);
      kept.push(result);
    } else if (resultScore(result) > resultScore(kept[existing])) {
      kept[existing] = result;
      for (const key of keys) positionByKey.set(key, existing);
    }
  }
  return kept;
}

/**
 * Relevancia visible sin inventar ni ocultar: frase/términos en título o
 * ticker > términos en el texto > sin ningún término (deriva vectorial).
 * Estable dentro de cada nivel: se respeta el orden que dio el motor.
 */
function rankByQueryTerms(
  results: UniversalSearchResult[],
  query: string,
): UniversalSearchResult[] {
  const terms = searchTerms(query);
  if (!terms.length || results.length < 2) return results;
  const phrase = normalizeSearchText(query);
  const ranked = results.map((result, index) => {
    const title = normalizeSearchText(result.title);
    const ticker = normalizeSearchText(result.ticker ?? '');
    const head = `${title} ${ticker}`.trim();
    const body = normalizeSearchText(
      `${result.text} ${result.citation} ${result.collection ?? ''}`,
    );
    const headTokens = head ? head.split(' ') : [];
    const bodyTokens = body ? body.split(' ') : [];
    const hits = (tokens: string[], term: string) => tokens.some((token) => (
      token === term
      || (term.length >= 4 && token.startsWith(term))
      || (token.length >= 4 && term.startsWith(token))
    ));
    const inHead = terms.filter((term) => hits(headTokens, term)).length;
    const matched = terms.filter(
      (term) => hits(headTokens, term) || hits(bodyTokens, term),
    ).length;
    // Entidad primero: si la consulta es un ticker, el documento DE
    // esa empresa (ticker exacto) va por delante del que solo lo
    // nombra en el título y del que lo cita de pasada en el texto.
    const tier = terms.length === 1 && ticker === terms[0]
      ? 5
      : phrase.length >= 3 && title.includes(phrase)
        ? 4
        : inHead === terms.length
          ? 3
          : inHead > 0
            ? 2
            : matched > 0
              ? 1
              : 0;
    return { result, index, tier, coverage: matched / terms.length };
  });
  ranked.sort((a, b) => b.tier - a.tier || b.coverage - a.coverage
    // Fragmentos del mismo documento en orden de lectura, no en el
    // orden en que el motor los puntuó.
    || (a.result.document_id != null && a.result.document_id === b.result.document_id
      && a.result.chunk_index != null && b.result.chunk_index != null
      ? a.result.chunk_index - b.result.chunk_index
      : 0)
    || a.index - b.index);
  return ranked.map((entry) => entry.result);
}

export function toUniversalSearchResponse(raw: unknown): UniversalSearchResponse {
  if (!isRecord(raw)) {
    throw new UniversalSearchContractError('body is not an object');
  }
  for (const key of ['results', 'items'] as const) {
    if (raw[key] !== undefined && raw[key] !== null && !Array.isArray(raw[key])) {
      throw new UniversalSearchContractError(`${key} is not a list`);
    }
  }
  if (raw.retrieval !== undefined && raw.retrieval !== null && !isRecord(raw.retrieval)) {
    throw new UniversalSearchContractError('retrieval is not an object');
  }
  if (raw.filters !== undefined && raw.filters !== null && !isRecord(raw.filters)) {
    throw new UniversalSearchContractError('filters is not an object');
  }
  const wireList = Array.isArray(raw.results) ? raw.results : Array.isArray(raw.items) ? raw.items : null;
  if (wireList === null) {
    throw new UniversalSearchContractError('body without a results list');
  }
  const results = rankByQueryTerms(dedupeResults(wireList.map(asResultItem)), asString(raw.query));
  const pageInfo = isRecord(raw.page_info) ? raw.page_info : {};
  const total = asFiniteNumber(raw.total) ?? asFiniteNumber(pageInfo.total_items) ?? results.length;
  return {
    query: asString(raw.query),
    ...(typeof raw.status === 'string' ? { status: raw.status } : {}),
    ...(raw.filters !== undefined && raw.filters !== null ? { filters: raw.filters as Record<string, unknown> } : {}),
    retrieval: isRecord(raw.retrieval) ? raw.retrieval : {},
    total,
    results,
  };
}

'use server';

import { revalidatePath } from 'next/cache';

import { parseLocalizedNumberDetailed } from '@/lib/format';
import { paginateAll } from '@/lib/paginate-all';
import { parsePriceEurToCents } from '@/lib/research/community-thesis-input';
import { researchRequest } from '@/lib/research/client';
import { AppError, ValidationError, isNextRedirectError } from '@/lib/types/errors';
import { assertPositiveInt } from '@/lib/validation/pathParams';
import { knowledgeTickerFormValue, libraryReadingsPath } from '@/lib/knowledge/document-ticker';
import { createTranslator } from '@/lib/i18n/translate';
import { backendMessageForRequest, requestLocale } from '@/lib/research/backend-error-locale';
import { toUniversalSearchResponse } from '@/lib/research/universal-search';
import type { UniversalSearchResponse, UniversalSearchWire } from '@/lib/research/universal-search';
import type { components } from '@/lib/research/openapi.generated';
import type { ScreenCriterion, ScreenResult } from '@/lib/screener-types';


export type KnowledgeCollection = {
  id: number;
  name: string;
  slug: string;
  description: string;
  collection_type: string;
  metadata: Record<string, unknown>;
};

export type KnowledgeDocument = {
  id: number;
  collection_id: number | null;
  collection_name?: string | null;
  title: string;
  author: string | null;
  document_type: string;
  source_url: string | null;
  publication_date: string | null;
  language: string;
  status: string;
  /** Estado visible honesto del backend: «ready» solo si todo es buscable. */
  display_status?: string | null;
  /** Fragmentos aún no buscables (null = sin calcular). */
  pending_chunks?: number | null;
  checksum: string;
  /** Empresa a la que se refiere el documento (normalizado en mayúsculas) o null. */
  ticker: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  /** Fecha de ingesta en la biblioteca: es created_at (la fila se crea al ingerir). */
  ingested_at: string | null;
  /** Nº de fragmentos del documento (null = sin calcular). */
  chunk_count: number | null;
  /** Fragmentos con punto en el índice de búsqueda que responde (RAGIndex; null = sin calcular). */
  rag_indexed_chunks: number | null;
  /** Colección Qdrant del índice de búsqueda que responde (null = desconocida). */
  rag_collection: string | null;
  /** Desactualizado: tipo sensible al tiempo con fecha de referencia > 5 años. */
  stale: boolean;
  /** Fecha de referencia de la caducidad (publicación, o ingesta si no hay). */
  stale_reference_date: string | null;
  shared?: boolean;
  /** Tesis propia en la lista de comunidad de Biblioteca. */
  mine?: boolean;
  /** Versionado tipo repo de documentos subidos (null en documentos sin version). */
  version?: number | null;
  version_group_id?: number | null;
  is_latest?: boolean;
  supersedes_document_id?: number | null;
  /** tenant_private (defecto) | community (tesis propia compartida). */
  visibility?: string;
  original_filename?: string | null;
  format?: string | null;
  monetization?: { price_cents: number | null; currency: string; status: string; paid_flag_enabled: boolean } | null;
  adopted_from?: { document_id: number; version: number; author: string | null } | null;
  forked_from?: { document_id: number; version: number; author: string | null } | null;
  subscription?: { subscribed: boolean; adopted_version: number; update_available: { document_id: number; version: number } | null } | null;
  review?: { status: string; checked_at: string; findings: Array<{ kind: string; message: string; source: { label?: string; url?: string | null; title?: string } | null }> } | null;
};

export type InvestmentPrinciple = {
  id: number;
  knowledge_document_id: number;
  knowledge_chunk_id: number;
  collection_id: number | null;
  principle: string;
  principle_fingerprint: string;
  semantic_duplicate_of_id: number | null;
  canonical_principle_id: number | null;
  version: number;
  superseded_by_id: number | null;
  category: string;
  application_conditions: string[];
  exceptions: string[];
  applies_to_company_ids: number[];
  exact_fragment: string;
  page_number: number | null;
  author: string | null;
  confidence: string | number;
  status: string;
  approved_by: string | null;
  approved_at: string | null;
  metadata: Record<string, unknown>;
};

export type KnowledgeProcessingJob = {
  id: number;
  job_type: string;
  entity_type: string;
  entity_id: number | null;
  status: 'queued' | 'running' | 'completed' | 'partial' | 'failed';
  progress_current: number;
  progress_total: number;
  result: Record<string, unknown>;
  error: string | null;
  created_at: string;
  updated_at: string;
};

export type KnowledgeChunk = {
  id: number;
  knowledge_document_id: number;
  chunk_index: number;
  content: string;
  page_number: number | null;
  section_title: string | null;
  token_count: number;
  source_locator: Record<string, unknown>;
};

export type { UniversalSearchResponse, UniversalSearchResult } from '@/lib/research/universal-search';

export type CustomMetric = components['schemas']['ScreenerCustomMetricOut'];

export type SavedScreen = components['schemas']['ScreenerSavedScreenOut'];

// El contrato del motor de screeners vive en lib/screener-types.ts
// (compartido con screener.actions); se reexporta para sus consumidores.
export type { ScreenCriterion, ScreenResult } from '@/lib/screener-types';

export type FinancialTerminal = {
  ticker: string;
  company: string;
  periodicity: string;
  years: number;
  range: { from_fiscal_year: number; to_fiscal_year: number };
  coverage: { requested: number; available: number; percent: number; missing: string[] };
  metrics: Array<{
    metric: string;
    definition: string;
    canonical_formula: string | null;
    definition_version: string | null;
    status: string;
    /** Por que falta la metrica, cuando el backend lo sabe decir sin inventar. */
    missing_reason?: string | null;
    periods: number;
    segments: string[];
    series: Array<{
      id: number | null;
      period: string;
      fiscal_year: number | null;
      fiscal_quarter: string | null;
      frequency: string;
      segment: string;
      value: string | number | null;
      unit: string;
      confidence: string | number;
      status: string;
      formula: string | null;
      comparison_basis?: string;
      /** Fecha de publicación del filing (ISO); null si el backend no la conoce. Nunca es la de ingesta. */
      published_at?: string | null;
      /** Fecha de cálculo (solo métricas calculadas); no se presenta como publicación. */
      computed_at?: string | null;
      source: { type: string; document_id?: number | null; title?: string | null; url?: string | null; source_fact_ids?: number[] };
    }>;
  }>;
};

export type DriverAssumption = {
  id: number;
  driver_id: number;
  driver_key: string;
  fiscal_year: number;
  scenario: 'bear' | 'base' | 'bull';
  value: string | number;
  source: string;
  user_override: boolean;
  confidence: string | number;
  rationale: string;
  previous_version_id: number | null;
  created_at: string;
};

export type DecisionLesson = {
  id: number;
  decision_journal_entry_id: number | null;
  expectation_review_id: number | null;
  taxonomy: string;
  expectation: string;
  outcome: string;
  deviation: string;
  cause: string;
  error: string;
  lesson: string;
  future_application: string;
  evidence: Array<Record<string, unknown>>;
  status: string;
  created_at: string;
  updated_at: string;
};

export type ManagementCredibility = {
  ticker: string;
  score: number | null;
  grade: string;
  counts: { total: number; open: number; met: number; partial: number; missed: number };
  method: string;
  promises: Array<{
    id: number;
    promise: string;
    promise_date: string;
    expected_period: string;
    metric: string | null;
    operator: string | null;
    target_value: string | number | null;
    unit: string | null;
    actual_value: string | number | null;
    status: string;
    management_explanation: string | null;
    verified_at: string | null;
    evidence: Array<Record<string, unknown>>;
  }>;
};

export type PortfolioIntelligence = components['schemas']['PortfolioIntelligenceOut'];

export type KnowledgeGraph = {
  node_count: number;
  edge_count: number;
  /** Total con los MISMOS filtros, sin el `limit` del backend. Ausente en el
   *  vecindario de un nodo (ahi no hay paginacion): null/ausente = N/D. */
  total_node_count?: number;
  nodes: Array<{ id: number; key: string; type: string; label: string; description: string; company_id: number | null; entity_type: string | null; entity_id: number | null; confidence: string | number; attributes: Record<string, unknown> }>;
  edges: Array<{ id: number; from: number; to: number; type: string; weight: string | number; confidence: string | number; evidence: Array<Record<string, unknown>>; provenance: string }>;
};


function csv(value: string | undefined): string[] {
  return (value ?? '').split(',').map((item) => item.trim()).filter(Boolean);
}

function required(formData: FormData, key: string, label: string): string {
  const value = String(formData.get(key) ?? '').trim();
  if (!value) throw new ValidationError(`${label} is required`, key);
  return value;
}

/**
 * Numéricos de formularios de research: el usuario escribe en es-ES
 * («1.234,56», «0,7»). Los formatos ambiguos se rechazan enseñando el
 * formato esperado, nunca se reinterpretan con un factor 1000 silencioso.
 */
function localizedFormNumber(
  formData: FormData,
  key: string,
  label: string,
  options: { required?: boolean; min?: number; max?: number } = {},
): number | null {
  const raw = String(formData.get(key) ?? '').trim();
  if (!raw) {
    if (options.required) throw new ValidationError(`${label} es obligatorio.`, key);
    return null;
  }
  const parsed = parseLocalizedNumberDetailed(raw);
  if (!parsed.ok) {
    throw new ValidationError(
      parsed.error === 'ambiguous'
        ? 'Formato de número ambiguo: usa la coma para los decimales y el punto para los miles (ej. 1.234,56).'
        : `Introduce un valor numérico válido para ${label}.`,
      key,
    );
  }
  const value = parsed.value;
  if ((options.min !== undefined && value < options.min) || (options.max !== undefined && value > options.max)) {
    throw new ValidationError(`${label} debe estar entre ${options.min} y ${options.max}.`, key);
  }
  return value;
}

/** La lista de principios no puede tumbar la Biblioteca entera (A12 en
 *  vivo: un clic en el filtro «aprobados» dejó /knowledge rota ~5 min,
 *  con el error boundary a pantalla completa y «Reintentar» volviendo a
 *  romperla, refs. 123169351 y 3907157030). Si la lectura con filtro
 *  falla, se reintenta sin filtro (la misma llamada que carga la página
 *  normal); si también falla, la página pinta documentos y colecciones y
 *  la sección de principios declara el fallo con salida, en vez de
 *  lanzar. La causa del fallo no se afirma: las dos referencias
 *  distintas y la degradación del motor de esa hora (17:47–17:50 CET)
 *  apuntan a saturación del backend, no a un bug determinista de la
 *  consulta, y el endpoint (principios por estado + offset) no muestra
 *  un fallo evidente en lectura. */
export type PrincipleQueueSummary = {
  semantic_duplicate_total: number;
  duplicate_group_total: number;
  collection_counts: Record<string, number>;
  without_collection_total: number;
};

type PrinciplesPage = { items: InvestmentPrinciple[]; total: number; proposed_total: number; queue_summary?: PrincipleQueueSummary | null };

async function fetchPrinciplesPage({ principleOffset, status, principleCollection }: { principleOffset: number; status?: string; principleCollection?: number | null }): Promise<{ page: PrinciplesPage | null; filterFailed: boolean }> {
  const base = `/api/knowledge/principles/page?limit=50&offset=${principleOffset}`;
  const filtered = `${base}${status ? `&status=${encodeURIComponent(status)}` : ''}${principleCollection ? `&collection_id=${principleCollection}` : ''}`;
  try {
    return { page: await researchRequest<PrinciplesPage>(filtered, { retryOnTimeout: false }), filterFailed: false };
  } catch (error) {
    if (!status && !principleCollection) return { page: null, filterFailed: false };
    console.error('[knowledge] principles filter failed, retrying unfiltered', error);
    try {
      return { page: await researchRequest<PrinciplesPage>(base, { retryOnTimeout: false }), filterFailed: true };
    } catch (retryError) {
      console.error('[knowledge] principles unfiltered retry failed', retryError);
      return { page: null, filterFailed: false };
    }
  }
}

export type KnowledgeIndexTotals = {
  documents: number;
  chunks: number;
  indexed_chunks: number;
  pending_chunks: number;
  searchable_pct?: number;
  documents_without_text: number;
  documents_not_fully_searchable: number;
  documents_not_searchable?: number;
  documents_partially_searchable?: number;
  documents_fully_searchable?: number;
};

const KNOWLEDGE_TYPE_FILTERS: Record<string, string> = {
  letters: 'fund_letter',
  books: 'book',
  theses: 'own_thesis,third_party_thesis',
};

export async function getKnowledgeLibrary(options: { documentOffset?: number; principleOffset?: number; status?: string; principleCollection?: number | null; q?: string; docType?: string; docLang?: string } = {}) {
  const documentOffset = Number.isSafeInteger(options.documentOffset) && options.documentOffset! >= 0 ? options.documentOffset! : 0;
  const principleOffset = Number.isSafeInteger(options.principleOffset) && options.principleOffset! >= 0 ? options.principleOffset! : 0;
  // Búsqueda por título/autor/ticker/texto de los fragmentos en el backend (por tenant y paginada);
  // la página normal sigue dando el total y los recuentos por colección.
  // Límite 20: la Biblioteca pagina de 20 en 20 (auditoría 5 §7).
  const q = (options.q ?? '').trim().slice(0, 200);
  // Filtro tipo/idioma en servidor sobre toda la biblioteca (antes era
  // local sobre la página de 20). Solo valores de la lista cerrada.
  const documentType = KNOWLEDGE_TYPE_FILTERS[options.docType ?? ''];
  const language = options.docLang === 'es' || options.docLang === 'en' ? options.docLang : undefined;
  const filterParams = `${documentType ? `&document_type=${encodeURIComponent(documentType)}` : ''}${language ? `&language=${language}` : ''}`;
  // Sin reintento de timeout en el abanico de Biblioteca: con la cola de
  // indexado saturando el motor, cada lectura que vencía a los 15 s se
  // duplicaba (1 s + 8 s) sobre el mismo motor y la página sumaba
  // ~24 s por fase antes de pintar documentos o fragmentos (aviso
  // «Sin respuesta en 8 s» sobre el esqueleto). Un solo intento dentro
  // del presupuesto global; si vence, se declara y el reintento manual
  // ya entra con el motor caliente. Mismo criterio A11 que
  // alertas/inversores/snapshot en lib/research/client.ts.
  // Los paneles secundarios (trabajos de extracción y sincronizaciones
  // fallidas) además degradan con presupuesto corto: son avisos, no el
  // contenido, y no pueden tumbar ni retener la Biblioteca entera
  // (antes un fallo de /jobs rechazaba el Promise.all y no cargaban
  // ni documentos ni fragmentos).
  const [collections, documentPage, principlesResult, jobs, search, thesisSyncFailed] = await Promise.all([
    researchRequest<KnowledgeCollection[]>('/api/knowledge/collections', { retryOnTimeout: false }),
    researchRequest<{ items: KnowledgeDocument[]; total: number; library_total?: number; collection_counts: Record<string, number>; index_totals?: KnowledgeIndexTotals | null; scope?: 'tenant' | 'shared' }>(`/api/knowledge/documents/page?limit=${q ? 1 : 20}&offset=${q ? 0 : documentOffset}${filterParams}`, { retryOnTimeout: false }),
    fetchPrinciplesPage({ principleOffset, status: options.status, principleCollection: options.principleCollection }),
    researchRequest<KnowledgeProcessingJob[]>('/api/knowledge/jobs?limit=100', { timeoutMs: 5_000, retryOnTimeout: false }).catch((error) => {
      console.error('[knowledge] jobs panel failed, library still shown', error);
      return [] as KnowledgeProcessingJob[];
    }),
    q
      ? researchRequest<{ items: KnowledgeDocument[]; total: number; query: string; scope?: 'tenant' | 'shared' }>(`/api/knowledge/documents/search?q=${encodeURIComponent(q)}&limit=20&offset=${documentOffset}${filterParams}`, { retryOnTimeout: false })
      : Promise.resolve(null),
    // Sincronizaciones tesis -> Biblioteca fallidas (W-G7): si la llamada
    // falla, la pagina sigue sin el panel en vez de caer entera.
    researchRequest<KnowledgeProcessingJob[]>('/api/knowledge/thesis-sync/failed?limit=100', { timeoutMs: 5_000, retryOnTimeout: false }).catch(() => null),
  ]);
  const principlePage = principlesResult.page;
  // documentTotal = biblioteca entera (cifra principal); el total
  // filtrado manda en la paginación cuando hay filtro sin búsqueda.
  return { collections, documents: search ? search.items : documentPage.items,
    documentTotal: documentPage.library_total ?? documentPage.total,
    documentFilteredTotal: documentPage.total,
    documentSearch: search ? { query: q, total: search.total } : null,
    scope: search ? (search.scope ?? 'tenant') : (documentPage.scope ?? 'tenant'),
    collectionCounts: documentPage.collection_counts, indexTotals: documentPage.index_totals ?? null,
    principles: principlePage?.items ?? [],
    principleTotal: principlePage?.total ?? 0, proposedTotal: principlePage?.proposed_total ?? null,
    principleQueueSummary: principlePage?.queue_summary ?? null,
    principlesError: principlePage === null, principlesFilterFailed: principlesResult.filterFailed, jobs,
    thesisSyncFailed: thesisSyncFailed ?? [] };
}

export type CorpusIngestResult = { success: true } | { success: false; message: string };

/** Encola la primera descarga del corpus libre de cartas (202; el actor trabaja en segundo plano). */
export async function ingestLettersCorpusNow(): Promise<CorpusIngestResult> {
  try {
    await researchRequest('/api/knowledge/corpus/ingest-async', { method: 'POST' });
    return { success: true };
  } catch (error) {
    console.error('ingestLettersCorpusNow error:', error);
    return { success: false, message: error instanceof Error ? await backendMessageForRequest(error.message) : 'No se pudo encolar la descarga.' };
  }
}

/** Lecturas de la biblioteca enlazadas a un ticker (para la ficha /research/[ticker]). */
export async function getKnowledgeDocumentsForTicker(ticker: string) {
  return researchRequest<KnowledgeDocument[]>(libraryReadingsPath(ticker));
}

/** Principios aprobados de documentos enlazados a un ticker (W-G7: «qué
 *  dice la doctrina sobre esta empresa» en la ficha). */
export async function getKnowledgePrinciplesForTicker(ticker: string) {
  const normalized = ticker.trim().toUpperCase();
  if (!normalized) return [];
  return researchRequest<InvestmentPrinciple[]>(
    `/api/knowledge/principles?ticker=${encodeURIComponent(normalized)}&status=approved&limit=20`,
  );
}

/** Reintenta una sincronización tesis -> Biblioteca fallida (W-G7).
 *  Contrato del carril B: el rechazo de negocio vuelve como { ok: false }
 *  y MutationForm lo muestra inline; el resto lanza. */
export async function retryThesisKnowledgeSync(jobId: number): Promise<KnowledgeMutationResult> {
  return formMutationResult(async () => {
    await researchRequest(`/api/knowledge/thesis-sync/${assertPositiveInt(jobId, 'jobId')}/retry`, { method: 'POST' });
    revalidatePath('/knowledge');
  }, {});
}

/** Asigna, cambia o quita (campo vacío) el ticker de un documento de la biblioteca. */
export async function setKnowledgeDocumentTicker(documentId: number, formData: FormData) {
  const ticker = knowledgeTickerFormValue(formData.get('ticker'));
  await researchRequest(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}`, {
    method: 'PATCH',
    body: JSON.stringify({ ticker }),
  });
  revalidatePath('/knowledge');
  if (ticker) revalidatePath(`/research/${encodeURIComponent(ticker)}`);
}

export async function getKnowledgeDocuments() {
  return researchRequest<KnowledgeDocument[]>('/api/knowledge/documents?limit=500');
}

/** Cartas listas: filtrar antes de paginar para no ocultarlas tras otros documentos.
 *  Oleadas paralelas de paginateAll (antes página a página en serie); la
 *  guarda de duplicados se mantiene sobre el total, no solo el primer id.
 *  La página repetida que caza paginateAll también sale con el mensaje de
 *  dominio de cartas, no con el genérico interno del paginador. */
export async function getKnowledgeLetters() {
  const limit = 500;
  const letters = await paginateAll(
    (offset) => researchRequest<KnowledgeDocument[]>(
      `/api/knowledge/documents?document_type=fund_letter&status=ready&limit=${limit}&offset=${offset}`,
    ),
    limit,
    (doc) => String(doc.id),
    { repeatedPageMessage: 'No se pudo completar el listado de cartas: páginas repetidas.' },
  );
  if (new Set(letters.map((doc) => doc.id)).size !== letters.length) {
    throw new Error('No se pudo completar el listado de cartas: páginas repetidas.');
  }
  return letters;
}

export type KnowledgeDocumentDetail = KnowledgeDocument & { chunk_count: number };

/** Un documento por id. `null` si no existe (404); cualquier otro error se propaga. */
export type DeleteDocumentResult = { success: true } | { success: false; message: string };

/** Borra un documento de conocimiento (y sus fragmentos) tras confirmación en la UI. */
export async function deleteKnowledgeDocument(documentId: number): Promise<DeleteDocumentResult> {
  try {
    await researchRequest(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}`, { method: 'DELETE' });
    revalidatePath('/knowledge');
    return { success: true };
  } catch (error) {
    console.error('deleteKnowledgeDocument error:', error);
    return { success: false, message: error instanceof Error ? await backendMessageForRequest(error.message) : 'No se pudo eliminar el documento.' };
  }
}

/** Borra una colección VACÍA de conocimiento tras confirmación en la UI. El backend responde 409 si aún tiene documentos. */
export async function deleteKnowledgeCollection(collectionId: number): Promise<DeleteDocumentResult> {
  try {
    await researchRequest(`/api/knowledge/collections/${assertPositiveInt(collectionId, 'collectionId')}`, { method: 'DELETE' });
    revalidatePath('/knowledge');
    return { success: true };
  } catch (error) {
    console.error('deleteKnowledgeCollection error:', error);
    return { success: false, message: error instanceof Error ? await backendMessageForRequest(error.message) : 'No se pudo eliminar la colección.' };
  }
}

export async function getKnowledgeDocument(documentId: number): Promise<KnowledgeDocumentDetail | null> {
  try {
    return await researchRequest<KnowledgeDocumentDetail>(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}`, { retryOnTimeout: false });
  } catch (error) {
    if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR' && error.statusCode === 404) return null;
    throw error;
  }
}

/** Una pagina de fragmentos (orden de lectura) sin tope silencioso: el total viene de `chunk_count`. */
export async function getKnowledgeDocumentChunkPage(documentId: number, offset: number, limit: number) {
  const id = assertPositiveInt(documentId, 'documentId');
  return researchRequest<KnowledgeChunk[]>(`/api/knowledge/documents/${id}/chunks?limit=${Math.min(Math.max(1, limit), 100)}&offset=${Math.max(0, offset)}`, { retryOnTimeout: false });
}

export async function getKnowledgeDocumentChunks(documentId: number | null) {
  if (!documentId) return [];
  const id = assertPositiveInt(documentId, 'documentId');
  // Leer completa: paginar hasta agotar en vez de cortar en silencio a
  // 300 fragmentos (una tesis larga se leía truncada sin aviso). Oleadas
  // paralelas de paginateAll con su guarda de página repetida; el tope de
  // 10.000 se impone DURANTE la paginación (maxItems): en cuanto una
  // página lo supera, error explícito sin seguir descargando el documento
  // entero para rechazarlo al final, y nunca se pide un offset > 10.000.
  return paginateAll(
    (offset) => researchRequest<KnowledgeChunk[]>(
      `/api/knowledge/documents/${id}/chunks?limit=1000&offset=${offset}`,
      { retryOnTimeout: false },
    ),
    1000,
    (chunk) => String(chunk.id),
    {
      maxItems: 10_000,
      maxItemsMessage: 'No se pudo completar la lectura del documento: supera los 10.000 fragmentos.',
      repeatedPageMessage: 'No se pudo completar la lectura del documento: páginas repetidas.',
    },
  );
}

export async function installKnowledgeDefaults() {
  await researchRequest('/api/knowledge/collections/defaults', { method: 'POST' });
  revalidatePath('/knowledge');
}

export async function createKnowledgeCollection(formData: FormData) {
  await researchRequest('/api/knowledge/collections', {
    method: 'POST',
    body: JSON.stringify({
      name: required(formData, 'name', 'Name'),
      description: String(formData.get('description') ?? '').trim(),
      collection_type: String(formData.get('collection_type') ?? 'custom').trim() || 'custom',
    }),
  });
  revalidatePath('/knowledge');
}

export async function uploadKnowledgeDocument(formData: FormData) {
  const file = formData.get('file');
  if (!(file instanceof File) || file.size === 0) {
    throw new ValidationError('Selecciona un documento no vacío', 'file');
  }
  for (const key of ['collection_id', 'author', 'source_url', 'publication_date', 'ticker', 'version_of_document_id']) {
    if (!String(formData.get(key) ?? '').trim()) formData.delete(key);
  }
  const visibility = String(formData.get('visibility') ?? 'tenant_private');
  const shareConfirm = String(formData.get('share_confirm') ?? '');
  const priceRaw = String(formData.get('price_eur') ?? '').trim();
  formData.delete('price_eur');
  formData.delete('share_confirm');
  let priceCents: number | null = null;
  if (priceRaw) {
    // CT-02: mismo parser es-ES que Comunidad. El replace+Number anterior
    // leia «1.000» como 1,00 € (1000x menor) y «1.000,50» como NaN.
    const parsed = parsePriceEurToCents(priceRaw, await requestLocale());
    if (!parsed.ok) {
      // El motivo EXACTO del parser (decimales de más, supera el máximo,
      // no es un número), no un rango genérico que no dice qué corregir.
      throw new ValidationError(parsed.error, 'price_eur');
    }
    priceCents = parsed.value;
  }
  if (visibility === 'community') {
    if (shareConfirm !== '1') {
      throw new ValidationError('Confirma que quieres compartirla con la comunidad.', 'share_confirm');
    }
    // De pago: sube privada y se comparte con precio en el mismo paso,
    // sin ventana en la que la tesis de pago sea pública gratis.
    if (priceCents) formData.set('visibility', 'tenant_private');
  } else if (priceCents) {
    throw new ValidationError('El precio solo aplica si compartes con la comunidad.', 'price_eur');
  }
  let result: { knowledge_document_id?: number; status?: string };
  try {
    result = await researchRequest<typeof result>(
      '/api/knowledge/documents/upload', { method: 'POST', body: formData, timeoutMs: 50_000 },
    );
  } catch (error) {
    if (error instanceof AppError && error.code === 'RESEARCH_API_ERROR' && error.statusCode === 409
      && (error.cause as { domainCode?: string } | undefined)?.domainCode === 'knowledge_upload_duplicate') {
      throw new ValidationError('El documento ya existe', 'duplicate_upload');
    }
    throw error;
  }
  // Compatibilidad con motores que todavía confirman duplicados con 200.
  if (result?.status === 'duplicate') throw new ValidationError('El documento ya existe', 'duplicate_upload');
  if (visibility === 'community' && priceCents && result?.knowledge_document_id) {
    await researchRequest(`/api/knowledge/documents/${result.knowledge_document_id}/visibility`, {
      method: 'PATCH',
      body: JSON.stringify({ visibility: 'community', price_cents: priceCents }),
    });
  }
  revalidatePath('/knowledge');
  revalidatePath('/comunidad');
}

/** Resultado de una mutacion de formulario con validacion de negocio. */
export type FormMutationResult =
  | { ok: true }
  | { ok: false; cause: 'validation'; message: string };

/** @deprecated Alias de compatibilidad; usa FormMutationResult. */
export type KnowledgeMutationResult = FormMutationResult;

/**
 * Las validaciones de formulario de la Biblioteca vuelven como RESULTADO,
 * no como throw: en produccion Next enmascara el error lanzado por una
 * server action (mensaje generico + digest) y MutationForm lo clasificaba
 * como motor caido («El motor de analisis no responde…») cuando el problema
 * era el propio formulario (documento sin elegir, nombre vacio). El
 * ValidationError trae `field`; el mensaje en español se decide aqui, en
 * servidor, sin tocar los literales lanzados (contrato del carril B:
 * createAlertResult). El resto de fallos (motor caido, sesion, redirect)
 * sigue lanzando para que el cliente ofrezca reintentar o navegue.
 */
async function formMutationResult(
  action: () => Promise<unknown>,
  fieldMessages: Record<string, string>,
  // CT-02: campos cuyo ValidationError.message YA es un literal seguro en
  // español decidido en servidor (el motivo exacto del parser de precio).
  // Para esos campos el motivo viaja tal cual en el resultado tipado; un
  // rango genérico («entre 0,01 € y 1.000 €») no dice qué corregir.
  safeMessageFields: readonly string[] = [],
): Promise<FormMutationResult> {
  try {
    await action();
    return { ok: true };
  } catch (error) {
    if (isNextRedirectError(error)) throw error;
    if (error instanceof ValidationError) {
      const field = error.field ?? '';
      const message =
        (safeMessageFields.includes(field) && error.message)
        || fieldMessages[field]
        || 'Revisa el formulario: falta un campo obligatorio.';
      return { ok: false, cause: 'validation', message };
    }
    throw error;
  }
}

export async function uploadKnowledgeDocumentResult(formData: FormData): Promise<KnowledgeMutationResult> {
  const t = createTranslator(await requestLocale());
  return formMutationResult(() => uploadKnowledgeDocument(formData), {
    duplicate_upload: t('knowledge.duplicateUpload'),
    file: 'Elige un documento para subir.',
    price_eur: 'El precio debe estar entre 0,01 € y 1.000 €, y solo si compartes con la comunidad.',
    share_confirm: 'Confirma que quieres compartirla con la comunidad.',
  }, ['price_eur']);
}

/** Cambio de visibilidad/precio como resultado tipado: el formulario real
 *  (ShareThesisForm) no puede depender de que Next preserve el detalle de
 *  un error lanzado en producción (enmascarado documentado arriba), así que
 *  el motivo exacto del parser llega en el resultado. Los redirects y el
 *  resto de errores siguen lanzando. */
export async function setKnowledgeDocumentVisibilityResult(
  documentId: number, formData: FormData,
): Promise<FormMutationResult> {
  return formMutationResult(() => setKnowledgeDocumentVisibility(documentId, formData), {
    share_confirm: 'Confirma que quieres compartirla con la comunidad.',
  }, ['price_eur']);
}

/** Repo publico/privado de una tesis propia; el precio es solo declarado
 *  (preparado tras flag, sin cobro ni Stripe). */
export async function setKnowledgeDocumentVisibility(documentId: number, formData: FormData) {
  const visibility = String(formData.get('visibility') ?? 'tenant_private');
  const priceRaw = String(formData.get('price_eur') ?? '').trim();
  let price: number | null = null;
  if (priceRaw) {
    // CT-02: parser es-ES compartido con Comunidad («1.000» = mil euros,
    // no uno). Precio inválido no puede convertirse en «gratis» en silencio.
    const parsed = parsePriceEurToCents(priceRaw, await requestLocale());
    if (!parsed.ok) {
      throw new ValidationError(parsed.error, 'price_eur');
    }
    price = parsed.value;
  }
  if (visibility === 'community' && String(formData.get('share_confirm') ?? '') !== '1') {
    throw new ValidationError('Confirma que quieres compartirla con la comunidad.', 'share_confirm');
  }
  await researchRequest(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}/visibility`, {
    method: 'PATCH',
    body: JSON.stringify({ visibility, price_cents: visibility === 'community' ? price : null }),
  });
  revalidatePath('/knowledge');
  revalidatePath('/comunidad');
}

/** Tesis propias publicas de la comunidad (ultima version de cada autor).
 * Con total: la lista corta a 50 y sin declararlo parecía completa. */
export async function getCommunityTheses(): Promise<{
  items: KnowledgeDocument[]; total: number | null;
} | null> {
  try {
    // El tipo de transporte sigue el contrato publicado. La respuesta en
    // runtime también puede venir de un motor anterior que sólo enviaba la lista.
    // Presupuesto rapido sin reintento: sin el, esta lectura caia en el
    // global (15+1+8=24 s) y la seccion aparecia casi medio minuto
    // despues que el resto de Comunidad, sin esqueleto que lo anunciara.
    const data: unknown = await researchRequest<components['schemas']['CommunityLibraryThesesOut']>(
      '/api/knowledge/community/theses?limit=50',
      { fast: true, retryOnTimeout: false },
    );
    if (Array.isArray(data)) return { items: data, total: null };
    if (!data || typeof data !== 'object' || !('items' in data) || !Array.isArray(data.items)) return null;
    const candidate = 'total' in data ? data.total : undefined;
    const total = typeof candidate === 'number' && Number.isSafeInteger(candidate) && candidate >= data.items.length
      ? candidate : null;
    return { items: data.items, total };
  } catch (error) {
    if (isNextRedirectError(error)) throw error;
    console.error('getCommunityTheses error:', error);
    return null;
  }
}

/** Adoptar una tesis de la comunidad al Cerebro personal (suscrita a
 *  actualizaciones) o hacer fork como tesis propia editable. */
export async function adoptCommunityThesis(documentId: number, formData: FormData) {
  const fork = String(formData.get('fork') ?? '') === '1';
  await researchRequest(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}/adopt`, {
    method: 'POST',
    body: JSON.stringify({ fork, subscribe: !fork }),
  });
  revalidatePath('/knowledge');
  revalidatePath('/comunidad');
}

/** Trae la ultima version de una tesis adoptada y suscrita. */
export async function syncAdoptedThesis(documentId: number) {
  await researchRequest(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}/subscription/sync`, { method: 'POST' });
  revalidatePath('/knowledge');
}

/** El Cerebro contrasta la tesis subida (PER, noticias) con fuentes. */
export async function reviewUploadedThesis(documentId: number) {
  await researchRequest(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}/review`, { method: 'POST' });
  revalidatePath('/knowledge');
}

export async function createKnowledgeCollectionResult(formData: FormData): Promise<KnowledgeMutationResult> {
  return formMutationResult(() => createKnowledgeCollection(formData), {
    name: 'Ponle un nombre a la colección.',
  });
}

export async function reviseKnowledgePrincipleResult(principleId: number, formData: FormData): Promise<KnowledgeMutationResult> {
  return formMutationResult(() => reviseKnowledgePrinciple(principleId, formData), {
    principle: 'El principio no puede quedar vacío.',
    category: 'Indica la categoría del principio.',
  });
}

export type LibraryIndexBackfillResult =
  | { ok: true; documentsIndexed: number; chunksIndexed: number; chunksMissingAfter: number; errors: number; failedIds: string[]; alreadyRunning?: boolean }
  | { ok: false };

/**
 * Indexa un lote seguro de fragmentos pendientes (el botón del aviso de
 * Biblioteca). El backend acota documentos y fragmentos por llamada y no
 * borra el índice: repetir sigue donde quedó. Presupuesto de 50 s como
 * las corridas pesadas POST (un POST nunca se reintenta aquí); con el
 * global de 15 s el lote podía seguir en el motor mientras la UI ya
 * declaraba error y el reintento apilaba otro lote encima.
 */
export async function backfillLibraryIndex(excludeIds: string[] = []): Promise<LibraryIndexBackfillResult> {
  try {
    // Los que ya fallaron en esta pasada se apartan: sin eso encabezan
    // cada lote y los documentos de detrás no se intentan nunca.
    const exclude = excludeIds.filter((id) => /^(knowledge|document):\d+$/.test(id)).slice(0, 500);
    const query = exclude.length ? `?exclude=${encodeURIComponent(exclude.join(','))}` : '';
    const result = await researchRequest<{
      documents_indexed: number; chunks_indexed: number;
      chunks_missing_after: number; knowledge_chunks_missing_after?: number;
      errors: number; error_document_ids?: string[]; already_running?: boolean;
    }>(`/api/knowledge/index/backfill-missing${query}`, { method: 'POST', timeoutMs: 50_000 });
    revalidatePath('/knowledge');
    return {
      ok: true,
      documentsIndexed: result.documents_indexed,
      chunksIndexed: result.chunks_indexed,
      // Pendientes de Biblioteca, no del corpus entero: el % y los
      // pendientes de esta pantalla son de Biblioteca; mezclar filings
      // hacía que el progreso no cuadrara con el aviso. El campo total
      // solo cubre respuestas de un motor anterior.
      chunksMissingAfter: result.knowledge_chunks_missing_after ?? result.chunks_missing_after,
      errors: result.errors,
      failedIds: result.error_document_ids ?? [],
      // Otro lote del mismo tenant sigue en el motor (p. ej. el de una
      // pulsación cuyo cliente agotó los 50 s: el backend no lo cancela).
      // Sin propagarlo, el bucle lo leía como «lote sin progreso» y paraba
      // el drenaje con miles de pendientes aunque el lote vivo avanzara.
      alreadyRunning: result.already_running === true,
    };
  } catch (error) {
    console.error('backfillLibraryIndex error:', error);
    return { ok: false };
  }
}

export async function extractKnowledgePrinciples(documentId: number) {
  await researchRequest(`/api/knowledge/documents/${assertPositiveInt(documentId, 'documentId')}/extract-principles`, { method: 'POST' });
  revalidatePath('/knowledge');
}

export async function decideKnowledgePrinciple(
  principleId: number,
  action: 'approve' | 'reject',
) {
  await researchRequest(`/api/knowledge/principles/${assertPositiveInt(principleId, 'principleId')}/action`, {
    method: 'POST',
    body: JSON.stringify({ action, actor: 'user' }),
  });
  revalidatePath('/knowledge');
}

export async function mergeKnowledgePrinciple(principleId: number, canonicalId: number) {
  await researchRequest(`/api/knowledge/principles/${assertPositiveInt(principleId, 'principleId')}/action`, {
    method: 'POST',
    body: JSON.stringify({
      action: 'merge',
      actor: 'user',
      canonical_principle_id: canonicalId,
    }),
  });
  revalidatePath('/knowledge');
}

export async function reviseKnowledgePrinciple(principleId: number, formData: FormData) {
  await researchRequest(`/api/knowledge/principles/${assertPositiveInt(principleId, 'principleId')}`, {
    method: 'PUT',
    body: JSON.stringify({
      principle: required(formData, 'principle', 'Principle'),
      category: required(formData, 'category', 'Category'),
      application_conditions: csv(String(formData.get('application_conditions') ?? '')),
      exceptions: csv(String(formData.get('exceptions') ?? '')),
      actor: 'user',
    }),
  });
  revalidatePath('/knowledge');
}

export async function searchResearchLibrary(input: {
  query: string;
  ticker?: string;
  entityTypes?: string;
  sourceTypes?: string;
  docType?: string;
  docLang?: string;
  statuses?: string;
  collectionId?: number;
  dateFrom?: string;
  dateTo?: string;
  includeVector?: boolean;
}): Promise<UniversalSearchResponse> {
  if (!input.query.trim()) return { query: '', total: 0, retrieval: {}, results: [] };
  // Un solo intento con presupuesto realista y degradación solo cuando
  // el motor RECHAZÓ el trabajo (re-test 2026-12-20, índice ya al
  // 100 %: «nota»/autor devolvían la lista pero nunca los fragmentos,
  // ni reintentando). La búsqueda universal dura 15-36 s en el motor
  // (db_admission) y su statement_timeout es 20 s; el esquema anterior
  // (híbrida 5 s -> al vencer, segunda búsqueda léxica de 8 s) vencía
  // siempre en cliente y lanzaba un SEGUNDO FTS completo mientras el
  // motor seguía ejecutando el primero abandonado (no lo cancela):
  // dos ejecuciones idénticas compitiendo por el threadpool y la CPU
  // de la BD hacían vencer también la léxica, y el reintento manual
  // repetía el abanico sobre trabajo abandonado aún en vuelo. Ahora
  // la híbrida tiene 25 s (statement_timeout + pata vectorial acotada
  // + transporte) en paralelo a la lista, dentro del presupuesto de
  // página de 60 s, y un timeout propio o un 504 de pasarela NO
  // degradan: el trabajo puede seguir corriendo y duplicarlo es la
  // causa del fallo. Solo degrada a léxico (20 resultados, 15 s, tras
  // el Retry-After acotado) un 502/503 de admisión/pool, donde el
  // motor rechazó la petición sin ejecutarla. Errores de contrato
  // (400/401/403/404/409/422), el 429 y los fallos de red tampoco se
  // enmascaran degradando.
  const attempt = async (
    includeVector: boolean,
    pageSize: number,
    timeoutMs: number,
  ): Promise<UniversalSearchResponse> => {
    const raw = await researchRequest<UniversalSearchWire>('/api/search', {
      method: 'POST',
      timeoutMs,
      retryOnTimeout: false,
      body: JSON.stringify({
        query: input.query.trim(),
        ticker: input.ticker?.trim().toUpperCase() || null,
        entity_types: csv(input.entityTypes),
        source_types: csv(input.sourceTypes),
        document_types: csv(KNOWLEDGE_TYPE_FILTERS[input.docType ?? '']),
        document_language: input.docLang === 'es' || input.docLang === 'en' ? input.docLang : null,
        statuses: csv(input.statuses),
        collection_id: input.collectionId || null,
        date_from: input.dateFrom || null,
        date_to: input.dateTo || null,
        page_size: pageSize,
        include_vector: includeVector,
      }),
    });
    return toUniversalSearchResponse(raw);
  };
  let result: UniversalSearchResponse;
  if (input.includeVector === false) {
    result = await attempt(false, 30, 20_000);
  } else {
    try {
      result = await attempt(true, 30, 25_000);
    } catch (error) {
      const transientBusy = error instanceof AppError
        && error.code === 'RESEARCH_API_ERROR'
        && [502, 503].includes(error.statusCode);
      if (!transientBusy) throw error;
      // Retry-After corto de admisión/pool (1-2 s): esperarlo evita
      // lanzar el FTS contra la misma saturación que acaba de
      // rechazar la híbrida. Acotado a 2 s: un Retry-After largo es
      // una cola caída, no una espera, y el FTS puede responder ya.
      const retryAfterSeconds = error instanceof AppError
        && error.cause && typeof error.cause === 'object'
        && 'retryAfterSeconds' in error.cause
        ? Number((error.cause as { retryAfterSeconds?: unknown }).retryAfterSeconds)
        : NaN;
      if (Number.isFinite(retryAfterSeconds) && retryAfterSeconds > 0) {
        await new Promise((resolve) => setTimeout(
          resolve, Math.min(retryAfterSeconds, 2) * 1_000,
        ));
      }
      const lexical = await attempt(false, 20, 15_000);
      result = {
        ...lexical,
        retrieval: {
          ...lexical.retrieval,
          mode: 'lexical_only',
          degraded_from: 'hybrid_timeout',
        },
      };
    }
  }
  // Un backend anterior ignora campos que no reconoce. No mostrar resultados
  // sin filtrar bajo filtros activos durante una actualización escalonada.
  const wantedTypes = csv(KNOWLEDGE_TYPE_FILTERS[input.docType ?? '']).sort();
  const wantedLang = input.docLang === 'es' || input.docLang === 'en' ? input.docLang : null;
  const actualTypes = result.filters?.document_types;
  // Igual con el acotado de corpus/estado: Biblioteca pide solo
  // fragmentos listos y un motor que no lo confirme no puede colar
  // filings ni documentos a medias en esa pantalla.
  const wantedEntities = [...new Set(csv(input.entityTypes))].sort();
  const wantedStatuses = [...new Set(csv(input.statuses))].sort();
  const echoMatches = (wanted: string[], actual: unknown) => !wanted.length
    || (Array.isArray(actual) && JSON.stringify(actual) === JSON.stringify(wanted));
  if ((wantedTypes.length && (!Array.isArray(actualTypes) || JSON.stringify(actualTypes) !== JSON.stringify(wantedTypes)))
    || (wantedLang && result.filters?.document_language !== wantedLang)
    || !echoMatches(wantedEntities, result.filters?.entity_types)
    || !echoMatches(wantedStatuses, result.filters?.statuses)) {
    throw new Error('El motor de búsqueda no confirmó los filtros de Biblioteca.');
  }
  return result;
}

function criteriaFromForm(formData: FormData): ScreenCriterion[] {
  const criteria: ScreenCriterion[] = [];
  // Crear ofrece 3; editar renderiza tantos como tenga el filtro guardado
  // (un filtro importado con 5 criterios no debe perder 2 al guardarlo).
  // Sin tope fijo: se leen los huecos presentes en el formulario, para que
  // un filtro con más criterios que el tope anterior no se truncara en
  // silencio al guardarlo.
  let maxIndex = 1;
  for (const key of formData.keys()) {
    const match = /^(?:left|right)_(\d+)$/.exec(key);
    if (match) maxIndex = Math.max(maxIndex, Number(match[1]));
  }
  for (let index = 1; index <= maxIndex; index += 1) {
    const suffix = index === 1 ? '' : `_${index}`;
    const left = String(formData.get(`left${suffix}`) ?? '').trim();
    const right = String(formData.get(`right${suffix}`) ?? '').trim();
    if (!left && !right) continue;
    if (!left || !right) throw new ValidationError('Completa el valor izquierdo y el derecho de cada criterio', `left${suffix}`);
    const operator = String(formData.get(`operator${suffix}`) ?? '>=') as ScreenCriterion['operator'];
    criteria.push({ left, operator, right });
  }
  if (!criteria.length) throw new ValidationError('Añade al menos un criterio', 'left');
  return criteria;
}

export async function getScreenerWorkspace() {
  const [metrics, screens] = await Promise.all([
    researchRequest<CustomMetric[]>('/api/screeners/custom-metrics'),
    researchRequest<SavedScreen[]>('/api/screeners/screens'),
  ]);
  return { metrics, screens };
}

// A11 (vivo, «Mis filtros» no cambia de vista): la lista de filtros
// guardados vivía detrás de la misma lectura que el constructor y las
// métricas; si el motor tardaba, la sección entera quedaba en esqueleto
// y el ancla #filtros-guardados ni existía. Lecturas separadas para que
// cada sección resuelva (o declare vacío/error) por su cuenta.
export async function getScreenerMetrics(): Promise<CustomMetric[]> {
  return researchRequest<CustomMetric[]>('/api/screeners/custom-metrics');
}

export async function getSavedScreens(): Promise<SavedScreen[]> {
  return researchRequest<SavedScreen[]>('/api/screeners/screens');
}

export async function createCustomMetric(formData: FormData) {
  await researchRequest('/api/screeners/custom-metrics', {
    method: 'POST',
    body: JSON.stringify({
      metric_key: required(formData, 'metric_key', 'Metric key'),
      name: required(formData, 'name', 'Name'),
      formula: required(formData, 'formula', 'Formula'),
      unit: String(formData.get('unit') ?? 'decimal').trim() || 'decimal',
      description: String(formData.get('description') ?? '').trim(),
    }),
  });
  revalidatePath('/screener');
}

function universeFromForm(formData: FormData): 'all' | 'watchlist' {
  return formData.get('universe') === 'watchlist' ? 'watchlist' : 'all';
}

export async function createSavedScreen(formData: FormData) {
  await researchRequest('/api/screeners/screens', {
    method: 'POST',
    body: JSON.stringify({
      name: required(formData, 'name', 'Name'),
      description: String(formData.get('description') ?? '').trim(),
      criteria: criteriaFromForm(formData),
      ranking_formula: String(formData.get('ranking_formula') ?? '').trim() || null,
      ranking_direction: String(formData.get('ranking_direction') ?? 'desc'),
      alerts_enabled: formData.get('alerts_enabled') === 'on',
      universe: universeFromForm(formData),
    }),
  });
  revalidatePath('/screener');
}

export async function updateSavedScreen(formData: FormData) {
  const id = assertPositiveInt(Number(formData.get('screen_id')), 'screen_id');
  await researchRequest(`/api/screeners/screens/${id}`, {
    method: 'PUT',
    body: JSON.stringify({
      name: required(formData, 'name', 'Nombre'),
      description: String(formData.get('description') ?? ''),
      // La UI edita con los mismos campos visuales que crear (left/operator/
      // right por criterio); criteria_json queda solo como compatibilidad
      // para clientes antiguos, ya no se le enseña JSON en crudo al usuario.
      criteria: formData.get('criteria_json')
        ? JSON.parse(required(formData, 'criteria_json', 'Criterios'))
        : criteriaFromForm(formData),
      ranking_formula: String(formData.get('ranking_formula') ?? '').trim() || null,
      ranking_direction: String(formData.get('ranking_direction') ?? 'desc'),
      alerts_enabled: formData.get('alerts_enabled') === 'on',
      universe: universeFromForm(formData),
    }),
  });
  revalidatePath('/screener');
}

export async function deleteSavedScreen(formData: FormData) {
  if (formData.get('confirm') !== 'on') throw new Error('Confirma que quieres eliminar el filtro.');
  const id = assertPositiveInt(Number(formData.get('screen_id')), 'screen_id');
  await researchRequest(`/api/screeners/screens/${id}`, { method: 'DELETE' });
  revalidatePath('/screener');
}

export async function getScreenerMetricCoverage(): Promise<string[] | null> {
  // Names with data for at least one company; null when the engine cannot
  // answer, so the UI keeps its full static suggestion list instead of
  // offering nothing.
  try {
    const payload = await researchRequest<components['schemas']['ScreenerMetricCoverageOut']>('/api/screeners/metric-coverage');
    return Array.isArray(payload.metrics_with_data) ? payload.metrics_with_data : null;
  } catch {
    return null;
  }
}

export async function runAdHocScreen(input: {
  left: string;
  operator: ScreenCriterion['operator'];
  right: string;
  rankingFormula?: string;
  rankingDirection?: 'asc' | 'desc';
  universe?: 'all' | 'watchlist';
}): Promise<ScreenResult | null> {
  if (!input.left || !input.right) return null;
  return researchRequest('/api/screeners/run', {
    method: 'POST',
    body: JSON.stringify({
      criteria: [{ left: input.left, operator: input.operator, right: input.right }],
      ranking_formula: input.rankingFormula || null,
      ranking_direction: input.rankingDirection ?? 'desc',
      universe: input.universe === 'watchlist' ? 'watchlist' : 'all',
    }),
  });
}

export async function runSavedScreen(screenId: number): Promise<ScreenResult> {
  return researchRequest(`/api/screeners/screens/${assertPositiveInt(screenId, 'screenId')}/run`, { method: 'POST' });
}

export async function getFinancialTerminal(
  ticker: string,
  input: { metrics?: string; years?: number; periodicity?: string } = {},
): Promise<FinancialTerminal> {
  const params = new URLSearchParams({
    years: String(input.years ?? 10),
    periodicity: input.periodicity ?? 'annual',
  });
  if (input.metrics?.trim()) params.set('metrics', input.metrics.trim());
  return researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/financial-terminal?${params}`);
}

export async function getDriverAssumptions(ticker: string): Promise<DriverAssumption[]> {
  return researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/driver-assumptions`);
}

export async function createDriverAssumption(ticker: string, formData: FormData) {
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/driver-assumptions`, {
    method: 'POST',
    body: JSON.stringify({
      driver_key: required(formData, 'driver_key', 'Driver'),
      fiscal_year: Number(required(formData, 'fiscal_year', 'Fiscal year')),
      scenario: String(formData.get('scenario') ?? 'base'),
      value: localizedFormNumber(formData, 'value', 'El valor', { required: true }),
      source: required(formData, 'source', 'Source'),
      confidence: localizedFormNumber(formData, 'confidence', 'La confianza', { min: 0, max: 1 }) ?? 1,
      rationale: required(formData, 'rationale', 'Rationale'),
      user_override: true,
    }),
  });
  revalidatePath(`/research/${ticker.toUpperCase()}/driver-assumptions`);
  revalidatePath(`/research/${ticker.toUpperCase()}`);
}

export async function getDecisionLessons(ticker: string) {
  const normalized = encodeURIComponent(ticker.toUpperCase());
  const [lessons, taxonomy] = await Promise.all([
    researchRequest<DecisionLesson[]>(`/api/companies/${normalized}/decision-lessons`),
    researchRequest<{ taxonomy: string[] }>(`/api/companies/${normalized}/decision-lessons/taxonomy`),
  ]);
  return { lessons, taxonomy: taxonomy.taxonomy };
}

export async function proposeDecisionLessons(ticker: string) {
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/decision-lessons/propose`, { method: 'POST' });
  revalidatePath(`/research/${ticker.toUpperCase()}/decision-lessons`);
}

export async function updateDecisionLesson(ticker: string, lessonId: number, formData: FormData) {
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/decision-lessons/${assertPositiveInt(lessonId, 'lessonId')}`, {
    method: 'PUT',
    body: JSON.stringify({
      taxonomy: required(formData, 'taxonomy', 'Taxonomy'),
      cause: required(formData, 'cause', 'Cause'),
      error: required(formData, 'error', 'Error'),
      lesson: required(formData, 'lesson', 'Lesson'),
      future_application: required(formData, 'future_application', 'Future application'),
    }),
  });
  revalidatePath(`/research/${ticker.toUpperCase()}/decision-lessons`);
}

export async function decideDecisionLesson(ticker: string, lessonId: number, action: 'approve' | 'reject') {
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/decision-lessons/${assertPositiveInt(lessonId, 'lessonId')}/action`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  });
  revalidatePath(`/research/${ticker.toUpperCase()}/decision-lessons`);
}

export async function getManagementCredibility(ticker: string): Promise<ManagementCredibility> {
  return researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/management-credibility`);
}

export async function createManagementPromise(ticker: string, formData: FormData) {
  const target = localizedFormNumber(formData, 'target_value', 'El valor objetivo');
  const sourceDocument = String(formData.get('source_document_id') ?? '').trim();
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/management-credibility/promises`, {
    method: 'POST',
    body: JSON.stringify({
      promise: required(formData, 'promise', 'Promise'),
      promise_date: required(formData, 'promise_date', 'Promise date'),
      expected_period: required(formData, 'expected_period', 'Expected period'),
      metric: String(formData.get('metric') ?? '').trim() || null,
      operator: String(formData.get('operator') ?? '').trim() || null,
      target_value: target,
      unit: String(formData.get('unit') ?? '').trim() || null,
      source_document_id: sourceDocument ? Number(sourceDocument) : null,
    }),
  });
  revalidatePath(`/research/${ticker.toUpperCase()}/management-credibility`);
}

export async function importManagementCallClaims(ticker: string) {
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/management-credibility/import-call-claims`, { method: 'POST' });
  revalidatePath(`/research/${ticker.toUpperCase()}/management-credibility`);
}

export async function reconcileManagementCredibility(ticker: string) {
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/management-credibility/reconcile`, { method: 'POST' });
  revalidatePath(`/research/${ticker.toUpperCase()}/management-credibility`);
}

export async function updateManagementExplanation(ticker: string, promiseId: number, formData: FormData) {
  await researchRequest(`/api/companies/${encodeURIComponent(ticker.toUpperCase())}/management-credibility/promises/${assertPositiveInt(promiseId, 'promiseId')}/explanation`, {
    method: 'PUT',
    body: JSON.stringify({ explanation: required(formData, 'explanation', 'Explanation') }),
  });
  revalidatePath(`/research/${ticker.toUpperCase()}/management-credibility`);
}

export async function getPortfolioIntelligence(years = 5, benchmark?: string | null): Promise<PortfolioIntelligence> {
  const params = new URLSearchParams({ years: String(Math.max(1, Math.min(20, years))) });
  if (benchmark) params.set('benchmark', benchmark);
  return researchRequest(`/api/portfolio/intelligence?${params}`);
}

export type PortfolioRiskMatrix = components['schemas']['PortfolioRiskMatrixOut'];

/** GET /api/portfolio/risk-matrix — covarianza Ledoit-Wolf y contribución al riesgo por posición. */
export async function getPortfolioRiskMatrix(): Promise<PortfolioRiskMatrix> {
  return researchRequest('/api/portfolio/risk-matrix');
}

export async function getKnowledgeGraph(input: { nodeTypes?: string; ticker?: string; limit?: number } = {}): Promise<KnowledgeGraph> {
  const params = new URLSearchParams({ limit: String(Math.max(1, Math.min(500, input.limit ?? 120))) });
  if (input.nodeTypes?.trim()) params.set('node_types', input.nodeTypes.trim());
  if (input.ticker?.trim()) params.set('ticker', input.ticker.trim().toUpperCase());
  return researchRequest(`/api/knowledge-graph?${params}`);
}

export async function syncKnowledgeGraph() {
  await researchRequest('/api/knowledge-graph/sync', { method: 'POST' });
  revalidatePath('/knowledge-graph');
}

export async function getKnowledgeNeighborhood(nodeId: number, depth = 2): Promise<KnowledgeGraph> {
  return researchRequest(`/api/knowledge-graph/nodes/${assertPositiveInt(nodeId, 'nodeId')}/neighbors?depth=${Math.max(1, Math.min(4, depth))}`);
}

export async function createCustomMetricResult(formData: FormData): Promise<FormMutationResult> {
  return formMutationResult(() => createCustomMetric(formData), {
    metric_key: 'Dale una clave a la métrica (p. ej. margen_neto).',
    name: 'Ponle un nombre a la métrica.',
    formula: 'Escribe la fórmula de la métrica.',
  });
}

export async function createSavedScreenResult(formData: FormData): Promise<FormMutationResult> {
  return formMutationResult(() => createSavedScreen(formData), {
    name: 'Ponle un nombre al filtro.',
    criteria_json: 'Define al menos un criterio.',
    left: 'Cada criterio necesita los dos lados.',
    left_2: 'Cada criterio necesita los dos lados.',
    left_3: 'Cada criterio necesita los dos lados.',
  });
}

export async function updateSavedScreenResult(formData: FormData): Promise<FormMutationResult> {
  return formMutationResult(() => updateSavedScreen(formData), {
    name: 'Ponle un nombre al filtro.',
    // Editar puede traer más de 3 criterios: el aviso debe cubrirlos todos.
    ...Object.fromEntries(Array.from({ length: 24 }, (_, i) => [
      i === 0 ? 'left' : `left_${i + 1}`,
      'Cada criterio necesita los dos lados.',
    ])),
  });
}

export async function createDriverAssumptionResult(ticker: string, formData: FormData): Promise<FormMutationResult> {
  return formMutationResult(() => createDriverAssumption(ticker, formData), {
    driver_key: 'Elige el driver del supuesto.',
    fiscal_year: 'Indica el año fiscal.',
    source: 'Indica la fuente del supuesto.',
    rationale: 'Explica el porqué del supuesto.',
  });
}

export async function updateDecisionLessonResult(ticker: string, lessonId: number, formData: FormData): Promise<FormMutationResult> {
  return formMutationResult(() => updateDecisionLesson(ticker, lessonId, formData), {
    taxonomy: 'Elige la taxonomía de la lección.',
    cause: 'Describe la causa raíz.',
    error: 'Describe el error de decisión.',
    lesson: 'Escribe la lección duradera.',
    future_application: 'Indica cómo cambia las decisiones futuras.',
  });
}

export async function createManagementPromiseResult(ticker: string, formData: FormData): Promise<FormMutationResult> {
  return formMutationResult(() => createManagementPromise(ticker, formData), {
    promise: 'Escribe la promesa registrada.',
    promise_date: 'Indica la fecha de la promesa.',
    expected_period: 'Indica el periodo de cumplimiento esperado.',
  });
}

export async function updateManagementExplanationResult(ticker: string, promiseId: number, formData: FormData): Promise<FormMutationResult> {
  return formMutationResult(() => updateManagementExplanation(ticker, promiseId, formData), {
    explanation: 'Escribe la explicación.',
  });
}

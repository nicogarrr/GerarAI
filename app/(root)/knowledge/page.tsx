import { ArchivedThesisNotice } from '@/components/knowledge/ArchivedThesisNotice';
import { ExtractionRefresh } from '@/components/knowledge/ExtractionRefresh';
import { extractionFailureText, extractionResultText, hasDefaultCollections, noPrinciplesText } from '@/lib/knowledge/job-feedback';
import { groupPrinciples } from '@/lib/knowledge/principle-groups';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { markdownComponents } from '@/components/research/MarkdownComponents';
import { LibraryChat } from '../inversores/_components/LibraryChat';
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { libraryReference, matchesPassage, syncedThesisId } from '@/lib/knowledge/document-reference';
import { safeHttpUrl } from '@/lib/safe-http-url';
import { libraryDocumentHref } from '@/lib/knowledge/document-ticker';
import { BookOpen, Check, FileSearch, Library, Sparkles, UploadCloud, X } from 'lucide-react';

import { MutationForm } from '@/components/forms/MutationForm';
import { FileUploadInputLazy as FileUploadInput } from '@/components/forms/FileUploadInputLazy';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Textarea } from '@/components/ui/textarea';
import { PageHeader } from '@/components/ui/page-header';
import {
  searchResearchLibrary,
  createKnowledgeCollectionResult,
  decideKnowledgePrinciple,
  extractKnowledgePrinciples,
  getKnowledgeDocumentChunks,
  getKnowledgeDocumentChunkPage,
  getKnowledgeLibrary,
  getKnowledgeDocument,
  installKnowledgeDefaults,
  mergeKnowledgePrinciple,
  reviseKnowledgePrincipleResult,
  setKnowledgeDocumentTicker,
  syncAdoptedThesis,
  reviewUploadedThesis,
  uploadKnowledgeDocumentResult,
} from '@/lib/actions/research-tools.actions';
import BackendOffline from '@/components/system/BackendOffline';
import { DeleteCollectionButton } from '@/components/knowledge/DeleteCollectionButton';
import { DeleteDocumentButton } from '@/components/knowledge/DeleteDocumentButton';
import { ShareThesisForm, UploadVisibilityFields } from '@/components/knowledge/ShareThesisForm';
import { DocumentFreshness } from '@/components/knowledge/DocumentFreshness';
import { splitKnowledgeCollections } from '@/lib/knowledge/collection-counts';
import { KnowledgeDocumentsFilter, type KnowledgeLangFilter, type KnowledgeTypeFilter } from '@/components/knowledge/KnowledgeDocumentsFilter';
import { LibrarySearchForm } from '@/components/knowledge/LibrarySearchForm';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { LibraryIndexBackfillButton } from '@/components/knowledge/LibraryIndexBackfillButton';
import { AdvancedDetail, NextStep, PlainSummary } from '@/components/ui/experience-mode';
import { GroupedSearchResults } from '@/components/knowledge/GroupedSearchResults';
import { LibraryPagination } from '@/components/knowledge/LibraryPagination';
import { LIBRARY_PAGE_SIZE } from '@/lib/knowledge/library-search';
import { ThesisSyncFailures } from '@/components/knowledge/ThesisSyncFailures';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { formatDate, formatNumber, formatPercent } from '@/lib/format';
import { etiquetaValor } from '@/lib/labels';
import { getLocale, getT } from '@/lib/i18n/server';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';

import KnowledgeHubTabs from '@/components/knowledge/KnowledgeHubTabs';
import { KnowledgeTabLink } from '@/components/knowledge/KnowledgeTabLink';
import { KnowledgeCacheWriter } from '@/components/knowledge/KnowledgeCacheWriter';
import { KnowledgeCachedView } from '@/components/knowledge/KnowledgeCachedView';
import type { CachedKnowledgeLibrary } from '@/lib/knowledge/knowledge-cache';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('knowledge.metadataTitle'), description: t('knowledge.metadataDescription') };
}

const KNOWLEDGE_PAGE_SIZE = LIBRARY_PAGE_SIZE;

type PageProps = { searchParams: Promise<{ document?: string; thesis?: string; chunk?: string; index?: string; status?: string; tab?: string; documentOffset?: string; principleOffset?: string; principleCollection?: string; q?: string; collection?: string; docType?: string; docLang?: string; type?: string; ticker?: string; versionOf?: string; title?: string }> };

/** Pestañas de la página. El estado vive en la URL (?tab=): los disparadores
 *  son enlaces, así que la vista se puede compartir, recargar y usar sin
 *  JavaScript, y sólo se envía al cliente el panel activo. */
const TABS = {
  biblioteca: 'biblioteca',
  principios: 'principios',
  subir: 'subir',
} as const;

type TabKey = (typeof TABS)[keyof typeof TABS];

const TAB_LABELS: Record<TabKey, TranslationKey> = {
  biblioteca: 'knowledge.tabs.biblioteca',
  principios: 'knowledge.tabs.principios',
  subir: 'knowledge.tabs.subir',
};

function asTab(value: string | undefined): TabKey {
  return value === TABS.principios || value === TABS.subir ? value : TABS.biblioteca;
}

const PRINCIPLE_STATUS_LABELS: Record<string, TranslationKey> = {
  '': 'knowledge.principleStatus.all',
  proposed: 'knowledge.principleStatus.proposed',
  approved: 'knowledge.principleStatus.approved',
  rejected: 'knowledge.principleStatus.rejected',
  merged: 'knowledge.principleStatus.merged',
  superseded: 'knowledge.principleStatus.superseded',
};

/** Claves de diccionario para los estados persistidos por el backend */
const STATUS_LABELS: Record<string, TranslationKey> = {
  queued: 'knowledge.status.queued',
  running: 'knowledge.status.running',
  succeeded: 'knowledge.status.succeeded',
  failed: 'knowledge.status.failed',
  pending: 'knowledge.status.pending',
  processing: 'knowledge.status.processing',
  ready: 'knowledge.status.ready',
  no_text: 'knowledge.status.noText',
  not_searchable: 'knowledge.status.notSearchable',
  partially_searchable: 'knowledge.status.partiallySearchable',
  index_unknown: 'knowledge.status.indexUnknown',
  proposed: 'knowledge.status.proposed',
  approved: 'knowledge.status.approved',
  rejected: 'knowledge.status.rejected',
  merged: 'knowledge.status.merged',
  superseded: 'knowledge.status.superseded',
};

function label(value: string | null | undefined, t: TranslateFn): string {
  if (!value) return t('common.na');
  return Object.hasOwn(STATUS_LABELS, value) ? t(STATUS_LABELS[value]) : value.replaceAll('_', ' ');
}

/** Mismo vocabulario que el select de subida (KNOWLEDGE_DOCUMENT_TYPES del
 *  backend): la tabla y las tarjetas pintan la etiqueta, no la clave. */
const DOCUMENT_TYPE_LABELS: Record<string, TranslationKey> = {
  book: 'knowledge.documentTypes.book',
  fund_letter: 'knowledge.documentTypes.fundLetter',
  article: 'knowledge.documentTypes.article',
  paper: 'knowledge.documentTypes.paper',
  sector_report: 'knowledge.documentTypes.sectorReport',
  personal_note: 'knowledge.documentTypes.personalNote',
  third_party_thesis: 'knowledge.documentTypes.thirdPartyThesis',
  own_thesis: 'knowledge.documentTypes.ownThesis',
  historical_case: 'knowledge.documentTypes.historicalCase',
  personal_postmortem: 'knowledge.documentTypes.personalPostmortem',
};

function documentTypeLabel(value: string | null | undefined, t: TranslateFn): string {
  if (!value) return t('common.na');
  return Object.hasOwn(DOCUMENT_TYPE_LABELS, value) ? t(DOCUMENT_TYPE_LABELS[value]) : value.replaceAll('_', ' ');
}

/** Abre el explorador de un documento sin perder la página de la lista y
 *  saltando directamente a él (#fragmentos). */
type LibraryFilters = { docType: KnowledgeTypeFilter; docLang: KnowledgeLangFilter };

function filterParams(filters: LibraryFilters): Record<string, string> {
  return {
    ...(filters.docType !== 'all' ? { docType: filters.docType } : {}),
    ...(filters.docLang !== 'all' ? { docLang: filters.docLang } : {}),
  };
}

function documentReaderHref(id: number, offset: number, q = '', filters: LibraryFilters = { docType: 'all', docLang: 'all' }): string {
  const params = new URLSearchParams({
    document: String(id),
    ...(offset > 0 ? { documentOffset: String(offset) } : {}),
    ...(q ? { q } : {}),
    ...filterParams(filters),
  });
  return `/knowledge?${params}#fragmentos`;
}

/** Vuelve a la lista de documentos en la misma página en la que se estaba. */
function libraryListHref(offset: number, q = '', filters: LibraryFilters = { docType: 'all', docLang: 'all' }): string {
  const params = new URLSearchParams({ ...(offset > 0 ? { documentOffset: String(offset) } : {}), ...(q ? { q } : {}), ...filterParams(filters) });
  return `/knowledge${params.size ? `?${params}` : ''}#documentos`;
}

function statusTone(status: string) {
  if (status === 'approved' || status === 'ready') return 'border-teal-800 text-teal-300';
  if (status === 'rejected' || status === 'no_text' || status === 'not_searchable') return 'border-red-900 text-red-300';
  if (status === 'partially_searchable' || status === 'index_unknown') return 'border-gray-600 text-gray-300';
  return 'border-gray-700 text-gray-400';
}

export default async function KnowledgeLibraryPage({ searchParams }: PageProps) {
  const t = await getT();
  const locale = await getLocale();
  // Clave de la copia guardada (por usuario). Las acciones la resuelven
  // igual antes de llamar al backend, así que este orden no cambia el
  // comportamiento sin sesión: el mismo error se lanza, solo antes.
  const userId = (await requireAuthenticatedUser()).id;
  const query = await searchParams;
  const activeTab = asTab(query.tab);
  const ref = libraryReference(query);
  if (!ref || (ref.exact && activeTab !== TABS.biblioteca)) notFound();
  const selectedDocumentId = ref.document;
  const retryHref = selectedDocumentId ? libraryDocumentHref(selectedDocumentId)
    + (ref.thesis ? `&thesis=${ref.thesis}` : '')
    + (ref.chunk ? `&chunk=${ref.chunk}&index=${ref.index}#chunk-${ref.chunk}` : '#fragmentos') : '/knowledge';
  const documentOffset = Number.isSafeInteger(Number(query.documentOffset)) && Number(query.documentOffset) >= 0 ? Number(query.documentOffset) : 0;
  const principleOffset = Number.isSafeInteger(Number(query.principleOffset)) && Number(query.principleOffset) >= 0 ? Number(query.principleOffset) : 0;
  const principleCollection = Number.isSafeInteger(Number(query.principleCollection)) && Number(query.principleCollection) > 0 ? Number(query.principleCollection) : null;
  const searchQuery = (query.q ?? '').trim().slice(0, 200);
  const docType: KnowledgeTypeFilter = query.docType === 'letters' || query.docType === 'books' || query.docType === 'theses' ? query.docType : 'all';
  const docLang: KnowledgeLangFilter = query.docLang === 'es' || query.docLang === 'en' ? query.docLang : 'all';
  const libraryFilters: LibraryFilters = { docType, docLang };
  const hasLibraryFilters = docType !== 'all' || docLang !== 'all';
  // Una sola búsqueda: el mismo ?q= busca por título/autor/ticker
  // (getKnowledgeLibrary) Y dentro del texto de la Biblioteca. Ambas
  // salen en paralelo: en serie, la espera de la lista se sumaba a la
  // de los fragmentos y el banner tardaba ~8 s aunque cada llamada
  // cupiera en su presupuesto. El motor de texto va acotado a
  // fragmentos de Biblioteca listos: sin el acotado traía filings SEC
  // y demás corpus de empresas a esta pantalla, que no es «buscar en
  // todo» (eso vive en /search). Si el motor de texto falla, la lista
  // por título sigue pintando: nunca un crash de página por la
  // segunda búsqueda. Los filtros valen para ambos bloques. El catch
  // va pegado a la promesa para que un retorno anticipado por motor
  // caído no deje un rechazo sin manejar.
  // Principios y Subir no muestran fragmentos aunque la URL conserve ?q=.
  const textSearchPromise = activeTab === TABS.biblioteca && searchQuery
    ? searchResearchLibrary({
        query: searchQuery, docType, docLang,
        entityTypes: 'knowledge_chunk', statuses: 'ready',
      }).catch((error) => {
        console.error('[knowledge] text search failed, title search still shown', error);
        return null;
      })
    : null;
  // El lector de fragmentos tampoco espera a la lista entera: el id del
  // documento ya viene en la URL, así que la cadena documento ->
  // fragmentos sale en paralelo con la lista y la búsqueda de texto.
  // En serie eran tres fases (lista -> documento -> fragmentos) y, con
  // la cola de indexado saturando el motor, los fragmentos no llegaban
  // aunque cada llamada cupiera en su presupuesto: la pantalla quedaba
  // en el esqueleto con el aviso «Sin respuesta en 8 s» encima.
  // Los fragmentos sí esperan a validar el documento (identidad,
  // estado, versión de tesis e índice dentro de chunk_count): pedir el
  // pasaje antes de esa validación rompía la referencia exacta —se
  // leía el fragmento de una versión retirada/ajena o fuera de rango
  // aunque luego se descartara con 404— y gastaba motor saturado en
  // lecturas que nunca se iban a pintar. La validación es sobre la
  // respuesta del documento, no sobre la lista, así que el paralelismo
  // con la lista se conserva entero. Los resultados van envueltos
  // (ok/error) para que un retorno anticipado por motor caído no deje
  // rechazos sin manejar y para conservar la semántica de errores de
  // abajo (404 exacto, BackendOffline) tal cual.
  type ReaderResult<T> = { ok: true; value: T } | { ok: false; error: unknown };
  const settleReader = async <T,>(promise: Promise<T>): Promise<ReaderResult<T>> => {
    try {
      return { ok: true, value: await promise };
    } catch (error) {
      return { ok: false, error };
    }
  };
  const selectedDocumentPromise = selectedDocumentId !== null
    ? settleReader(getKnowledgeDocument(selectedDocumentId))
    : null;
  const chunksPromise = selectedDocumentPromise
    ? settleReader((async () => {
        const documentResult = await selectedDocumentPromise;
        if (!documentResult.ok || documentResult.value === null) return [];
        const document = documentResult.value;
        if (ref.exact && (document.id !== selectedDocumentId
          || document.status !== 'ready'
          || (ref.thesis && syncedThesisId(document) !== ref.thesis))) notFound();
        if (ref.chunk && ref.index !== null) {
          if (document.chunk_count != null && ref.index >= document.chunk_count) notFound();
          return getKnowledgeDocumentChunkPage(document.id, ref.index, 1);
        }
        return getKnowledgeDocumentChunks(document.id);
      })())
    : null;
  let library: Awaited<ReturnType<typeof getKnowledgeLibrary>>;
  try {
    library = await getKnowledgeLibrary({ documentOffset, principleOffset, status: query.status, principleCollection, q: searchQuery, docType, docLang });
  } catch (error) {
    if (isBackendUnavailableError(error)) {
      if (ref.exact) return <BackendOffline feature={t('knowledge.library')} retryHref={retryHref} />;
      // Motor caído: la biblioteca guardada (con su fecha) antes que el
      // error a pantalla completa; sin copia, el error honesto de siempre.
      // El lector de un documento concreto no tiene copia: sus fragmentos
      // no se guardan y ese fallo sigue en BackendOffline.
      return (
        <KnowledgeCachedView
          userId={userId}
          fallback={<BackendOffline feature={t('knowledge.library')} retryHref="/knowledge" />}
        />
      );
    }
    throw error;
  }
  const { collections, documents, principles, jobs } = library;
  const textSearch = textSearchPromise ? await textSearchPromise : null;
  const thesisSyncFailed = library.thesisSyncFailed ?? [];
  // Deep links resolve independently of the current page; 404 stays harmless.
  // Documento y fragmentos ya vienen en vuelo desde arriba (en paralelo
  // con la lista); aquí solo se recoge el resultado con la misma
  // semántica de errores que cuando se pedían en serie.
  let selectedDocument: Awaited<ReturnType<typeof getKnowledgeDocument>> = null;
  if (selectedDocumentPromise) {
    const result = await selectedDocumentPromise;
    if (!result.ok) {
      if (isBackendUnavailableError(result.error)) return <BackendOffline feature={t('knowledge.library')} retryHref={retryHref} />;
      throw result.error;
    }
    selectedDocument = result.value;
  }
  if (ref.exact && (!selectedDocument || selectedDocument.id !== selectedDocumentId
    || selectedDocument.status !== 'ready' || (ref.thesis && syncedThesisId(selectedDocument) !== ref.thesis))) notFound();
  let chunks: Awaited<ReturnType<typeof getKnowledgeDocumentChunks>> = [];
  if (selectedDocument !== null && chunksPromise) {
    if (ref.chunk && ref.index !== null
      && selectedDocument.chunk_count != null && ref.index >= selectedDocument.chunk_count) notFound();
    const result = await chunksPromise;
    if (!result.ok) {
      if (ref.exact && result.error instanceof Error && 'statusCode' in result.error && result.error.statusCode === 404) notFound();
      if (isBackendUnavailableError(result.error)) {
        return <BackendOffline feature={t('knowledge.library')} retryHref={retryHref} />;
      }
      throw result.error;
    }
    if (ref.chunk && ref.index !== null) {
      const [row] = result.value;
      if (!row || !matchesPassage(row, selectedDocument.id, ref.chunk, ref.index)) notFound();
      chunks = [row];
    } else {
      chunks = result.value;
    }
  }
  const selectedSourceUrl = safeHttpUrl(selectedDocument?.source_url);
  const visiblePrinciples = principles;
  const collectionNames = new Map(collections.map((collection) => [collection.id, collection.name]));
  const documentNames = new Map(documents.map((document) => [document.id, document.title]));
  const activeJobs = jobs.filter((job) => job.status === 'queued' || job.status === 'running');
  const collectionsWithCount = splitKnowledgeCollections(collections.map((collection) => ({
    collection,
    count: library.collectionCounts[String(collection.id)] ?? 0,
  })));
  // Reconciliación de contadores (auditoría 2026-12-17: 2.211 frente a
  // 2.212 documentos y 56 frente a 57 colecciones): la cifra principal
  // cuenta solo colecciones con documentos y la suma por colección deja
  // fuera los documentos sin colección, así que dos cifras correctas
  // parecían contradecirse. El pie de la cifra y la fila «Sin colección»
  // cierran ambas sumas contra el total anunciado. En el catálogo
  // compartido no hay recuento por colección: no se inventa la fila.
  const assignedDocuments = collectionsWithCount.nonEmpty.reduce((sum, entry) => sum + entry.count, 0);
  const unassignedDocuments = library.scope === 'shared' ? 0 : Math.max(library.documentTotal - assignedDocuments, 0);
  const collectionsCaption = library.scope === 'shared'
    ? t('knowledge.stats.ownScopeCaption')
    : collectionsWithCount.empty.length
      ? t(collectionsWithCount.empty.length === 1 ? 'knowledge.stats.collectionsCaptionOne' : 'knowledge.stats.collectionsCaptionOther', {
          total: formatNumber(collections.length, { maximumFractionDigits: 0 }, undefined, locale),
          empty: formatNumber(collectionsWithCount.empty.length, { maximumFractionDigits: 0 }, undefined, locale),
        })
      : null;
  // «Añadir documento» de una colección vacía llega con ?collection=<id> y
  // la pestaña Subir la trae preseleccionada; un id ajeno o caducado cae a
  // «Sin colección», nunca a una colección que no es del tenant.
  const uploadCollectionId = collections.some((collection) => String(collection.id) === query.collection)
    ? String(query.collection)
    : '';
  // Precarga de subida: desde la ficha de tesis (?type=own_thesis&ticker=X)
  // o «Nueva versión» de un documento (?versionOf=<id>). Solo valores con
  // forma válida; el backend vuelve a validar tenant, tipo y ticker.
  const UPLOAD_TYPES = ['book', 'fund_letter', 'article', 'paper', 'sector_report', 'personal_note', 'third_party_thesis', 'own_thesis', 'historical_case', 'personal_postmortem'];
  const uploadType = query.type && UPLOAD_TYPES.includes(query.type) ? query.type : 'book';
  const uploadTicker = query.ticker && /^[A-Za-z0-9.^=-]{1,32}$/.test(query.ticker) ? query.ticker.toUpperCase() : '';
  const uploadVersionOf = query.versionOf && /^\d+$/.test(query.versionOf) ? query.versionOf : '';
  const uploadTitle = (query.title ?? '').slice(0, 500);
  const latestJobByDocument = new Map<number, (typeof jobs)[number]>();
  jobs.forEach((job) => {
    if (job.entity_id && !latestJobByDocument.has(job.entity_id)) {
      latestJobByDocument.set(job.entity_id, job);
    }
  });

  // Tarjeta de principio reutilizable: la misma se pinta suelta y dentro
  // del desplegable de duplicados plegados, con sus acciones intactas.
  const renderPrinciple = (principle: (typeof principles)[number]) => (
    <article className="min-w-0 rounded-lg border border-gray-700/60 bg-surface-2/50 p-4 break-words" key={principle.id}>
      <div className="flex flex-wrap items-center gap-2"><Badge variant="outline" className={statusTone(principle.status)}>{label(principle.status, t)}</Badge><Badge variant="outline">{etiquetaValor(principle.category, locale)}</Badge><span className="text-sm text-gray-400">{t('knowledge.versionConfidence', { version: formatNumber(Number(principle.version), { maximumFractionDigits: 0 }, undefined, locale), confidence: formatPercent(Number(principle.confidence), { digits: 0 }, undefined, locale) })}</span></div>
      <h3 className="mt-3 font-semibold leading-6 text-gray-100">{principle.principle}</h3>
      <blockquote className="mt-3 border-l-2 border-teal-900 pl-3 text-sm italic leading-6 text-gray-400">{principle.exact_fragment}</blockquote>
      <div className="mt-3 text-sm text-gray-400">{documentNames.get(principle.knowledge_document_id) ?? t('knowledge.documentRef', { id: principle.knowledge_document_id })} · {t('knowledge.pageLabel', { page: principle.page_number === null || principle.page_number === undefined ? t('common.na') : formatNumber(principle.page_number, { maximumFractionDigits: 0 }, undefined, locale) })}</div>
      {principle.application_conditions.length ? <p className="mt-3 text-sm text-gray-300"><span className="font-semibold text-gray-400">{t('knowledge.applyWhen')}</span> {principle.application_conditions.join('; ')}</p> : null}
      {principle.exceptions.length ? <p className="mt-2 text-sm text-gray-300"><span className="font-semibold">{t('knowledge.exceptionsLabel')}</span> {principle.exceptions.join('; ')}</p> : null}
      {principle.semantic_duplicate_of_id ? <div className="mt-3 rounded border border-gray-700/60 bg-gray-800/20 p-2 text-xs text-gray-300">{t('knowledge.duplicateNotice', { id: principle.semantic_duplicate_of_id })}</div> : null}
      {principle.status === 'proposed' ? <div className="mt-4 flex flex-wrap gap-2"><MutationForm aria-label={t('knowledge.principleApproveFormAria', { principle: principle.principle })} action={decideKnowledgePrinciple.bind(null, principle.id, 'approve')} successMessage={t('knowledge.principleApproved')}><Button className="min-h-[44px]" size="sm" type="submit"><Check aria-hidden="true" className="h-4 w-4" />{t('knowledge.approve')}</Button></MutationForm><MutationForm aria-label={t('knowledge.principleRejectFormAria', { principle: principle.principle })} action={decideKnowledgePrinciple.bind(null, principle.id, 'reject')} successMessage={t('knowledge.principleRejected')}><Button className="min-h-[44px]" size="sm" type="submit" variant="outline"><X aria-hidden="true" className="h-4 w-4" />{t('knowledge.reject')}</Button></MutationForm>{principle.semantic_duplicate_of_id ? <MutationForm aria-label={t('knowledge.principleMergeFormAria', { principle: principle.principle })} action={mergeKnowledgePrinciple.bind(null, principle.id, principle.semantic_duplicate_of_id)} successMessage={t('knowledge.principleMerged')}><Button className="min-h-[44px]" size="sm" type="submit" variant="outline">{t('knowledge.mergeDuplicate')}</Button></MutationForm> : null}</div> : null}
      {['proposed', 'approved'].includes(principle.status) ? <details className="mt-4 border-t border-gray-800 pt-3"><summary className="cursor-pointer text-sm font-semibold uppercase text-gray-400">{t('knowledge.correctAsNew')}</summary><MutationForm aria-label={t('knowledge.principleReviseFormAria', { principle: principle.principle })} action={reviseKnowledgePrincipleResult.bind(null, principle.id)} className="mt-3 grid grid-cols-1 gap-2" successMessage={t('knowledge.revisionProposed')}><label className="grid gap-1 text-sm text-gray-300">{t('knowledge.principleLabel')}<Textarea className="min-h-[88px] w-full text-base md:text-sm" defaultValue={principle.principle} name="principle" required /></label><label className="grid gap-1 text-sm text-gray-300">{t('knowledge.categoryLabel')}<Input className="h-11 w-full" defaultValue={principle.category} name="category" required /></label><label className="grid gap-1 text-sm text-gray-300">{t('knowledge.conditionsPlaceholder')}<Input className="h-11 w-full" defaultValue={principle.application_conditions.join(', ')} name="application_conditions" placeholder={t('knowledge.conditionsPlaceholder')} /></label><label className="grid gap-1 text-sm text-gray-300">{t('knowledge.exceptionsPlaceholder')}<Input className="h-11 w-full" defaultValue={principle.exceptions.join(', ')} name="exceptions" placeholder={t('knowledge.exceptionsPlaceholder')} /></label><Button className="h-11 w-full sm:w-fit" size="sm" type="submit">{t('knowledge.createRevision')}</Button></MutationForm></details> : null}
    </article>
  );
  const principleGroups = groupPrinciples(visiblePrinciples);
  const queueSummary = library.principleQueueSummary;
  const queueStatusTotal = queueSummary
    ? Object.values(queueSummary.collection_counts).reduce((sum, n) => sum + n, 0) + queueSummary.without_collection_total
    : null;
  const queueCollections = queueSummary
    ? collections
        .map((collection) => ({ collection, count: queueSummary.collection_counts[String(collection.id)] ?? 0 }))
        .filter((entry) => entry.count > 0)
        .sort((a, b) => b.count - a.count)
    : [];
  const failedExtractionJobs = [...latestJobByDocument.values()].filter((job) => job.status === 'failed');

  // Copia guardada de la biblioteca para cuando el motor no responde: solo
  // los campos que pinta la vista de caché, con la fecha de esta lectura.
  // No se escribe durante una búsqueda ni con el filtro de principios: esa
  // página no ES la biblioteca. Ni cuando la lista de principios falló: el
  // snapshot no debe guardar una cifra de pendientes vacía. Los fragmentos
  // y los trabajos en curso no se guardan: son transitorios y el lector
  // necesita el motor.
  const cachedSnapshot: CachedKnowledgeLibrary = {
    collections: collections.map((collection) => ({
      id: collection.id,
      name: collection.name,
      count: library.collectionCounts[String(collection.id)] ?? 0,
    })),
    documents: documents.map((document) => ({
      id: document.id,
      title: document.title,
      author: document.author,
      publication_date: document.publication_date,
      document_type: document.document_type,
      status: document.status,
      display_status: document.display_status ?? null,
      collection_name: (document.collection_id ? collectionNames.get(document.collection_id) : null) ?? document.collection_name ?? null,
      ticker: document.ticker,
      ingested_at: document.ingested_at,
      chunk_count: document.chunk_count,
      rag_indexed_chunks: document.rag_indexed_chunks,
      stale: document.stale,
      stale_reference_date: document.stale_reference_date,
      shared: document.shared ?? false,
    })),
    documentTotal: library.documentTotal,
    documentOffset,
    proposedTotal: library.proposedTotal ?? 0, // solo se escribe el snapshot cuando los principios cargaron (el writer no renderiza con principlesError); el 0 es inalcanzable en la práctica.
    principles: principles.map((principle) => ({
      id: principle.id,
      principle: principle.principle,
      category: principle.category,
      status: principle.status,
      confidence: Number.isFinite(Number(principle.confidence)) ? Number(principle.confidence) : null,
      version: Number.isFinite(Number(principle.version)) ? Number(principle.version) : null,
      knowledge_document_id: principle.knowledge_document_id,
      page_number: principle.page_number,
    })),
    principleTotal: library.principleTotal,
    principleOffset,
    scope: library.scope ?? 'tenant',
    fetchedAt: new Date().toISOString(),
  };

  // Ancho de escritorio (W17): el tope max-w-7xl (1280 px) dejaba
  // ~300-500 px negros a la derecha a 1920 px. Por debajo de xl se
  // mantiene; a partir de xl el tope es 1600 px, el mismo que `.container`
  // y que el esqueleto de la ficha de research.
  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip md:pr-20">
      {!searchQuery && !hasLibraryFilters && !query.status && !principleCollection && !library.principlesError ? <KnowledgeCacheWriter snapshot={cachedSnapshot} userId={userId} /> : null}
      <KnowledgeHubTabs />
      <ExtractionRefresh active={activeJobs.length > 0} />
      <PageHeader
        kicker={t('knowledge.kicker')}
        title={t('knowledge.library')}
        description={t('knowledge.description')}
        actions={<div className="grid grid-cols-1 gap-2 sm:flex sm:flex-wrap">
          {activeTab !== TABS.biblioteca || !selectedDocument ? <LibraryChat scope="library" label={t('knowledge.askLibrary')} /> : null}
          <Button asChild className="h-11 w-full sm:w-auto" variant="outline"><Link href="/research">{t('research.indexTitle')}</Link></Button>
          <Button asChild className="h-11 w-full sm:w-auto" variant="outline"><Link href="/search"><FileSearch aria-hidden="true" className="h-4 w-4" />{t('knowledge.searchAll')}</Link></Button>
        </div>}
      />

      {/*
        Antes eran stats, jobs, dos formularios, tabla, explorador y curación de
        principios en un solo scroll de 8 secciones. Las pestañas separan las
        tres tareas (mirar la biblioteca / curar principios / subir) y el estado
        va en la URL, así que no hace falta JavaScript para cambiar de sección.
        `scroll={false}` en pestañas y filtros: cambiar de sección no devuelve
        al usuario al inicio de la página.
      */}
      <Tabs activationMode="manual" className="gap-4" value={activeTab}>
        <TabsList
          aria-label={t('knowledge.tabsAria')}
          className="h-auto border border-gray-700/80 bg-surface-2 pb-2 text-gray-400 sm:min-h-9 sm:pb-1"
          tabIndex={0}
        >
          {(['biblioteca', 'principios', 'subir'] as TabKey[]).map((key) => (
            <TabsTrigger
              asChild
              className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap"
              key={key}
              value={key}
            >
              <KnowledgeTabLink href={key === TABS.biblioteca ? '/knowledge' : `/knowledge?tab=${key}`} scroll={false}>{t(TAB_LABELS[key])}</KnowledgeTabLink>
            </TabsTrigger>
          ))}
        </TabsList>

        {activeTab === TABS.biblioteca ? (
        <TabsContent className="mt-2 space-y-6" value={TABS.biblioteca}>
      {/*
        Lectura primero: al abrir un documento («Fragmentos» o su título) el
        explorador aparece arriba del todo (#fragmentos), no al final de la
        pestaña tras cifras, colecciones y la lista entera, donde el enlace
        parecía no hacer nada. La lista va antes que las colecciones; los
        formularios de alta viven en «Subir».
      */}
      {selectedDocument ? (
        <section aria-labelledby="fragmentos-titulo" className="min-w-0 scroll-mt-24 rounded-xl border border-teal-900/50 bg-surface-1 p-4 sm:p-5" id="fragmentos">
          <div className="mb-4 flex items-center justify-between gap-3"><div><div className="flex flex-wrap items-center gap-2"><p className="text-xs font-semibold uppercase text-teal-300">{t('knowledge.explorerTitle')}</p>{selectedDocument.shared ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.sharedBadge')}</Badge> : null}</div><h2 className="text-lg font-semibold text-gray-100" id="fragmentos-titulo">{selectedDocument.title}</h2><DocumentFreshness chunkCount={selectedDocument.chunk_count} ingestedAt={selectedDocument.ingested_at} locale={locale} ragIndexedChunks={selectedDocument.rag_indexed_chunks} stale={selectedDocument.stale} staleReferenceDate={selectedDocument.stale_reference_date} t={t} /></div><Button asChild className="h-11" size="sm" variant="outline"><Link href={libraryListHref(documentOffset, searchQuery, libraryFilters)}>{t('knowledge.backToList')}</Link></Button></div>
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <span className="text-sm text-gray-300">
              {documentTypeLabel(selectedDocument.document_type, t)}
              {selectedDocument.publication_date ? ` · ${formatDate(selectedDocument.publication_date, undefined, undefined, locale)}` : ''}
            </span>
            {selectedSourceUrl ? (
              <a className="inline-flex min-h-11 items-center text-sm text-teal-300 underline underline-offset-2 hover:text-teal-200" href={selectedSourceUrl} rel="noreferrer" target="_blank">
                {t('knowledge.search.sourceLink')}
              </a>
            ) : null}
            {selectedDocument.status === 'ready' && chunks.length > 0 ? (
              <LibraryChat key={selectedDocument.id} scope="library" documentId={selectedDocument.id}
                documentTitle={selectedDocument.title} ticker={selectedDocument.ticker ?? undefined}
                thesisVersionId={syncedThesisId(selectedDocument) ?? undefined} label={t('knowledge.askLibrary')} />
            ) : null}
            {ref.chunk ? <Link className="inline-flex min-h-11 items-center text-sm text-teal-300 underline"
              href={`${libraryDocumentHref(selectedDocument.id)}${ref.thesis ? `&thesis=${ref.thesis}` : ''}#fragmentos`}>
              {t('knowledge.fragments')}
            </Link> : null}
          </div>
          <ArchivedThesisNotice documentType={selectedDocument.document_type} t={t} />
          {/* Conexión 10a: asociar el documento a una empresa lo muestra en su ficha. Vacío = quitar. */}
          {selectedDocument.shared ? (
            <p className="mb-4 text-sm text-teal-200/80">
              {t('knowledge.sharedReadOnlyHint')}
              {selectedDocument.ticker ? (
                <>
                  {' '}
                  <Link className="underline hover:text-teal-200" href={`/research/${encodeURIComponent(selectedDocument.ticker)}?view=fuentes`}>
                    {t('knowledge.viewInProfile', { ticker: selectedDocument.ticker })}
                  </Link>
                </>
              ) : null}
            </p>
          ) : (
            <MutationForm aria-label={t('knowledge.tickerFormAria')} action={setKnowledgeDocumentTicker.bind(null, selectedDocument.id)} className="mb-4 flex flex-wrap items-end gap-2" successMessage={t('knowledge.tickerSaved')}>
              <div className="min-w-[12rem] flex-1 sm:flex-none">
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-doc-ticker">{t('knowledge.tickerLabel')}</label>
                <Input autoCapitalize="characters" className="h-11 w-full uppercase" defaultValue={selectedDocument.ticker ?? ''} id="kw-doc-ticker" maxLength={32} name="ticker" placeholder={t('knowledge.tickerPlaceholder')} />
              </div>
              <Button className="h-11" size="sm" type="submit" variant="outline">{t('knowledge.tickerSave')}</Button>
              {selectedDocument.ticker ? <Link className="pb-3 text-xs text-teal-300 hover:text-teal-200" href={`/research/${encodeURIComponent(selectedDocument.ticker)}?view=fuentes`}>{t('knowledge.viewInProfile', { ticker: selectedDocument.ticker })}</Link> : null}
            </MutationForm>
          )}
          <div className="grid gap-3 md:max-h-[620px] md:overflow-y-auto md:pr-2">
            {chunks.map((chunk) => <article id={`chunk-${chunk.id}`} tabIndex={-1} className="min-w-0 scroll-mt-24 rounded-lg target:border-teal-400 border border-gray-700/60 bg-surface-2/50 p-4" key={chunk.id}><div className="mb-2 flex justify-between text-sm tabular-nums text-gray-400"><span>{t('knowledge.chunk', { n: formatNumber(Number(chunk.chunk_index) + 1, { maximumFractionDigits: 0 }, undefined, locale) })}</span><span>{t('knowledge.pageTokens', { page: chunk.page_number === null || chunk.page_number === undefined ? t('common.na') : formatNumber(chunk.page_number, { maximumFractionDigits: 0 }, undefined, locale), tokens: formatNumber(chunk.token_count, { maximumFractionDigits: 0 }, undefined, locale) })}</span></div><div className="min-w-0 text-sm leading-6 text-gray-300 [overflow-wrap:anywhere]"><ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{chunk.content}</ReactMarkdown></div></article>)}
            {!chunks.length ? <p className="text-sm text-gray-500">{t('knowledge.noChunks')}</p> : null}
          </div>
        </section>
      ) : null}
      {/* En móvil estrecho las cifras se apilan (texto grande, sin scroll
          horizontal ni columnas apretadas para quien usa poco el móvil);
          desde 480 px vuelven a la fila de tres. */}
      <section aria-label={t('knowledge.statsAria')} className="grid grid-cols-1 gap-2 min-[480px]:grid-cols-3 sm:gap-4">
        {[
          {
            label: t('knowledge.stats.collections'),
            // Solo cuentan las que tienen documentos; las vacías van
            // plegadas abajo. El pie reconcilia con el total de
            // colecciones para que 56 y 57 no parezcan dos verdades.
            value: collectionsWithCount.nonEmpty.length,
            caption: collectionsCaption,
            href: '#colecciones',
          },
          {
            label: t('knowledge.stats.documents'),
            value: library.documentTotal,
            caption: library.scope === 'shared' ? t('knowledge.stats.sharedScopeCaption') : null,
            href: '#documentos',
          },
          {
            label: t('knowledge.stats.pendingApproval'),
            value: library.proposedTotal,
            caption: library.scope === 'shared' ? t('knowledge.stats.ownScopeCaption') : null,
            // Callejón sin salida (A12): la cifra de pendientes pedía actuar
            // pero no llevaba a ningún sitio; los principios propuestos se
            // revisan en la pestaña Principios con el filtro «proposed».
            href: '/knowledge?tab=principios&status=proposed',
          },
        ].map((stat) => {
          const body = (
            <>
              <div className="text-sm font-semibold uppercase leading-tight tracking-wide text-gray-400">{stat.label}</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:mt-2 sm:text-2xl">{stat.value === null ? t('common.na') : formatNumber(Number(stat.value), { maximumFractionDigits: 0 }, undefined, locale)}</div>
              {stat.caption ? <div className="mt-1 text-sm text-gray-400">{stat.caption}</div> : null}
            </>
          );
          return 'href' in stat && stat.href ? (
            <Link href={stat.href} className="surface-card block min-w-0 rounded-xl border border-gray-700/60 bg-surface-1 p-3 transition-colors hover:border-teal-500/50 sm:p-4" key={stat.label}>
              {body}
            </Link>
          ) : (
            <div className="surface-card min-w-0 rounded-xl border border-gray-700/60 bg-surface-1 p-3 sm:p-4" key={stat.label}>
              {body}
            </div>
          );
        })}
      </section>

      {library.indexTotals && (library.indexTotals.pending_chunks > 0 || library.indexTotals.documents_without_text > 0 || library.indexTotals.documents_not_fully_searchable > 0) ? (
        <section role="status" data-testid="knowledge-index-pending" className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-3 text-sm text-gray-200">
          <div className="text-base font-semibold">{t('knowledge.indexPendingTitle')}</div>
          <PlainSummary className="mt-2 text-base leading-7 text-gray-200">{t('knowledge.indexPlainSummary')}</PlainSummary>
          <NextStep className="mt-1 text-base leading-7 text-gray-300">{t('knowledge.indexNextStep')}</NextStep>
          {/* Denominador y afectados sin doble conteo (auditoría
              9fb0e4cc): miles de fragmentos pendientes sin total no
              decían cuánto falta. documents_not_fully_searchable tiene
              fragmentos pendientes y documents_without_text no tiene
              ninguno: son conjuntos disjuntos y se suman. Estado
              honesto, sin prometer fecha de indexado. */}
          <AdvancedDetail title={t('knowledge.indexTechnicalDetail')} className="mt-2">
          <p className="mt-1 break-words text-base leading-7 text-gray-300">{t('knowledge.indexPendingBody', {
            // El % lo publica el backend (searchable_pct); el cálculo
            // local solo cubre respuestas viejas sin el campo. Sin
            // fragmentos pero con documentos sin texto es 0 %, no 100 %.
            pct: formatNumber(library.indexTotals.searchable_pct ?? (library.indexTotals.chunks > 0 ? Math.round(1000 * library.indexTotals.indexed_chunks / library.indexTotals.chunks) / 10 : (library.indexTotals.documents_without_text > 0 ? 0 : 100)), { maximumFractionDigits: 1 }, undefined, locale),
            indexed: formatNumber(library.indexTotals.indexed_chunks, { maximumFractionDigits: 0 }, undefined, locale),
            chunks: formatNumber(library.indexTotals.chunks, { maximumFractionDigits: 0 }, undefined, locale),
            pending: formatNumber(library.indexTotals.pending_chunks, { maximumFractionDigits: 0 }, undefined, locale),
            documents: formatNumber(library.indexTotals.documents_not_fully_searchable, { maximumFractionDigits: 0 }, undefined, locale),
            withoutText: formatNumber(library.indexTotals.documents_without_text, { maximumFractionDigits: 0 }, undefined, locale),
            affected: formatNumber(Math.min(library.indexTotals.documents_not_fully_searchable + library.indexTotals.documents_without_text, library.indexTotals.documents), { maximumFractionDigits: 0 }, undefined, locale),
            totalDocuments: formatNumber(library.indexTotals.documents, { maximumFractionDigits: 0 }, undefined, locale),
          })}</p>
          </AdvancedDetail>
          {/* Salida del aviso: sin boton, los pendientes solo se
              reparaban con un script de operador. Solo con fragmentos
              pendientes; los documentos sin texto no se indexan aqui. */}
          {library.indexTotals.pending_chunks > 0 ? (
            <LibraryIndexBackfillButton
              indexedChunks={library.indexTotals.indexed_chunks}
              totalChunks={library.indexTotals.chunks}
              pendingChunks={library.indexTotals.pending_chunks}
            />
          ) : null}
        </section>
      ) : null}

      {activeJobs.length ? (
        <section className="rounded-xl border border-gray-700/60 bg-gray-800/10 p-4 text-sm text-gray-200">
          <div className="font-semibold">{t('knowledge.jobsTitle')}</div><Link className="inline-flex min-h-11 items-center text-teal-300" href="/knowledge">{t('knowledge.jobsCheckStatus')}</Link>
          <div className="mt-2 grid gap-1 text-gray-300/80">
            {activeJobs.map((job) => (
              <div key={job.id}>{documentNames.get(job.entity_id ?? -1) ?? t('knowledge.jobDocument', { id: String(job.entity_id) })} · {label(job.status, t)}{job.progress_total ? ` · ${t('knowledge.jobBatch', { current: formatNumber(job.progress_current, { maximumFractionDigits: 0 }, undefined, locale), total: formatNumber(job.progress_total, { maximumFractionDigits: 0 }, undefined, locale) })}` : ''}</div>
            ))}
          </div>
        </section>
      ) : null}

      {failedExtractionJobs.length ? (
        <details className="rounded-xl border border-gray-700/60 bg-gray-800/10 p-4 text-sm text-gray-200" data-testid="knowledge-extraction-failed-group">
          <summary className="min-h-[44px] cursor-pointer font-semibold">
            {t('knowledge.extractionFailedGroupTitle', { count: failedExtractionJobs.length })}
          </summary>
          <p className="mt-1 text-gray-400">{t('knowledge.extractionFailedGroupBody')}</p>
          <ul className="mt-2 grid gap-2 text-gray-300">
            {failedExtractionJobs.map((job) => {
              const documentTitle = documentNames.get(job.entity_id ?? -1) ?? t('knowledge.jobDocument', { id: String(job.entity_id) });
              return (
                <li className="flex flex-wrap items-center gap-x-3 gap-y-1" key={job.id}>
                  {job.entity_id ? (
                    <Link className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-2 hover:text-teal-200" href={libraryDocumentHref(job.entity_id)}>{documentTitle}</Link>
                  ) : <span>{documentTitle}</span>}
                  <span>{extractionFailureText(job.error, t)}</span>
                  {/* Reintento aquí mismo: el documento puede no estar
                      en la página actual de la lista, así que depender
                      de su fila dejaba el fallo sin acción. */}
                  {job.entity_id ? (
                    <MutationForm aria-label={t('knowledge.extractFormAria', { title: documentTitle })} action={extractKnowledgePrinciples.bind(null, job.entity_id)} successMessage={t('knowledge.extractQueued')}>
                      <Button className="min-h-[44px]" size="sm" type="submit" variant="outline">{t('knowledge.retryExtraction')}</Button>
                    </MutationForm>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </details>
      ) : null}

      <ThesisSyncFailures jobs={thesisSyncFailed} locale={locale} t={t} />

      <section className="min-w-0 scroll-mt-24 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5" id="documentos">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <BookOpen aria-hidden="true" className="h-5 w-5 text-teal-300" />
          <h2 className="text-lg font-semibold text-gray-100">{t('knowledge.documents')}</h2>
          {library.scope === 'shared' ? (
            <Badge className="border-teal-700/60 text-teal-200" data-testid="knowledge-shared-badge" variant="outline">
              {t('knowledge.sharedLibraryBadge')}
            </Badge>
          ) : null}
        </div>
        {library.scope === 'shared' ? (
          <p className="mb-4 text-sm text-teal-200/80">{t('knowledge.sharedLibraryHint')}</p>
        ) : (
          <div className="mb-2" />
        )}
        <LibrarySearchForm docLang={docLang} docType={docType} locale={locale} query={searchQuery} t={t} total={library.documentSearch?.total ?? null} />
        {searchQuery && textSearch === null ? (
          <div data-testid="knowledge-fragment-search-error" className="mb-4 grid gap-2 rounded-lg border border-gray-700/60 bg-gray-800/20 p-3">
            <p role="alert" className="text-sm text-gray-200">{t('knowledge.search.passagesUnavailable')}</p>
            <ResearchRetryButton label={t('common.actions.retry')} className="min-h-11 justify-self-start rounded-md border border-gray-700 px-3 text-sm text-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-300 disabled:opacity-60" />
          </div>
        ) : null}
        <LibraryPagination offset={documentOffset} count={documents.length} total={library.documentSearch?.total ?? library.documentFilteredTotal ?? library.documentTotal} pageSize={KNOWLEDGE_PAGE_SIZE} href={(next) => `/knowledge?${new URLSearchParams({ tab: 'biblioteca', ...(next > 0 ? { documentOffset: String(next) } : {}), ...(searchQuery ? { q: searchQuery } : {}), ...filterParams(libraryFilters) })}`} ariaLabel={t('knowledge.pagesDocuments')} t={t} />
        {!documents.length && !library.documentSearch && !hasLibraryFilters ? <div className="py-2 text-sm text-gray-500"><p>{t('knowledge.emptyDocuments')}</p><Link className="mt-2 inline-flex min-h-[44px] items-center gap-2 rounded-md border border-teal-800 px-3 py-2 text-xs font-medium text-teal-300 hover:border-teal-600 hover:text-teal-200" href="/knowledge?tab=subir">{t('knowledge.uploadFirst')}</Link></div> : null}
        <KnowledgeDocumentsFilter
          activeType={docType}
          activeLang={docLang}
          hrefFor={(type, lang) => `/knowledge?${new URLSearchParams({ tab: 'biblioteca', ...(searchQuery ? { q: searchQuery } : {}), ...filterParams({ docType: type, docLang: lang }) })}#documentos`}
          clearHref={`/knowledge?${new URLSearchParams({ tab: 'biblioteca', ...(searchQuery ? { q: searchQuery } : {}) })}#documentos`}
          documentsAria={t('knowledge.documentsAria')}
          tableCaption={t('knowledge.tableCaption')}
          tableHeader={
            <thead className="text-sm uppercase tracking-wide text-gray-400">
              <tr>
                <th className="border-b border-gray-700/60 py-2 pr-4" scope="col">{t('knowledge.colDocument')}</th>
                <th className="border-b border-gray-700/60 py-2 pr-4" scope="col">{t('knowledge.colCollection')}</th>
                <th className="border-b border-gray-700/60 py-2 pr-4" scope="col">{t('knowledge.colType')}</th>
                <th className="border-b border-gray-700/60 py-2 pr-4" scope="col">{t('knowledge.colStatus')}</th>
                <th className="border-b border-gray-700/60 py-2 text-right" scope="col">{t('knowledge.colActions')}</th>
              </tr>
            </thead>
          }
          labels={{
            typeAria: t('knowledge.filters.typeAria'),
            langAria: t('knowledge.filters.langAria'),
            allTypes: t('knowledge.filters.allTypes'),
            letters: t('knowledge.filters.letters'),
            books: t('knowledge.filters.books'),
            theses: t('knowledge.filters.theses'),
            allLangs: t('knowledge.filters.allLangs'),
            langEs: t('knowledge.filters.langEs'),
            langEn: t('knowledge.filters.langEn'),
            emptyFiltered: t('knowledge.filters.emptyFiltered'),
            clearFilters: t('knowledge.filters.clearFilters'),
          }}
          items={documents.map((document) => {
            const job = latestJobByDocument.get(document.id);
            const busy = job?.status === 'queued' || job?.status === 'running';
            const resolvedCollection = (document.collection_id ? collectionNames.get(document.collection_id) : null) ?? document.collection_name ?? null;
            const desktopCollection = resolvedCollection
              ? resolvedCollection
              : document.shared
                ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.sharedLibraryBadge')}</Badge>
                : t('knowledge.noCollection');
            const mobileCollection = resolvedCollection
              ? <Badge variant="outline">{resolvedCollection}</Badge>
              : document.shared
                ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.sharedLibraryBadge')}</Badge>
                : <Badge variant="outline">{t('knowledge.noCollection')}</Badge>;
            return {
              id: document.id,
              documentType: document.document_type,
              language: document.language,
              desktopRow: (
                <tr className="border-b border-gray-800/60 transition-colors hover:bg-surface-2/40" key={document.id}>
                  <th className="py-3 pr-4 text-left text-sm font-normal" scope="row"><div className="flex flex-wrap items-center gap-2"><Link className="font-medium text-gray-200 hover:text-teal-200 hover:underline" href={documentReaderHref(document.id, documentOffset, searchQuery, libraryFilters)}>{document.title}</Link>{document.shared ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.sharedBadge')}</Badge> : null}{document.version ? <Badge variant="outline">{t('knowledge.versionBadge', { version: document.version })}</Badge> : null}{document.is_latest === false ? <Badge variant="outline">{t('knowledge.previousVersion')}</Badge> : null}{document.visibility === 'community' ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.communityBadge')}</Badge> : null}{document.adopted_from ? <Badge variant="outline">{t('knowledge.adoptedBadge', { version: document.adopted_from.version })}</Badge> : null}{document.forked_from ? <Badge variant="outline">{t('knowledge.forkedBadge', { version: document.forked_from.version })}</Badge> : null}{document.subscription?.update_available ? <Badge className="border-gray-600 text-gray-200" variant="outline">{t('knowledge.updateAvailable', { version: document.subscription.update_available.version })}</Badge> : null}</div><div className="text-sm text-gray-400">{document.author ?? t('knowledge.unknownAuthor')}{document.publication_date && formatDate(document.publication_date, undefined, '', locale) ? ` · ${formatDate(document.publication_date, undefined, undefined, locale)}` : ''}</div><DocumentFreshness chunkCount={document.chunk_count} ingestedAt={document.ingested_at} locale={locale} ragIndexedChunks={document.rag_indexed_chunks} stale={document.stale} staleReferenceDate={document.stale_reference_date} t={t} />{document.ticker ? <Link className="mt-1 inline-block text-xs font-medium text-teal-300 hover:text-teal-200" href={`/research/${encodeURIComponent(document.ticker)}?view=fuentes`}>{document.ticker}</Link> : null}</th>
                  <td className="py-3 pr-4 text-gray-400">{desktopCollection}</td>
                  <td className="py-3 pr-4 text-gray-400">{documentTypeLabel(document.document_type, t)}</td>
                  <td className="py-3 pr-4"><Badge className={statusTone(document.display_status ?? document.status)} variant="outline">{label(document.display_status ?? document.status, t)}</Badge></td>
                  <td className="py-3"><div className="flex flex-wrap justify-end gap-2"><Button asChild size="sm" variant="outline"><Link href={documentReaderHref(document.id, documentOffset, searchQuery, libraryFilters)}>{t('knowledge.fragments')}</Link></Button>{!document.shared ? <><MutationForm aria-label={t('knowledge.extractFormAria', { title: document.title })} action={extractKnowledgePrinciples.bind(null, document.id)} successMessage={t('knowledge.extractQueued')}><Button disabled={busy} size="sm" type="submit"><Sparkles aria-hidden="true" className="h-4 w-4" />{busy ? label(job?.status, t) : t('knowledge.extract')}</Button></MutationForm><details className="relative"><summary aria-label={t('knowledge.moreActions')} className="inline-flex min-h-11 cursor-pointer list-none items-center rounded-md border border-gray-700 px-3 text-sm text-gray-300 hover:text-gray-100 [&::-webkit-details-marker]:hidden">{t('knowledge.moreActions')}</summary><div className="absolute right-0 z-10 mt-1 grid gap-1 rounded-lg border border-gray-700 bg-surface-1 p-2 shadow-lg"><a className="inline-flex min-h-11 items-center rounded-md px-3 text-sm text-gray-200 hover:bg-surface-2" download href={`/api/knowledge/documents/${document.id}/download`}>{t('knowledge.downloadOriginal')}</a><Link className="inline-flex min-h-11 items-center rounded-md px-3 text-sm text-gray-200 hover:bg-surface-2" href={`/knowledge?tab=subir&versionOf=${document.id}&type=${document.document_type}${document.ticker ? `&ticker=${encodeURIComponent(document.ticker)}` : ''}&title=${encodeURIComponent(document.title)}`}>{t('knowledge.newVersion')}</Link>{document.document_type === 'own_thesis' ? <ShareThesisForm documentId={document.id} priceCents={document.monetization?.price_cents} visibility={document.visibility} /> : null}<MutationForm action={reviewUploadedThesis.bind(null, document.id)} successMessage={t('knowledge.uploadSuccess')}><Button className="h-11 w-full justify-start" size="sm" type="submit" variant="ghost">{t('knowledge.reviewThesis')}</Button></MutationForm>{document.subscription?.update_available ? <MutationForm action={syncAdoptedThesis.bind(null, document.id)} successMessage={t('knowledge.uploadSuccess')}><Button className="h-11 w-full justify-start" size="sm" type="submit" variant="ghost">{t('knowledge.syncUpdate')}</Button></MutationForm> : null}<DeleteDocumentButton documentId={document.id} title={document.title} /></div></details></> : null}</div>{extractionResultText(job, t) ? <p className="mt-1 max-w-xs text-right text-xs text-gray-400" role="status">{extractionResultText(job, t)}</p> : null}{document.review?.findings?.length ? <details className="mt-1 max-w-xs text-right text-xs text-gray-200"><summary className="cursor-pointer">{t('knowledge.reviewFindings', { count: document.review.findings.length })}</summary><ul className="mt-1 grid gap-1 text-left text-gray-300">{document.review.findings.map((finding, index) => <li key={index}>{finding.message}{finding.source?.url ? <> <a className="text-teal-300 underline" href={finding.source.url} rel="noreferrer" target="_blank">{finding.source.label ?? finding.source.title ?? 'Fuente'}</a></> : null}</li>)}</ul></details> : null}</td>
                </tr>
              ),
              mobileCard: (
                <article className="surface-card min-w-0 rounded-xl border border-gray-700/60 bg-surface-1/90 p-4 break-words" key={document.id}>
                  <Link className="flex min-h-[44px] min-w-0 items-center font-medium text-gray-200 hover:text-teal-200 hover:underline" href={documentReaderHref(document.id, documentOffset, searchQuery, libraryFilters)}>{document.title}</Link>
                  <div className="mt-1 text-sm text-gray-400">{document.author ?? t('knowledge.unknownAuthor')}{document.publication_date && formatDate(document.publication_date, undefined, '', locale) ? ` · ${formatDate(document.publication_date, undefined, undefined, locale)}` : ''}</div>
                  <DocumentFreshness chunkCount={document.chunk_count} ingestedAt={document.ingested_at} locale={locale} ragIndexedChunks={document.rag_indexed_chunks} stale={document.stale} staleReferenceDate={document.stale_reference_date} t={t} />
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {document.shared ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.sharedBadge')}</Badge> : null}
                    {document.version ? <Badge variant="outline">{t('knowledge.versionBadge', { version: document.version })}</Badge> : null}
                    {document.is_latest === false ? <Badge variant="outline">{t('knowledge.previousVersion')}</Badge> : null}
                    {document.visibility === 'community' ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.communityBadge')}</Badge> : null}
                    {document.subscription?.update_available ? <Badge className="border-gray-600 text-gray-200" variant="outline">{t('knowledge.updateAvailable', { version: document.subscription.update_available.version })}</Badge> : null}
                    {mobileCollection}
                    <Badge variant="outline">{documentTypeLabel(document.document_type, t)}</Badge>
                    <Badge className={statusTone(document.display_status ?? document.status)} variant="outline">{label(document.display_status ?? document.status, t)}</Badge>
                  </div>
                  {extractionResultText(job, t) ? <p className="mt-2 text-xs text-gray-400" role="status">{extractionResultText(job, t)}</p> : null}
                  <div className="mt-4 grid grid-cols-1 gap-2">
                    <Button asChild className="h-11 w-full" size="sm" variant="outline"><Link href={documentReaderHref(document.id, documentOffset, searchQuery, libraryFilters)}>{t('knowledge.fragments')}</Link></Button>
                    {!document.shared ? (
                      <>
                        <MutationForm aria-label={t('knowledge.extractFormAria', { title: document.title })} action={extractKnowledgePrinciples.bind(null, document.id)} successMessage={t('knowledge.extractQueued')}>
                          <Button className="h-11 w-full" disabled={busy} size="sm" type="submit"><Sparkles aria-hidden="true" className="h-4 w-4" />{busy ? label(job?.status, t) : t('knowledge.extract')}</Button>
                        </MutationForm>
                        <details><summary aria-label={t('knowledge.moreActions')} className="inline-flex min-h-11 cursor-pointer list-none items-center text-sm text-gray-400 hover:text-gray-200 [&::-webkit-details-marker]:hidden">{t('knowledge.moreActions')}</summary><div className="mt-2 grid gap-2"><a className="inline-flex h-11 items-center justify-center rounded-md border border-gray-700 px-3 text-sm text-gray-200" download href={`/api/knowledge/documents/${document.id}/download`}>{t('knowledge.downloadOriginal')}</a><Link className="inline-flex h-11 items-center justify-center rounded-md border border-gray-700 px-3 text-sm text-gray-200" href={`/knowledge?tab=subir&versionOf=${document.id}&type=${document.document_type}${document.ticker ? `&ticker=${encodeURIComponent(document.ticker)}` : ''}&title=${encodeURIComponent(document.title)}`}>{t('knowledge.newVersion')}</Link>{document.document_type === 'own_thesis' ? <ShareThesisForm documentId={document.id} priceCents={document.monetization?.price_cents} visibility={document.visibility} /> : null}<MutationForm action={reviewUploadedThesis.bind(null, document.id)} successMessage={t('knowledge.uploadSuccess')}><Button className="h-11 w-full" size="sm" type="submit" variant="outline">{t('knowledge.reviewThesis')}</Button></MutationForm>{document.subscription?.update_available ? <MutationForm action={syncAdoptedThesis.bind(null, document.id)} successMessage={t('knowledge.uploadSuccess')}><Button className="h-11 w-full" size="sm" type="submit" variant="outline">{t('knowledge.syncUpdate')}</Button></MutationForm> : null}<DeleteDocumentButton className="h-11 w-full" documentId={document.id} title={document.title} /></div></details>
                      </>
                    ) : null}
                  </div>
                </article>
              ),
            };
          })}
        />
      </section>

      {searchQuery && textSearch?.results.length ? (
        <GroupedSearchResults degraded={textSearch.retrieval?.degraded_from === 'hybrid_timeout'} locale={locale} query={searchQuery} results={textSearch.results} t={t} total={textSearch.total} />
      ) : null}
      <LibraryPagination offset={documentOffset} count={documents.length} total={library.documentSearch?.total ?? library.documentFilteredTotal ?? library.documentTotal} pageSize={KNOWLEDGE_PAGE_SIZE} href={(next) => `/knowledge?${new URLSearchParams({ tab: 'biblioteca', ...(next > 0 ? { documentOffset: String(next) } : {}), ...(searchQuery ? { q: searchQuery } : {}), ...filterParams(libraryFilters) })}`} ariaLabel={t('knowledge.pagesDocuments')} t={t} />

      <section className="surface-card min-w-0 scroll-mt-24 rounded-xl border border-gray-700/60 bg-surface-1 p-4 sm:p-5" id="colecciones">
        <h2 className="mb-3 font-semibold tracking-tight text-gray-100">{t('knowledge.stats.collections')}</h2>
        {/*
          Las vacías (p. ej. las 10 instaladas por defecto antes de subir
          nada) no compiten con las que tienen documentos: quedan plegadas
          bajo un desplegable, donde sigue estando su botón de borrado.
        */}
        {collections.length ? (
          <>
            {collectionsWithCount.nonEmpty.length ? (
              <ul className="grid gap-2 sm:grid-cols-2">
                {collectionsWithCount.nonEmpty.map(({ collection, count }) => (
                  <li className="flex items-center justify-between gap-2 rounded-lg border border-gray-700/50 bg-surface-2/40 p-3 text-sm" key={collection.id}>
                    <span className="min-w-0 break-words">
                      <span className="font-medium text-gray-200">{collection.name}</span>
                      <span className="ml-2 whitespace-nowrap text-sm tabular-nums text-gray-400">· {count === 1 ? t('knowledge.documentsCount.one', { count: formatNumber(count, { maximumFractionDigits: 0 }, undefined, locale) }) : t('knowledge.documentsCount.other', { count: formatNumber(count, { maximumFractionDigits: 0 }, undefined, locale) })}</span>
                    </span>
                  </li>
                ))}
              </ul>
            ) : collectionsWithCount.empty.length ? null : <p className="text-sm text-gray-500">{t('knowledge.noCollections')}</p>}
            {unassignedDocuments ? (
              <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                <li className="flex items-center justify-between gap-2 rounded-lg border border-gray-700/50 bg-surface-2/40 p-3 text-sm">
                  <span className="min-w-0 break-words">
                    <span className="font-medium text-gray-200">{t('knowledge.noCollection')}</span>
                    <span className="ml-2 whitespace-nowrap text-sm tabular-nums text-gray-400">· {unassignedDocuments === 1 ? t('knowledge.documentsCount.one', { count: formatNumber(unassignedDocuments, { maximumFractionDigits: 0 }, undefined, locale) }) : t('knowledge.documentsCount.other', { count: formatNumber(unassignedDocuments, { maximumFractionDigits: 0 }, undefined, locale) })}</span>
                  </span>
                </li>
              </ul>
            ) : null}
            {collectionsWithCount.empty.length ? (
              <details className="mt-3">
                <summary className="inline-flex min-h-12 cursor-pointer items-center break-words py-2 text-base text-gray-400">
                  {collectionsWithCount.empty.length === 1 ? t('knowledge.emptyCollections.one', { count: collectionsWithCount.empty.length }) : t('knowledge.emptyCollections.other', { count: collectionsWithCount.empty.length })}
                </summary>
                <p className="mb-2 text-sm text-gray-400">{t('knowledge.emptyCollectionsHint')}</p>
                <ul className="grid gap-2 sm:grid-cols-2">
                  {collectionsWithCount.empty.map(({ collection }) => (
                    <li className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-700/50 bg-surface-2/40 p-3 text-sm" key={collection.id}>
                      <span className="min-w-0 break-words font-medium text-gray-200">{collection.name}</span>
                      <span className="flex flex-wrap items-center gap-2">
                        <Link
                          className="inline-flex min-h-11 items-center rounded-md border border-teal-800 px-3 py-2 text-sm font-medium text-teal-300 hover:border-teal-600 hover:text-teal-200"
                          href={`/knowledge?tab=subir&collection=${collection.id}`}
                        >
                          {t('knowledge.addDocumentToCollection')}
                        </Link>
                        <DeleteCollectionButton collectionId={collection.id} name={collection.name} />
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
          </>
        ) : <p className="text-sm text-gray-500">{t('knowledge.noCollections')}</p>}
      </section>
        </TabsContent>
        ) : null}

        {activeTab === TABS.subir ? (
        <TabsContent className="mt-2" value={TABS.subir}>
          <MutationForm aria-label={t('knowledge.uploadFormAria')} id="upload-knowledge" action={uploadKnowledgeDocumentResult} className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5 sm:p-6" resetOnSuccess successMessage={t('knowledge.uploadSuccess')}>
            <div className="mb-4 flex items-center gap-2"><UploadCloud aria-hidden="true" className="h-5 w-5 text-teal-300" /><h2 className="font-semibold text-gray-100">{t('knowledge.upload')}</h2></div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {/* F142: etiquetas visibles - antes solo había placeholders/valores
                  de ejemplo y campos sin nombre («Date», «book», «en»). */}
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-title">{t('knowledge.titleLabel')}</label>
                <Input className="h-11 w-full" defaultValue={uploadTitle} id="kw-title" name="title" placeholder={t('knowledge.titlePlaceholder')} required />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-collection">{t('knowledge.colCollection')}</label>
                <select className="h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm" id="kw-collection" name="collection_id" defaultValue={uploadCollectionId}>
                  <option value="">{t('knowledge.noCollection')}</option>
                  {collections.map((collection) => <option key={collection.id} value={collection.id}>{collection.name}</option>)}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-author">{t('knowledge.authorLabel')}</label>
                <Input className="h-11 w-full" id="kw-author" name="author" placeholder={t('knowledge.authorLabel')} />
              </div>
              {/* Conexión 10a: el ticker opcional enlaza el documento con la
                  ficha de la empresa (vista Documentos de /research/[ticker]). */}
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-ticker">{t('knowledge.tickerOptionalLabel')}</label>
                <Input autoCapitalize="characters" className="h-11 w-full uppercase" defaultValue={uploadTicker} id="kw-ticker" maxLength={32} name="ticker" placeholder={t('knowledge.tickerExamplePlaceholder')} />
              </div>
              {/* F142: tipo como textbox libre con «book» no decía qué vocabulario
                  acepta el backend. Select con los 9 tipos de
                  KNOWLEDGE_DOCUMENT_TYPES, etiquetados en español. */}
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-doctype">{t('knowledge.typeLabel')}</label>
                <select className="h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm" id="kw-doctype" name="document_type" defaultValue={uploadType} required>
                  <option value="book">{t('knowledge.documentTypes.book')}</option>
                  <option value="fund_letter">{t('knowledge.documentTypes.fundLetter')}</option>
                  <option value="article">{t('knowledge.documentTypes.article')}</option>
                  <option value="paper">{t('knowledge.documentTypes.paper')}</option>
                  <option value="sector_report">{t('knowledge.documentTypes.sectorReport')}</option>
                  <option value="personal_note">{t('knowledge.documentTypes.personalNote')}</option>
                  <option value="third_party_thesis">{t('knowledge.documentTypes.thirdPartyThesis')}</option>
                  <option value="own_thesis">{t('knowledge.documentTypes.ownThesis')}</option>
                  <option value="historical_case">{t('knowledge.documentTypes.historicalCase')}</option>
                  <option value="personal_postmortem">{t('knowledge.documentTypes.personalPostmortem')}</option>
                </select>
              </div>
              {/* F142: la fecha es un input date nativo - su formato (dd/mm o
                  mm/dd) lo fija el idioma del navegador del usuario, no la app;
                  la etiqueta deja claro qué se pide. */}
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-pubdate">{t('knowledge.publicationDateLabel')}</label>
                <Input className="h-11 w-full" id="kw-pubdate" name="publication_date" type="date" />
              </div>
              {/* F142: el backend solo acepta «es» o «en» (validación en
                  knowledge.py) - select en vez de texto libre. «en» por
                  defecto: la mayoría de la biblioteca son cartas de fondo en
                  inglés (dato prod: 48 en / 26 es). */}
              <div>
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-language">{t('knowledge.languageLabel')}</label>
                <select className="h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm" id="kw-language" name="language" defaultValue="en" required>
                  <option value="en">{t('knowledge.languageEn')}</option>
                  <option value="es">{t('knowledge.languageEs')}</option>
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-source-url">{t('knowledge.sourceUrlLabel')}</label>
                <Input className="h-11 w-full" id="kw-source-url" name="source_url" placeholder="https://…" type="url" />
              </div>
              <UploadVisibilityFields />
              {uploadVersionOf ? <input name="version_of_document_id" type="hidden" value={uploadVersionOf} /> : null}
              <div className="sm:col-span-2">
                <span className="mb-1 block text-xs font-medium text-gray-400">{t('knowledge.fileLabel')}</span>
                <p className="mb-1 text-sm text-gray-400">{t('knowledge.formatsHint')}</p>
                {/* F287: sin h-11 - FileUploadInput es un compuesto (fila del boton
                Elegir archivo + pista "Maximo N MB.") de ~70px; fijar 44px
                hacia que la pista desbordara la caja y el boton Subir de la
                siguiente fila del grid la solapara 8px en movil. */}
                <FileUploadInput accept=".pdf,.docx,.epub,.txt,.md,.markdown,.html,.htm,.xlsx,.csv,.tsv,.png,.jpg,.jpeg,.webp" className="w-full" name="file" required />
              </div>
              <Button className="h-11 w-full sm:col-span-2 sm:w-fit" type="submit"><UploadCloud aria-hidden="true" className="h-4 w-4" />{t('knowledge.uploadAction')}</Button>
            </div>
          </MutationForm>
          <section className="mt-6 grid grid-cols-1 gap-4 sm:gap-6 xl:grid-cols-2">
            <MutationForm aria-label={t('knowledge.collectionFormAria')} action={createKnowledgeCollectionResult} className="rounded-xl border border-gray-800 bg-surface-1 p-5" resetOnSuccess successMessage={t('knowledge.collectionCreated')}>
              <div className="mb-4 flex items-center gap-2"><Library aria-hidden="true" className="h-5 w-5 text-teal-300" /><h2 className="font-semibold text-gray-100">{t('knowledge.newCollection')}</h2></div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('knowledge.collectionNameLabel')}</span><Input className="h-11 w-full" name="name" placeholder={t('knowledge.qualityCompounders')} required /></label>
                <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400"><span>{t('knowledge.collectionTypeLabel')}</span><select className="h-11 w-full rounded-md border border-gray-700/80 bg-surface-2 px-3 text-base text-gray-200 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm" name="collection_type" defaultValue="custom" required><option value="custom">{t('knowledge.collectionTypeCustom')}</option><option value="investor">{t('knowledge.collectionTypeInvestor')}</option><option value="theme">{t('knowledge.collectionTypeTheme')}</option></select></label>
                <label className="grid min-w-0 content-start gap-1 text-sm text-gray-400 sm:col-span-2"><span>{t('knowledge.collectionDescriptionLabel')}</span><Textarea className="min-h-[88px] w-full" name="description" placeholder={t('knowledge.collectionDescriptionPlaceholder')} /></label>
                <Button className="h-11 w-full sm:col-span-2 sm:w-fit" type="submit">{t('knowledge.createCollection')}</Button>
              </div>
            </MutationForm>

            <div className="rounded-xl border border-gray-800 bg-surface-1 p-5">
              <div className="mb-4 flex items-center gap-2"><Library aria-hidden="true" className="h-5 w-5 text-teal-300" /><h2 className="font-semibold text-gray-100">{t('knowledge.defaultsTitle')}</h2></div>
              {hasDefaultCollections(collections) ? <p className="text-sm text-gray-400">{t('knowledge.defaultsInstalled')}</p> : <MutationForm aria-label={t('knowledge.defaultsFormAria')} action={installKnowledgeDefaults} successMessage={t('knowledge.defaultsSuccess')}>
                <Button className="h-11 w-full sm:w-fit" type="submit"><Library aria-hidden="true" className="h-4 w-4" />{t('knowledge.defaultsInstall')}</Button>
              </MutationForm>}
            </div>
          </section>
        </TabsContent>
        ) : null}

        {activeTab === TABS.principios ? (
        <TabsContent className="mt-2" value={TABS.principios}>
      <section className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5">
        <div className="mb-4 flex flex-col gap-3 md:flex-row md:items-center"><div className="flex items-center gap-2"><Sparkles aria-hidden="true" className="h-5 w-5 text-teal-300" /><h2 className="text-lg font-semibold text-gray-100">{t('knowledge.principlesTitle')}</h2></div><div className="flex flex-wrap gap-2 md:ml-auto">{['', 'proposed', 'approved', 'rejected', 'merged', 'superseded'].map((status) => <Button asChild className="min-h-[44px]" key={status || 'all'} size="sm" variant={(query.status ?? '') === status ? 'default' : 'outline'}><Link href={`/knowledge?${new URLSearchParams({ tab: 'principios', ...(status ? { status } : {}), ...(principleCollection ? { principleCollection: String(principleCollection) } : {}) })}`} scroll={false}>{Object.hasOwn(PRINCIPLE_STATUS_LABELS, status) ? t(PRINCIPLE_STATUS_LABELS[status]) : status}</Link></Button>)}</div></div>
        {queueSummary && queueStatusTotal !== null && queueStatusTotal > 0 ? (
          <div className="mb-4 grid gap-3" data-testid="knowledge-principle-queue-summary">
            <p role="status" className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-4 text-sm leading-6 text-gray-300">
              {t('knowledge.principleQueueSummary', {
                total: formatNumber(queueStatusTotal, { maximumFractionDigits: 0 }, undefined, locale),
                duplicates: formatNumber(queueSummary.semantic_duplicate_total, { maximumFractionDigits: 0 }, undefined, locale),
                groups: formatNumber(queueSummary.duplicate_group_total, { maximumFractionDigits: 0 }, undefined, locale),
              })}
            </p>
            {queueCollections.length > 1 || principleCollection ? (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-gray-400">{t('knowledge.principleQueueByCollection')}</span>
                <Button asChild className="min-h-[44px]" size="sm" variant={principleCollection ? 'outline' : 'default'}>
                  <Link href={`/knowledge?${new URLSearchParams({ tab: 'principios', ...(query.status ? { status: query.status } : {}) })}`} scroll={false}>{t('knowledge.principleQueueAllCollections')}</Link>
                </Button>
                {queueCollections.map(({ collection, count }) => (
                  <Button asChild className="min-h-[44px]" key={collection.id} size="sm" variant={principleCollection === collection.id ? 'default' : 'outline'}>
                    <Link href={`/knowledge?${new URLSearchParams({ tab: 'principios', ...(query.status ? { status: query.status } : {}), principleCollection: String(collection.id) })}`} scroll={false}>
                      {collection.name} · {formatNumber(count, { maximumFractionDigits: 0 }, undefined, locale)}
                    </Link>
                  </Button>
                ))}
                {queueSummary.without_collection_total > 0 ? (
                  <span className="text-sm text-gray-400">{t('knowledge.principleQueueWithoutCollection', { count: formatNumber(queueSummary.without_collection_total, { maximumFractionDigits: 0 }, undefined, locale) })}</span>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}
        {library.principlesError ? (
          <p role="alert" className="mb-4 rounded-lg border border-gray-700/60 bg-gray-800/20 p-4 text-sm text-gray-300">{t('knowledge.principlesLoadFailed')}{' '}<Link className="text-teal-300 underline underline-offset-2" href="/knowledge?tab=principios">{t('knowledge.viewAll')}</Link></p>
        ) : library.principlesFilterFailed ? (
          <p role="status" className="mb-4 rounded-lg border border-gray-700/60 bg-gray-800/20 p-4 text-sm text-gray-300">{t('knowledge.principlesFilterFailed', { filter: query.status && Object.hasOwn(PRINCIPLE_STATUS_LABELS, query.status) ? t(PRINCIPLE_STATUS_LABELS[query.status]) : (query.status ?? '') })}</p>
        ) : null}
        {library.principlesError ? null : (
        <PageNavigation offset={principleOffset} count={principles.length} total={library.principleTotal} parameter="principleOffset" tab="principios" status={query.status} principleCollection={principleCollection} t={t} />
        )}
        <div className="grid gap-4 xl:grid-cols-2">
          {principleGroups.map((group) => (
            <div className="grid min-w-0 content-start gap-2" key={group.representative.id}>
              {renderPrinciple(group.representative)}
              {group.folded.length ? (
                <details className="rounded-lg border border-gray-700/60 bg-gray-800/20 p-3">
                  <summary className="min-h-[44px] cursor-pointer text-sm font-semibold text-gray-200">
                    {t(group.folded.length === 1 ? 'knowledge.principleGroupFoldedOne' : 'knowledge.principleGroupFolded', { count: group.folded.length })}
                  </summary>
                  <div className="mt-3 grid gap-3">
                    {group.folded.map((principle) => renderPrinciple(principle))}
                  </div>
                </details>
              ) : null}
            </div>
          ))}
          {!visiblePrinciples.length && !library.principlesError ? (
            library.principleTotal > 0 || query.status ? (
              <p className="text-sm text-gray-500">
                {t('knowledge.noPrincipleMatch')}{' '}
                <Link className="text-teal-300 underline underline-offset-2" href="/knowledge?tab=principios">{t('knowledge.viewAll')}</Link>
              </p>
            ) : (
              <div className="rounded-lg border border-dashed border-gray-700/70 bg-surface-2/40 p-4">
                <p className="text-sm text-gray-400">
                  {activeJobs.length
                    ? t('knowledge.extracting')
                    : library.scope === 'shared'
                      ? t('knowledge.principlesSharedEmpty')
                      : noPrinciplesText(jobs, t)}
                </p>
                {!activeJobs.length ? (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {library.scope === 'shared' ? (
                      <Button asChild className="min-h-[44px]" size="sm">
                        <Link href="/knowledge?tab=subir">{t('knowledge.uploadDocumentCta')}</Link>
                      </Button>
                    ) : null}
                    <Button asChild className="min-h-[44px]" size="sm" variant="outline">
                      <Link href="/knowledge">{t('knowledge.goToLibrary')}</Link>
                    </Button>
                  </div>
                ) : null}
              </div>
            )
          ) : null}
        </div>
        {library.principlesError ? null : (
        <PageNavigation offset={principleOffset} count={principles.length} total={library.principleTotal} parameter="principleOffset" tab="principios" status={query.status} principleCollection={principleCollection} t={t} />
        )}
      </section>
        </TabsContent>
        ) : null}
      </Tabs>
    </main>
  );
}

const PRINCIPLE_PAGE_SIZE = 50;

// Principios siguen paginando a 50 (así los sirve el backend); los
// documentos usan LibraryPagination (20, con números). Esta envoltura solo
// traduce los parámetros de PageNavigation a LibraryPagination.
function PageNavigation({ offset, count, total, parameter, tab, status, q, principleCollection, t }: {
  offset: number; count: number; total: number; parameter: string; tab: string; status?: string; q?: string; principleCollection?: number | null; t: TranslateFn;
}) {
  const href = (next: number) => `/knowledge?${new URLSearchParams({ tab, ...(next > 0 ? { [parameter]: String(next) } : {}), ...(status ? { status } : {}), ...(q ? { q } : {}), ...(principleCollection ? { principleCollection: String(principleCollection) } : {}) })}`;
  return (
    <LibraryPagination
      offset={offset}
      count={count}
      total={total}
      pageSize={PRINCIPLE_PAGE_SIZE}
      href={href}
      ariaLabel={tab === 'principios' ? t('knowledge.pagesPrinciples') : t('knowledge.pagesDocuments')}
      t={t}
    />
  );
}

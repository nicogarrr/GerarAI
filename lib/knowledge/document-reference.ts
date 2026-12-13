import type { KnowledgeDocument, KnowledgeChunk } from '@/lib/actions/research-tools.actions';

type Doc = Pick<KnowledgeDocument, 'id' | 'shared' | 'ticker' | 'metadata' | 'status' | 'document_type'>;

function positiveId(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
}

/** Only an owned, published memo can carry the version identity. A title isn't an ID. */
export function syncedThesisId(doc: Doc): number | null {
  const meta = doc.metadata;
  return doc.shared === false && doc.status === 'ready' && doc.document_type === 'own_thesis'
    && !!doc.ticker && meta?.ticker === doc.ticker && meta.auto === 'thesis'
    && positiveId(doc.id) && positiveId(meta.thesis_version_id) && positiveId(meta.thesis_version)
    ? meta.thesis_version_id : null;
}

type Reference = { document?: string; thesis?: string; chunk?: string; index?: string };
export function libraryReference(query: Reference) {
  const id = (value: string | undefined) => typeof value === 'string' && /^[1-9]\d*$/.test(value)
    && positiveId(Number(value)) ? Number(value) : null;
  const document = id(query.document);
  const thesis = id(query.thesis);
  const chunk = id(query.chunk);
  const index = typeof query.index === 'string' && /^(0|[1-9]\d*)$/.test(query.index)
    && Number.isSafeInteger(Number(query.index)) ? Number(query.index) : null;
  const exact = query.thesis !== undefined || query.chunk !== undefined || query.index !== undefined;
  if (exact && (!document || (query.thesis !== undefined && !thesis)
    || ((query.chunk !== undefined || query.index !== undefined) && (!chunk || index === null)))) return null;
  return { document, thesis, chunk, index, exact };
}

/** The offset hints where to look, never what to show. Check all three IDs after the scoped read. */
export function matchesPassage(row: KnowledgeChunk | undefined, documentId: number, chunk: number, index: number) {
  return row?.id === chunk && row.knowledge_document_id === documentId && row.chunk_index === index;
}

import Link from 'next/link';
import type { KnowledgeDocument } from '@/lib/actions/research-tools.actions';
import type { ResearchThesis } from '@/lib/actions/research.actions';
import { libraryDocumentHref } from '@/lib/knowledge/document-ticker';
import { syncedThesisId } from '@/lib/knowledge/document-reference';
import { DocumentFreshness } from '@/components/knowledge/DocumentFreshness';
import { createTranslator } from '@/lib/i18n/translate';
import type { Locale } from '@/lib/i18n/locale';

export async function ThesisLibrarySource({ read, ticker, thesis, publishable, locale }: {
  read: (ticker: string) => Promise<KnowledgeDocument[] | null>;
  ticker: string;
  thesis: Pick<ResearchThesis, 'id' | 'version' | 'status' | 'shared'>;
  publishable: boolean;
  locale: Locale;
}) {
  if (!publishable || thesis.status !== 'published' || thesis.shared || !Number.isSafeInteger(thesis.id) || thesis.id <= 0) return null;
  const docs = await read(ticker);
  const t = createTranslator(locale);
  if (!docs) return <p role="status" className="text-sm text-amber-200">{t('research.fichaLibraryLoadError')}</p>;
  const doc = docs.find(row => row.ticker === ticker && syncedThesisId(row) === thesis.id
    && row.metadata.thesis_version === thesis.version);
  // No fallback to a similarly titled document, an older version or the public catalogue.
  if (!doc || doc.chunk_count === 0) return null;
  return (
    <div className="mb-3 min-w-0 rounded-lg border border-gray-800 px-3 py-2">
      <Link href={`${libraryDocumentHref(doc.id)}&thesis=${thesis.id}#fragmentos`} prefetch={false}
        className="inline-flex min-h-11 items-center text-sm text-teal-300 underline underline-offset-4">
        {t('knowledge.thesisSyncJob', { ticker, version: thesis.version })} · {t('knowledge.fragments')} · {t('knowledge.askLibrary')}
      </Link>
      <DocumentFreshness chunkCount={doc.chunk_count} ingestedAt={doc.ingested_at} locale={locale}
        ragIndexedChunks={doc.rag_indexed_chunks} stale={doc.stale} staleReferenceDate={doc.stale_reference_date} t={t} />
    </div>
  );
}

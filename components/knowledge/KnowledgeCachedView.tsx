'use client';

import { usePrivateViewCache } from '@/components/PrivateViewCacheScope';

import { useEffect, useState, type ReactNode } from 'react';

import { Badge } from '@/components/ui/badge';
import { DocumentFreshness } from '@/components/knowledge/DocumentFreshness';
import { PageHeader } from '@/components/ui/page-header';
import { StaleDataBanner } from '@/components/ui/stale-data-banner';
import { splitKnowledgeCollections } from '@/lib/knowledge/collection-counts';
import { readCachedKnowledgeLibrary, type CachedKnowledgeLibrary } from '@/lib/knowledge/knowledge-cache';
import { formatDate, formatNumber, formatPercent } from '@/lib/format';
import { etiquetaValor } from '@/lib/labels';
import { useFormat, useLocale, useT } from '@/lib/i18n/client';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';

/** Mismos mapas que app/(root)/knowledge/page.tsx (allí son privados). */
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

function label(value: string | null | undefined, t: TranslateFn): string {
  if (!value) return t('common.na');
  return Object.hasOwn(STATUS_LABELS, value) ? t(STATUS_LABELS[value]) : value.replaceAll('_', ' ');
}

function documentTypeLabel(value: string | null | undefined, t: TranslateFn): string {
  if (!value) return t('common.na');
  return Object.hasOwn(DOCUMENT_TYPE_LABELS, value) ? t(DOCUMENT_TYPE_LABELS[value]) : value.replaceAll('_', ' ');
}

function statusTone(status: string) {
  if (status === 'approved' || status === 'ready') return 'border-teal-800 text-teal-300';
  if (status === 'rejected' || status === 'no_text' || status === 'not_searchable') return 'border-red-900 text-red-300';
  if (status === 'partially_searchable' || status === 'index_unknown') return 'border-gray-700 text-gray-400';
  return 'border-gray-700 text-gray-400';
}

/**
 * Vista guardada de /knowledge cuando el motor no responde: la biblioteca
 * de la última lectura buena, con su fecha, en solo lectura. Sin enlaces
 * al lector de fragmentos ni botones de extraer/borrar/subir: todo eso
 * necesita el motor. Sin copia guardada se pinta `fallback` (el error
 * honesto de siempre, BackendOffline).
 *
 * La copia es la PÁGINA VISTA, no la biblioteca entera: el tramo que cubre
 * lo dicen las líneas «documentos X–Y de Z» y «principios X–Y de Z».
 */
export function KnowledgeCachedView({ userId, fallback }: { userId: string | null; fallback: ReactNode }) {
  const t = useT();
  const locale = useLocale();
  const f = useFormat();
  const [snapshot, setSnapshot] = useState<CachedKnowledgeLibrary | null>(null);
  const [checked, setChecked] = useState(false);

  const cache = usePrivateViewCache();
  useEffect(() => {
    let mounted = true;
    queueMicrotask(() => {
      if (!mounted) return;
      setSnapshot(userId ? readCachedKnowledgeLibrary(cache, userId) : null);
      setChecked(true);
    });
    return () => { mounted = false; };
  }, [cache, userId]);

  // Antes de leer memoria de la pestaña no se pinta nada: un parpadeo del error
  // cuando sí hay copia sería mentir sobre el estado.
  if (!checked) return null;
  if (!snapshot) return <>{fallback}</>;

  const { nonEmpty, empty } = splitKnowledgeCollections(snapshot.collections);
  // Misma reconciliación que la Biblioteca viva: sin la fila «Sin
  // colección» la suma por colección no cerraba contra el total, y sin
  // el pie la cifra de colecciones con documentos parecía contradecir
  // el total de colecciones guardadas.
  const assignedDocuments = nonEmpty.reduce((sum, collection) => sum + collection.count, 0);
  const unassignedDocuments = snapshot.scope === 'shared' ? 0 : Math.max(snapshot.documentTotal - assignedDocuments, 0);
  const collectionsCaption = snapshot.scope === 'shared'
    ? t('knowledge.stats.ownScopeCaption')
    : empty.length
      ? t(empty.length === 1 ? 'knowledge.stats.collectionsCaptionOne' : 'knowledge.stats.collectionsCaptionOther', {
          total: formatNumber(snapshot.collections.length, { maximumFractionDigits: 0 }, undefined, locale),
          empty: formatNumber(empty.length, { maximumFractionDigits: 0 }, undefined, locale),
        })
      : null;
  const documentNames = new Map(snapshot.documents.map((document) => [document.id, document.title]));
  const documentEnd = snapshot.documentOffset + snapshot.documents.length;
  const principleEnd = snapshot.principleOffset + snapshot.principles.length;

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip md:pr-20">
      <PageHeader
        kicker={t('knowledge.kicker')}
        title={t('knowledge.library')}
        description={t('knowledge.description')}
      />

      <StaleDataBanner
        cachedAtText={t('ui.system.staleData', { time: f.formatUserDateTime(snapshot.fetchedAt) })}
        retryLabel={t('common.actions.retry')}
      />

      <section aria-label={t('knowledge.statsAria')} className="grid grid-cols-1 gap-2 min-[480px]:grid-cols-3 sm:gap-4">
        {[
          { label: t('knowledge.stats.collections'), value: nonEmpty.length, caption: collectionsCaption },
          { label: t('knowledge.stats.documents'), value: snapshot.documentTotal, caption: snapshot.scope === 'shared' ? t('knowledge.stats.sharedScopeCaption') : null },
          { label: t('knowledge.stats.pendingApproval'), value: snapshot.proposedTotal, caption: snapshot.scope === 'shared' ? t('knowledge.stats.ownScopeCaption') : null },
        ].map((stat) => (
          <div className="surface-card min-w-0 rounded-xl border border-gray-700/60 bg-surface-1 p-3 sm:p-4" key={stat.label}>
            <div className="text-sm font-semibold uppercase leading-tight tracking-wide text-gray-400">{stat.label}</div>
            <div className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:mt-2 sm:text-2xl">{formatNumber(Number(stat.value), { maximumFractionDigits: 0 }, undefined, locale)}</div>
            {stat.caption ? <div className="mt-1 text-sm text-gray-400">{stat.caption}</div> : null}
          </div>
        ))}
      </section>

      <section className="min-w-0 scroll-mt-24 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5" id="documentos">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold text-gray-100">{t('knowledge.documents')}</h2>
          {snapshot.scope === 'shared' ? (
            <Badge className="border-teal-700/60 text-teal-200" variant="outline">
              {t('knowledge.sharedLibraryBadge')}
            </Badge>
          ) : null}
        </div>
        {snapshot.scope === 'shared' ? (
          <p className="mb-4 text-sm text-teal-200/80">{t('knowledge.sharedLibraryHint')}</p>
        ) : null}
        <p className="mb-4 text-sm text-gray-400">
          {snapshot.documents.length
            ? t('knowledge.pagerRange', { start: snapshot.documentOffset + 1, end: documentEnd, total: snapshot.documentTotal })
            : t('knowledge.pagerRangeZero', { total: snapshot.documentTotal })}
        </p>
        {!snapshot.documents.length ? (
          <p className="text-sm text-gray-500">{t('knowledge.emptyDocuments')}</p>
        ) : (
          <div className="grid gap-3">
            {snapshot.documents.map((document) => (
              <article className="surface-card min-w-0 rounded-xl border border-gray-700/60 bg-surface-1/90 p-4 break-words" key={document.id}>
                <p className="min-w-0 font-medium text-gray-200">{document.title}</p>
                <div className="mt-1 text-sm text-gray-400">
                  {document.author ?? t('knowledge.unknownAuthor')}
                  {document.publication_date && formatDate(document.publication_date, undefined, '', locale)
                    ? ` · ${formatDate(document.publication_date, undefined, undefined, locale)}`
                    : ''}
                </div>
                <DocumentFreshness
                  chunkCount={document.chunk_count}
                  ingestedAt={document.ingested_at}
                  locale={locale}
                  ragIndexedChunks={document.rag_indexed_chunks}
                  stale={document.stale}
                  staleReferenceDate={document.stale_reference_date}
                  t={t}
                />
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {document.shared ? <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('knowledge.sharedBadge')}</Badge> : null}
                  <Badge variant="outline">{document.collection_name ?? t('knowledge.noCollection')}</Badge>
                  <Badge variant="outline">{documentTypeLabel(document.document_type, t)}</Badge>
                  <Badge className={statusTone(document.display_status ?? document.status)} variant="outline">{label(document.display_status ?? document.status, t)}</Badge>
                </div>
                {document.ticker ? <p className="mt-2 text-xs font-medium text-teal-300">{document.ticker}</p> : null}
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
        <h2 className="mb-3 font-semibold tracking-tight text-gray-100">{t('knowledge.stats.collections')}</h2>
        {nonEmpty.length ? (
          <ul className="grid gap-2 sm:grid-cols-2">
            {nonEmpty.map((collection) => (
              <li className="flex items-center justify-between gap-2 rounded-lg border border-gray-700/50 bg-surface-2/40 p-3 text-sm" key={collection.id}>
                <span className="min-w-0 break-words">
                  <span className="font-medium text-gray-200">{collection.name}</span>
                  <span className="ml-2 whitespace-nowrap text-sm tabular-nums text-gray-400">· {collection.count === 1 ? t('knowledge.documentsCount.one', { count: formatNumber(collection.count, { maximumFractionDigits: 0 }, undefined, locale) }) : t('knowledge.documentsCount.other', { count: formatNumber(collection.count, { maximumFractionDigits: 0 }, undefined, locale) })}</span>
                </span>
              </li>
            ))}
          </ul>
        ) : empty.length ? null : <p className="text-sm text-gray-500">{t('knowledge.noCollections')}</p>}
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
        {empty.length ? (
          <details className="mt-3">
            <summary className="min-h-12 cursor-pointer break-words py-3 text-base text-gray-400">
              {t(empty.length === 1 ? 'knowledge.emptyCollections.one' : 'knowledge.emptyCollections.other', { count: empty.length })}
            </summary>
            <ul className="grid gap-2 sm:grid-cols-2">
              {empty.map((collection) => (
                <li className="min-w-0 break-words rounded-lg border border-gray-700/50 bg-surface-2/40 p-3 text-sm text-gray-200" key={collection.id}>
                  {collection.name}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </section>

      {snapshot.principles.length || snapshot.principleTotal > 0 ? (
        <section className="min-w-0 rounded-xl border border-gray-800 bg-surface-1 p-4 sm:p-5">
          <h2 className="mb-4 text-lg font-semibold text-gray-100">{t('knowledge.principlesTitle')}</h2>
          <p className="mb-4 text-sm text-gray-400">
            {snapshot.principles.length
              ? t('knowledge.pagerRange', { start: snapshot.principleOffset + 1, end: principleEnd, total: snapshot.principleTotal })
              : t('knowledge.pagerRangeZero', { total: snapshot.principleTotal })}
          </p>
          <div className="grid gap-4 xl:grid-cols-2">
            {snapshot.principles.map((principle) => (
              <article className="min-w-0 rounded-lg border border-gray-700/60 bg-surface-2/50 p-4 break-words" key={principle.id}>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="outline" className={statusTone(principle.status)}>{label(principle.status, t)}</Badge>
                  <Badge variant="outline">{etiquetaValor(principle.category, locale)}</Badge>
                  {principle.version !== null || principle.confidence !== null ? (
                    <span className="text-sm text-gray-400">
                      {t('knowledge.versionConfidence', {
                        version: principle.version === null ? t('common.na') : formatNumber(Number(principle.version), { maximumFractionDigits: 0 }, undefined, locale),
                        confidence: principle.confidence === null ? t('common.na') : formatPercent(Number(principle.confidence), { digits: 0 }, undefined, locale),
                      })}
                    </span>
                  ) : null}
                </div>
                <h3 className="mt-3 font-semibold leading-6 text-gray-100">{principle.principle}</h3>
                <div className="mt-3 text-sm text-gray-400">
                  {documentNames.get(principle.knowledge_document_id) ?? t('knowledge.documentRef', { id: principle.knowledge_document_id })}
                  {principle.page_number === null || principle.page_number === undefined
                    ? ''
                    : ` · ${t('knowledge.pageLabel', { page: formatNumber(principle.page_number, { maximumFractionDigits: 0 }, undefined, locale) })}`}
                </div>
              </article>
            ))}
          </div>
        </section>
      ) : null}
    </main>
  );
}

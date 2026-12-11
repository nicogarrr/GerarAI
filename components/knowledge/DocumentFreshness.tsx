import { Badge } from '@/components/ui/badge';
import { formatDate, formatNumber } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';

type DocumentFreshnessProps = {
  /** Fecha de ingesta (created_at del documento); null si se desconoce. */
  ingestedAt: string | null | undefined;
  /** Nº de fragmentos; null = sin calcular (nunca 0 inventado). */
  chunkCount: number | null | undefined;
  /** Fragmentos con punto en el índice de búsqueda que responde; null = sin calcular. */
  ragIndexedChunks: number | null | undefined;
  stale: boolean;
  /** Fecha de referencia de la caducidad (publicación, o ingesta si no hay). */
  staleReferenceDate: string | null | undefined;
  locale: Locale;
  t: TranslateFn;
};

/**
 * Frescura visible de un documento de la biblioteca (W-G7, UX-9): fecha de
 * ingesta, nº de fragmentos y cuántos están buscables en el índice que
 * responde, en lenguaje humano y sin jerga de ingeniero (sin «RAG», sin
 * «punto registrado» y sin nombre de colección Qdrant). Solo muestra lo
 * que el backend calculó: un null se lee como «sin datos», nunca como
 * cero. El índice que responde es RAGIndex (colección
 * portfolio_research_documents salvo override); el RAG de conocimiento v2
 * (e5-large + reranker) es un sistema aparte, apagado por defecto, y
 * estas cifras no lo describen. La fecha que se muestra es la de ingesta
 * (cuando el documento entró en la biblioteca): el backend no guarda una
 * fecha de «última verificación» aparte, así que la UI no inventa ninguna.
 * El motivo de «Desactualizado» se muestra como texto visible, no solo
 * en el tooltip `title`, que no existe en táctil.
 */
export function DocumentFreshness({
  ingestedAt,
  chunkCount,
  ragIndexedChunks,
  stale,
  staleReferenceDate,
  locale,
  t,
}: DocumentFreshnessProps) {
  const chunks =
    chunkCount === null || chunkCount === undefined
      ? null
      : chunkCount === 1
        ? t('knowledge.freshnessChunks.one', { count: formatNumber(chunkCount, { maximumFractionDigits: 0 }, undefined, locale) })
        : t('knowledge.freshnessChunks.other', { count: formatNumber(chunkCount, { maximumFractionDigits: 0 }, undefined, locale) });
  const rag =
    ragIndexedChunks === null || ragIndexedChunks === undefined || chunkCount === null || chunkCount === undefined
      ? t('knowledge.freshnessRagUnknown')
      : t('knowledge.freshnessRagIndexed', {
          indexed: formatNumber(ragIndexedChunks, { maximumFractionDigits: 0 }, undefined, locale),
          total: formatNumber(chunkCount, { maximumFractionDigits: 0 }, undefined, locale),
        });
  const staleReason =
    stale && staleReferenceDate
      ? t('knowledge.freshnessStaleReason', { date: formatDate(staleReferenceDate, undefined, undefined, locale) })
      : null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-gray-500">
      <span>{t('knowledge.freshnessIngested', { date: formatDate(ingestedAt, undefined, undefined, locale) })}</span>
      {chunks ? (
        <>
          <span aria-hidden="true">·</span>
          <span>{chunks}</span>
        </>
      ) : null}
      <span aria-hidden="true">·</span>
      <span>{rag}</span>
      {stale ? (
        <>
          <Badge
            className="border-amber-900 text-amber-300"
            title={t('knowledge.freshnessStaleTitle', { date: formatDate(staleReferenceDate, undefined, undefined, locale) })}
            variant="outline"
          >
            {t('knowledge.freshnessStale')}
          </Badge>
          {staleReason ? <span>{staleReason}</span> : null}
        </>
      ) : null}
    </div>
  );
}

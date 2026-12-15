import Link from 'next/link';
import type { ReactNode } from 'react';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';

export type KnowledgeDocumentFilterItem = {
  id: number;
  documentType: string;
  language: string | null | undefined;
  desktopRow: ReactNode;
  mobileCard: ReactNode;
};

export type KnowledgeTypeFilter = 'all' | 'letters' | 'books' | 'theses';
export type KnowledgeLangFilter = 'all' | 'es' | 'en';

export type KnowledgeFilterLabels = {
  typeAria: string;
  langAria: string;
  allTypes: string;
  letters: string;
  books: string;
  theses: string;
  allLangs: string;
  langEs: string;
  langEn: string;
  emptyFiltered: string;
  clearFilters: string;
};

const PILL_BASE =
  'inline-flex min-h-[44px] min-w-11 items-center justify-center rounded-full border px-3 py-1.5 text-xs font-medium transition-colors sm:min-h-8 sm:min-w-0 sm:py-1';
const PILL_ACTIVE = 'border-teal-400 bg-teal-400/15 text-teal-200';
const PILL_IDLE = 'border-gray-700/80 bg-surface-2/60 text-gray-300 hover:border-gray-600 hover:text-gray-100';

/**
 * Filtros por tipo e idioma de la Biblioteca, en servidor: cada píldora
 * es un enlace (?docType=&docLang=, sin offset) y el backend filtra
 * sobre TODA la biblioteca antes de paginar. Antes el filtro era local
 * sobre la página visible de 20: «Libros» decía sin resultados
 * habiendo libros en la página siguiente, y la paginación seguía
 * contando la biblioteca entera. Los duplicados por id (p. ej. una
 * respuesta repetida) se pintan una sola vez.
 */
export function KnowledgeDocumentsFilter({
  items,
  tableHeader,
  tableCaption,
  documentsAria,
  labels,
  activeType = 'all',
  activeLang = 'all',
  hrefFor,
  clearHref,
}: {
  items: KnowledgeDocumentFilterItem[];
  tableHeader: ReactNode;
  tableCaption: string;
  documentsAria: string;
  labels: KnowledgeFilterLabels;
  activeType?: KnowledgeTypeFilter;
  activeLang?: KnowledgeLangFilter;
  hrefFor: (type: KnowledgeTypeFilter, lang: KnowledgeLangFilter) => string;
  clearHref: string;
}) {
  const seen = new Set<number>();
  const unique = items.filter((item) => {
    if (seen.has(item.id)) return false;
    seen.add(item.id);
    return true;
  });
  const hasFilters = activeType !== 'all' || activeLang !== 'all';

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2" data-testid="knowledge-filters">
        <div aria-label={labels.typeAria} className="flex flex-wrap items-center gap-1.5" role="group">
          {(
            [
              ['all', labels.allTypes],
              ['letters', labels.letters],
              ['books', labels.books],
              ['theses', labels.theses],
            ] as const
          ).map(([value, text]) => (
            <Link
              key={value}
              href={hrefFor(value, activeLang)}
              scroll={false}
              aria-current={activeType === value ? 'true' : undefined}
              className={`${PILL_BASE} ${activeType === value ? PILL_ACTIVE : PILL_IDLE}`}
            >
              {text}
            </Link>
          ))}
        </div>
        <span aria-hidden="true" className="hidden h-4 w-px bg-gray-700/70 sm:inline-block" />
        <div aria-label={labels.langAria} className="flex flex-wrap items-center gap-1.5" role="group">
          {(
            [
              ['all', labels.allLangs],
              ['es', labels.langEs],
              ['en', labels.langEn],
            ] as const
          ).map(([value, text]) => (
            <Link
              key={value}
              href={hrefFor(activeType, value)}
              scroll={false}
              aria-current={activeLang === value ? 'true' : undefined}
              className={`${PILL_BASE} ${activeLang === value ? PILL_ACTIVE : PILL_IDLE}`}
            >
              {text}
            </Link>
          ))}
        </div>
      </div>

      {hasFilters && unique.length === 0 ? (
        <EmptyState
          action={(
            <Button asChild variant="outline" size="sm" className="min-h-[44px]">
              <Link href={clearHref} scroll={false}>{labels.clearFilters}</Link>
            </Button>
          )}
          title={labels.emptyFiltered}
        />
      ) : unique.length ? (
        <>
          <div aria-label={documentsAria} className="hidden overflow-x-auto md:block" role="region" tabIndex={0}>
            <table className="w-full min-w-[560px] text-left text-sm">
              <caption className="sr-only">{tableCaption}</caption>
              {tableHeader}
              <tbody>{unique.map((item) => item.desktopRow)}</tbody>
            </table>
          </div>
          <div className="grid grid-cols-1 gap-3 md:hidden">
            {unique.map((item) => item.mobileCard)}
          </div>
        </>
      ) : null}
    </>
  );
}

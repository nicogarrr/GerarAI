'use client';

import { useMemo, useState, type ReactNode } from 'react';
import { Button } from '@/components/ui/button';
import { EmptyState } from '@/components/ui/empty-state';

export type KnowledgeDocumentFilterItem = {
  id: number;
  documentType: string;
  language: string | null | undefined;
  desktopRow: ReactNode;
  mobileCard: ReactNode;
};

type TypeFilter = 'all' | 'letters' | 'books' | 'theses';
type LangFilter = 'all' | 'es' | 'en';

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

function matchesType(documentType: string, filter: TypeFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'letters') return documentType === 'fund_letter';
  if (filter === 'books') return documentType === 'book';
  return documentType === 'own_thesis' || documentType === 'third_party_thesis';
}

function matchesLang(language: string | null | undefined, filter: LangFilter): boolean {
  if (filter === 'all') return true;
  return (language ?? '').toLowerCase() === filter;
}

const PILL_BASE =
  'inline-flex min-h-[44px] min-w-11 items-center justify-center rounded-full border px-3 py-1.5 text-xs font-medium transition-colors sm:min-h-8 sm:min-w-0 sm:py-1';
const PILL_ACTIVE = 'border-teal-400 bg-teal-400/15 text-teal-200';
const PILL_IDLE = 'border-gray-700/80 bg-surface-2/60 text-gray-300 hover:border-gray-600 hover:text-gray-100';

/**
 * Filtros locales (por tipo de documento e idioma) para la página visible de
 * documentos de la Biblioteca, conservando las filas y tarjetas renderizadas
 * en servidor.
 */
export function KnowledgeDocumentsFilter({
  items,
  tableHeader,
  tableCaption,
  documentsAria,
  labels,
}: {
  items: KnowledgeDocumentFilterItem[];
  tableHeader: ReactNode;
  tableCaption: string;
  documentsAria: string;
  labels: KnowledgeFilterLabels;
}) {
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all');
  const [langFilter, setLangFilter] = useState<LangFilter>('all');

  const filtered = useMemo(
    () => items.filter((item) => matchesType(item.documentType, typeFilter) && matchesLang(item.language, langFilter)),
    [items, typeFilter, langFilter],
  );

  const hasFilters = typeFilter !== 'all' || langFilter !== 'all';

  return (
    <>
      {items.length > 0 ? (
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
              <button
                key={value}
                type="button"
                aria-pressed={typeFilter === value}
                onClick={() => setTypeFilter(value)}
                className={`${PILL_BASE} ${typeFilter === value ? PILL_ACTIVE : PILL_IDLE}`}
              >
                {text}
              </button>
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
              <button
                key={value}
                type="button"
                aria-pressed={langFilter === value}
                onClick={() => setLangFilter(value)}
                className={`${PILL_BASE} ${langFilter === value ? PILL_ACTIVE : PILL_IDLE}`}
              >
                {text}
              </button>
            ))}
          </div>
        </div>
      ) : null}

      {hasFilters && filtered.length === 0 ? (
        <EmptyState
          action={(
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="min-h-[44px]"
              onClick={() => {
                setTypeFilter('all');
                setLangFilter('all');
              }}
            >
              {labels.clearFilters}
            </Button>
          )}
          title={labels.emptyFiltered}
        />
      ) : (
        <>
          <div aria-label={documentsAria} className="hidden overflow-x-auto md:block" role="region" tabIndex={0}>
            <table className="w-full min-w-[560px] text-left text-sm">
              <caption className="sr-only">{tableCaption}</caption>
              {tableHeader}
              <tbody>{filtered.map((item) => item.desktopRow)}</tbody>
            </table>
          </div>
          <div className="grid grid-cols-1 gap-3 md:hidden">
            {filtered.map((item) => item.mobileCard)}
          </div>
        </>
      )}
    </>
  );
}

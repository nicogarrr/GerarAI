import Link from 'next/link';

import { Button } from '@/components/ui/button';
import { pageNumbers } from '@/lib/knowledge/library-search';
import type { TranslateFn } from '@/lib/i18n/translate';

/**
 * Paginación numerada de la Biblioteca (20 en 20): «Anterior», números de
 * página con ventana y «Siguiente», más el rango «1–20 de 1037». Antes solo
 * había «Anterior / Siguiente» sin saber en qué página se estaba ni cuántas
 * había. Reutiliza las claves existentes (knowledge.pager*, researchShared.pageOf).
 */
export function LibraryPagination({
  offset,
  count,
  total,
  pageSize,
  href,
  ariaLabel,
  t,
}: {
  offset: number;
  count: number;
  total: number;
  pageSize: number;
  href: (nextOffset: number) => string;
  ariaLabel: string;
  t: TranslateFn;
}) {
  if (total <= pageSize && offset === 0) return null;
  const currentPage = Math.floor(offset / pageSize) + 1;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const outOfRange = currentPage > totalPages;
  const previousOffset = outOfRange ? (totalPages - 1) * pageSize : Math.max(0, offset - pageSize);
  const pages = pageNumbers(currentPage, totalPages);
  return (
    <nav aria-label={ariaLabel} className="my-4 flex flex-wrap items-center gap-2 text-sm text-gray-400">
      <span>{count ? t('knowledge.pagerRange', { start: offset + 1, end: offset + count, total }) : t('knowledge.pagerRangeZero', { total })}</span>
      {currentPage > 1 ? (
        <Button asChild className="min-h-11" variant="outline">
          <Link href={href(previousOffset)}>{t('knowledge.pagerPrevious')}</Link>
        </Button>
      ) : null}
      {pages.map((page, index) => {
        const previous = pages[index - 1];
        const gap = previous !== undefined && page - previous > 1;
        const pageOffset = (page - 1) * pageSize;
        return (
          <span className="contents" key={page}>
            {gap ? <span aria-hidden="true" className="px-1 text-gray-600">…</span> : null}
            {page === currentPage ? (
              <span aria-current="page" className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg border border-teal-500/50 bg-teal-500/10 px-2 font-medium text-teal-200">
                {page}
              </span>
            ) : (
              <Button asChild className="min-h-11 min-w-11 px-2" variant="outline">
                <Link href={href(pageOffset)}>{page}</Link>
              </Button>
            )}
          </span>
        );
      })}
      {!outOfRange ? (
        <span className="text-sm whitespace-nowrap text-gray-400">
          {t('researchShared.pageOf', { current: currentPage, total: totalPages })}
        </span>
      ) : null}
      {offset + count < total ? (
        <Button asChild className="min-h-11" variant="outline">
          <Link href={href(offset + pageSize)}>{t('knowledge.pagerNext')}</Link>
        </Button>
      ) : null}
    </nav>
  );
}

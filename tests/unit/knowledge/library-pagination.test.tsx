import { Fragment } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { LibraryPagination } from '@/components/knowledge/LibraryPagination';
import type { TranslateFn } from '@/lib/i18n/translate';

vi.mock('@/components/ui/button', () => ({ Button: Fragment }));

const t: TranslateFn = (key, values) => key === 'researchShared.pageOf'
  ? `Página ${values?.current} de ${values?.total}`
  : key;

function renderPage(offset: number, count: number, total: number) {
  return renderToStaticMarkup(
    <LibraryPagination
      offset={offset}
      count={count}
      total={total}
      pageSize={20}
      href={(next) => `/knowledge?documentOffset=${next}`}
      ariaLabel="Paginación"
      t={t}
    />,
  );
}

describe('LibraryPagination', () => {
  it('links directly to the last valid page without showing impossible page numbers', () => {
    const html = renderPage(80, 0, 25);
    expect(html).not.toContain('Página 5 de 2');
    expect(html).toContain('documentOffset=20">knowledge.pagerPrevious');
    expect(html).not.toContain('aria-current="page"');
  });

  it('returns to the beginning if the result list is now empty', () => {
    const html = renderPage(80, 0, 0);
    expect(html).not.toContain('Página 5 de 1');
    expect(html).toContain('documentOffset=0">knowledge.pagerPrevious');
  });

  it('preserves the current label and previous link on a valid page', () => {
    const html = renderPage(20, 5, 25);
    expect(html).toContain('Página 2 de 2');
    expect(html).toContain('documentOffset=0">knowledge.pagerPrevious');
    expect(html).toContain('aria-current="page"');
  });
});

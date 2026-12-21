import Link from 'next/link';
import { Search } from 'lucide-react';

import type { KnowledgeLangFilter, KnowledgeTypeFilter } from './KnowledgeDocumentsFilter';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { formatNumber } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';

const esT: TranslateFn = createTranslator('es');

/**
 * Buscador de la pestaña Biblioteca. Formulario GET normal (?q=): funciona
 * sin JavaScript, la búsqueda se puede compartir o recargar y la hace el
 * backend (título, autor, ticker o texto de los fragmentos, sólo del
 * tenant), no un filtro de la página visible.
 */
export function LibrarySearchForm({ query, total, t = esT, locale = 'es', docType = 'all', docLang = 'all' }: {
  query: string;
  total: number | null;
  t?: TranslateFn;
  locale?: Locale;
  docType?: KnowledgeTypeFilter;
  docLang?: KnowledgeLangFilter;
}) {
  const searching = query.length > 0;
  const filters = new URLSearchParams({
    ...(docType !== 'all' ? { docType } : {}),
    ...(docLang !== 'all' ? { docLang } : {}),
  });
  const clearHref = `/knowledge${filters.size ? `?${filters}` : ''}#documentos`;
  return (
    <div className="mb-4 grid gap-2">
      <form action="/knowledge" className="flex min-w-0 flex-col gap-2 sm:flex-row sm:items-end" method="get" role="search">
        {docType !== 'all' ? <input name="docType" type="hidden" value={docType} /> : null}
        {docLang !== 'all' ? <input name="docLang" type="hidden" value={docLang} /> : null}
        <div className="min-w-0 flex-1">
          <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-library-search">{t('knowledge.search.label')}</label>
          <Input
            autoComplete="off"
            className="h-11 w-full"
            defaultValue={query}
            enterKeyHint="search"
            id="kw-library-search"
            maxLength={200}
            name="q"
            placeholder={t('knowledge.search.placeholder')}
            type="search"
          />
        </div>
        <div className="flex min-w-0 flex-wrap gap-2">
          <Button className="h-auto min-h-11 min-w-0 flex-[1_1_8rem] whitespace-normal break-words sm:h-11 sm:flex-none sm:whitespace-nowrap" type="submit"><Search aria-hidden="true" className="h-4 w-4" />{t('knowledge.search.submit')}</Button>
          {searching ? <Button asChild className="h-auto min-h-11 min-w-0 flex-[1_1_8rem] whitespace-normal break-words sm:h-11 sm:flex-none sm:whitespace-nowrap" variant="outline"><Link href={clearHref}>{t('knowledge.search.clear')}</Link></Button> : null}
        </div>
      </form>
      {searching && total !== null ? (
        <p aria-live="polite" className="text-sm text-gray-400">
          {total === 0
            ? <>{t('knowledge.search.noMatch', { query })} <Link className="text-teal-300 underline-offset-2 hover:text-teal-200 hover:underline" href={`/search?q=${encodeURIComponent(query)}`}>{t('knowledge.search.inUniversalSearch', { query })}</Link></>
            : t(total === 1 ? 'knowledge.search.matches.one' : 'knowledge.search.matches.other', { count: formatNumber(total, { maximumFractionDigits: 0 }, undefined, locale), query })}
        </p>
      ) : null}
    </div>
  );
}

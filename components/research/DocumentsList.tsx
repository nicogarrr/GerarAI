'use client';

import { useMemo, useState } from 'react';
import { FileText } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { paginate } from '@/lib/research/change-events';
import { Pager } from './Pager';
import { useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import { safeHttpUrl } from '@/lib/safe-http-url';

export type DocumentRow = { id: number | string; title: string; url: string | null; tier: string; tierRank: number; type: string; published: string; publishedTs: string | null };

const PAGE = 10;
const PREVIEW = 5;

/** Jerga SEC traducida en su primera aparición en la lista visible. */
const FORM_GLOSSES: { pattern: RegExp; key: TranslationKey }[] = [
  { pattern: /\b10-Q\b/i, key: 'research.documentsList.gloss10q' },
  { pattern: /\b10-K\b/i, key: 'research.documentsList.gloss10k' },
  { pattern: /\b8-K\b/i, key: 'research.documentsList.gloss8k' },
  { pattern: /\b6-K\b/i, key: 'research.documentsList.gloss6k' },
  { pattern: /\b20-F\b/i, key: 'research.documentsList.gloss20f' },
  { pattern: /\bDEF 14A\b/i, key: 'research.documentsList.glossDef14a' },
  { pattern: /\b13D\b/i, key: 'research.documentsList.gloss13d' },
  { pattern: /\b13G\b/i, key: 'research.documentsList.gloss13g' },
  { pattern: /\b13F\b/i, key: 'research.documentsList.gloss13f' },
  { pattern: /\bForm 4\b/i, key: 'research.documentsList.glossForm4' },
];

/**
 * Documentos de la ficha con divulgación progresiva: resumen en una línea y
 * las 5 fuentes más relevantes (primarias primero por tier, después por
 * fecha); «ver todos» despliega búsqueda y paginación de 10 en 10. Sin el
 * orden por tier, los artefactos internos diarios enterraban los filings
 * oficiales por llegar más recientes.
 */
export function DocumentsList({ documents }: { documents: DocumentRow[] }) {
  const t = useT();
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(1);
  const [expanded, setExpanded] = useState(false);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const matching = q ? documents.filter((d) => `${d.title} ${d.type} ${d.tier}`.toLowerCase().includes(q)) : [...documents];
    return matching.sort((left, right) => {
      if (left.tierRank !== right.tierRank) return left.tierRank - right.tierRank;
      const leftTs = left.publishedTs ?? '';
      const rightTs = right.publishedTs ?? '';
      if (leftTs !== rightTs) return leftTs < rightTs ? 1 : -1;
      return left.title.localeCompare(right.title, 'es');
    });
  }, [documents, query]);
  const collapsible = documents.length > PREVIEW;
  const view = expanded || !collapsible
    ? paginate(filtered, page, PAGE)
    : { items: filtered.slice(0, PREVIEW), page: 1, pages: 1 };
  const withSourceLink = documents.filter((d) => d.url).length;
  const withoutSourceLink = documents.length - withSourceLink;
  const seenGlosses = new Set<TranslationKey>();
  const glossFor = (d: DocumentRow): string | null => {
    const match = FORM_GLOSSES.find((form) => form.pattern.test(`${d.type} ${d.title}`));
    if (!match || seenGlosses.has(match.key)) return null;
    seenGlosses.add(match.key);
    return t(match.key);
  };
  return (
    <div>
      <p className="mb-3 text-sm text-gray-300">{t('research.documentsList.summary', { count: documents.length })} · {t('research.documentsList.withSourceLink', { count: withSourceLink })}{withoutSourceLink > 0 ? <> · <span className="text-gray-400">{t('research.documentsList.withoutSourceLink', { count: withoutSourceLink })}</span></> : null}</p>
      {expanded ? (
        <input
          aria-label={t('research.documentsList.searchAria')}
          className="mb-3 h-11 w-full rounded-md border border-gray-700 bg-gray-900 px-3 text-base text-gray-200 placeholder:text-gray-500 sm:h-10 sm:text-sm"
          onChange={(e) => { setQuery(e.target.value); setPage(1); }}
          placeholder={t('research.documentsList.searchPlaceholder')}
          type="search"
          value={query}
        />
      ) : null}
      {view.items.length ? (
        <div className="space-y-3">
          {view.items.map((d) => {
            const gloss = glossFor(d);
            return (
              <div className="rounded-lg border border-gray-800 p-4" key={d.id}>
                <div className="flex flex-wrap items-center gap-2">
                  <FileText className="h-4 w-4 text-teal-300" />
                  {d.url ? <a className="inline-flex min-h-11 items-center font-medium text-gray-200 underline decoration-gray-700 underline-offset-4 transition hover:text-teal-200" href={safeHttpUrl(d.url) ?? undefined} rel="noopener noreferrer" target="_blank">{d.title}</a> : <span className="font-medium text-gray-200">{d.title}</span>}
                  <Badge variant="outline">{d.tier}</Badge>
                  {d.url ? null : <Badge variant="outline">{t('research.documentsList.noSourceLink')}</Badge>}
                </div>
                <p className="mt-2 text-sm text-gray-400">{d.type}{gloss ? ` (${gloss})` : ''} · {d.published}</p>
              </div>
            );
          })}
        </div>
      ) : (
        <p className="text-sm text-gray-500">{t('research.documentsList.noMatch')}</p>
      )}
      {expanded ? (
        <Pager label={t('research.documentsList.pagerUnit')} onPage={setPage} page={view.page} pages={view.pages} total={filtered.length} />
      ) : null}
      {collapsible ? (
        <button
          aria-expanded={expanded}
          className="mt-2 inline-flex min-h-11 items-center text-sm text-teal-300 underline underline-offset-2 hover:text-teal-200"
          onClick={() => { setExpanded(!expanded); setPage(1); setQuery(''); }}
          type="button"
        >
          {expanded ? t('research.documentsList.showLess') : t('research.documentsList.showAll', { count: documents.length })}
        </button>
      ) : null}
    </div>
  );
}

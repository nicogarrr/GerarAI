import { useEffect, useId, useRef, useState } from 'react';
import { ArrowLeft, ExternalLink, Search } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { useT } from '@/lib/i18n/client';
import { isSubmitShortcut } from '@/lib/knowledge/analysis';
import { libraryDocumentHref } from '@/lib/knowledge/document-ticker';
import { groupSearchResultsByDocument, type SearchResultGroup } from '@/lib/knowledge/library-search';

// La búsqueda acepta menos texto que el chat. La copia se edita en memoria;
// el borrador original sigue en GlobalBrainPanel, sin URL ni almacenamiento.
const MAX_SEARCH = 1000;

type SearchState = 'idle' | 'pending' | 'error' | SearchResultGroup[];

export function BrainSourceSearch({ draft, onBack }: { draft: string; onBack: () => void }) {
    const t = useT();
    const id = useId();
    const input = useRef<HTMLTextAreaElement>(null);
    const [query, setQuery] = useState(draft);
    const [state, setState] = useState<SearchState>('idle');
    const text = query.trim();
    const pending = state === 'pending';
    const invalid = !!text && (text.length > MAX_SEARCH || !/[\p{L}\p{N}_.-]{2}/u.test(text));

    useEffect(() => { input.current?.focus(); }, []);

    async function search() {
        if (pending || !text || invalid) return;
        setState('pending');
        try {
            // /knowledge/chat puede intentar una síntesis. Aquí solo se pide
            // texto de documentos de Biblioteca, sin vectores ni generación.
            const { searchResearchLibrary } = await import('@/lib/actions/research-tools.actions');
            const { results } = await searchResearchLibrary({
                query: text, entityTypes: 'knowledge_chunk', statuses: 'ready', includeVector: false,
            });
            if (results.some(r => r.entity_type !== 'knowledge_chunk' || r.status !== 'ready' || !r.text.trim())) {
                setState('error');
                return;
            }
            setState(groupSearchResultsByDocument(results));
        } catch {
            setState('error');
        }
    }

    return (
        <section className="relative min-h-0 flex-1 scroll-pt-16 space-y-3 overflow-y-auto overscroll-contain px-3 pb-3 text-sm sm:px-4 sm:pb-4" aria-labelledby={id}>
            <div className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-x-3 border-b border-border-strong bg-surface-1 py-1">
                <h3 id={id} className="text-base font-semibold text-slate-100">{t('brain.panel.library')}</h3>
                <Button type="button" variant="ghost" size="sm" className="min-h-11 text-teal-300" onClick={onBack}>
                    <ArrowLeft aria-hidden="true" />{t('brain.sourceSearch.back')}
                </Button>
            </div>
            <form role="search" className="space-y-2" onSubmit={(event) => { event.preventDefault(); void search(); }}>
                <label htmlFor={id + '-query'} className="block font-medium">{t('brain.sourceSearch.keywords')}</label>
                <Textarea
                    id={id + '-query'} ref={input} value={query} rows={3} readOnly={pending}
                    aria-invalid={invalid} aria-describedby={id + '-hint'} autoComplete="off"
                    onChange={event => { setQuery(event.target.value); setState('idle'); }}
                    onKeyDown={event => {
                        if (isSubmitShortcut(event.nativeEvent)) { event.preventDefault(); void search(); }
                    }}
                />
                <p id={id + '-hint'} className={invalid ? 'text-bad' : 'text-slate-300'}>
                    {invalid ? t('brain.sourceSearch.length', { max: MAX_SEARCH }) : t('brain.sourceSearch.hint')}
                </p>
                <Button type="submit" className="w-full" disabled={pending || !text || invalid} aria-busy={pending}>
                    <Search aria-hidden="true" />{pending ? t('brain.sourceSearch.pending') : state === 'error'
                        ? t('brain.sourceSearch.retry') : t('common.actions.search')}
                </Button>
            </form>
            {state === 'error' && <p role="alert" className="text-bad">{t('brain.sourceSearch.error')}</p>}
            <p role="status" className="text-slate-300 empty:hidden">
                {Array.isArray(state) && (state.length
                    ? t('brain.sourceSearch.matches', { count: state.length }) : t('brain.sourceSearch.empty'))}
            </p>
            {Array.isArray(state) && state.map(group => {
                const documentId = group.results[0].document_id;
                return (
                    <article key={group.key} className="space-y-2 rounded-lg border border-border-strong bg-surface-2 p-3 [overflow-wrap:anywhere]">
                        <h4 className="font-semibold text-slate-100">{group.title}</h4>
                        <blockquote className="whitespace-pre-wrap border-l-2 border-teal-400 pl-3 leading-6">{group.results[0].text}</blockquote>
                        {group.results.length > 1 && <details>
                            <summary className="min-h-11 cursor-pointer py-3 text-teal-300">{t('brain.sourceSearch.more', { count: group.results.length - 1 })}</summary>
                            {group.results.slice(1).map(row => <blockquote key={row.entity_id} className="mt-2 whitespace-pre-wrap border-l-2 border-teal-400 pl-3 leading-6">{row.text}</blockquote>)}
                        </details>}
                        {documentId && <a className="relative inline-flex min-h-11 items-center gap-2 text-teal-300 underline underline-offset-2"
                            href={libraryDocumentHref(documentId)} target="_blank" rel="noopener noreferrer">
                            {t('brain.sourceSearch.document')}<ExternalLink aria-hidden="true" className="size-4 shrink-0" />
                            <span className="sr-only">{group.title} · {t('brain.sourceSearch.newTab')}</span>
                        </a>}
                    </article>
                );
            })}
        </section>
    );
}

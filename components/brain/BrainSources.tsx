'use client';

import { citationKindLabelFor, sanitizePortfolioChatCitations, type PortfolioChatCitation } from '@/lib/chat/citations';
import { useT } from '@/lib/i18n/client';

export function BrainSources({ citations, ariaLabel, entryIds }: { citations?: PortfolioChatCitation[]; ariaLabel?: string; entryIds?: string[] }) {
    const t = useT();
    const safe = sanitizePortfolioChatCitations(citations, entryIds?.length);
    if (!safe.length) return null;
    return (
        <section aria-label={ariaLabel ?? t('brain.sources.aria')} className="mt-3 border-t border-slate-600 pt-2 text-xs not-prose">
            <h4 className="font-semibold text-slate-200">{t('brain.sources.title')}</h4>
            <ul className="mt-1 space-y-2">
                {safe.map((citation, index) => {
                    const kindLabel = citationKindLabelFor(citation, t);
                    return (
                        <li key={`${citation.locator}-${index}`} id={entryIds?.[index]} tabIndex={entryIds?.[index] ? -1 : undefined} className="min-w-0 break-words focus-visible:outline focus-visible:outline-indigo-300">
                            {entryIds?.[index] ? <span aria-hidden="true" className="mr-1">[{index + 1}]</span> : null}
                            {citation.url ? (
                                <a href={citation.url} target="_blank" rel="noopener noreferrer" className="text-indigo-300 underline underline-offset-2 hover:text-indigo-200">
                                    {citation.document}
                                </a>
                            ) : <span className="text-slate-200">{citation.document}</span>}
                            {citation.page !== null && <span className="text-slate-400">{t('brain.sources.page', { page: citation.page })}</span>}
                            {kindLabel && (
                                <span className="mt-0.5 block text-slate-400">{kindLabel}</span>
                            )}
                        </li>
                    );
                })}
            </ul>
        </section>
    );
}

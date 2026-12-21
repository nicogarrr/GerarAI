'use client';

import { citationKindLabelFor, sanitizePortfolioChatCitations, type PortfolioChatCitation } from '@/lib/chat/citations';
import { useT } from '@/lib/i18n/client';

export function BrainSources({ citations, ariaLabel, entryIds }: { citations?: PortfolioChatCitation[]; ariaLabel?: string; entryIds?: string[] }) {
    const t = useT();
    const safe = sanitizePortfolioChatCitations(citations, entryIds?.length);
    if (!safe.length) return null;
    return (
        <details aria-label={ariaLabel ?? t('brain.sources.aria')} className="mt-3 border-t border-slate-600 pt-2 text-xs not-prose">
            {/* Plegadas por defecto: seis fuentes abiertas ocupaban media
                pantalla móvil tras cada respuesta (captura 2026-12-21). */}
            <summary className="min-h-11 cursor-pointer font-semibold text-slate-200">{t('brain.sources.title')} ({safe.length})</summary>
            <ul className="mt-1 space-y-1">
                {safe.map((citation, index) => {
                    const kindLabel = citationKindLabelFor(citation, t);
                    const passage = citation.library_passage;
                    const href = passage
                        ? `${citation.url}&chunk=${passage.chunk_id}&index=${passage.chunk_index}#chunk-${passage.chunk_id}`
                        : citation.url;
                    const destination = passage
                        ? t('brain.library.chunkN', { n: passage.chunk_index + 1 })
                        : citation.url?.startsWith('/knowledge?document=') ? t('brain.sources.documentOnly') : null;
                    return (
                        <li key={`${citation.locator}-${index}`} id={entryIds?.[index]} tabIndex={entryIds?.[index] ? -1 : undefined} className="min-w-0 break-words focus-visible:outline focus-visible:outline-indigo-300">
                            {entryIds?.[index] ? <span aria-hidden="true" className="mr-1">[{index + 1}]</span> : null}
                            {href ? (
                                <a href={href} {...(/^\/(?!\/)/.test(href)
                                    ? { onClick: (event: React.MouseEvent<HTMLAnchorElement>) => {
                                        // Fuente interna (Biblioteca): misma pestaña
                                        // y el diálogo se cierra para no taparla.
                                        if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey && event.button === 0) {
                                            event.currentTarget.closest('dialog')?.close();
                                        }
                                    } }
                                    : { target: '_blank', rel: 'noopener noreferrer' })} className="inline-flex min-h-11 items-center text-indigo-300 underline underline-offset-2 hover:text-indigo-200">
                                    {citation.document}{destination && ` · ${destination}`}
                                </a>
                            ) : <span className="text-slate-200">{citation.document}</span>}
                            {citation.page !== null && <span className="text-slate-400">{t('brain.sources.page', { page: citation.page })}</span>}
                            {kindLabel && (
                                <span className="text-slate-400"> · {kindLabel}</span>
                            )}
                        </li>
                    );
                })}
            </ul>
        </details>
    );
}

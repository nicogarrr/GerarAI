'use client';

import { Badge } from '@/components/ui/badge';
import { Panel } from '@/components/ui/panel';
import { safeAssistantSourceUrl, type GuideContext } from '@/lib/research/assistant-contract';
import { useFormat, useT } from '@/lib/i18n/client';
import { openBrain } from '@/lib/brain/open-brain';
import { markEarlyOpenHydrated } from '@/lib/early-open';

/**
 * Contexto de guía en la pestaña Seguir de la ficha: las revisiones abiertas
 * se anclan a una pregunta del Cerebro (modo guía, solo lectura) y las
 * noticias atribuidas se listan con su fecha y su provenance. Antes vivía en
 * el lateral de /research/assistant; la página se unificó en el Cerebro.
 * `hideNews` oculta el bloque de noticias cuando la página ya las enseña en
 * otra lista (la ficha las deduplica contra el flujo de noticias).
 */
export function GuideContextPanel({ ticker, context, hideReviews = false, hideNews = false }: { ticker: string; context: GuideContext | null; hideReviews?: boolean; hideNews?: boolean }) {
    const t = useT();
    const { formatUserDateTime } = useFormat();
    function askWithReview(reviewId: number) {
        openBrain({ ticker, review_id: reviewId });
    }
    if (!context) {
        return (
            <Panel title={t('research.guideContext.title')}>
                <p role="status" className="text-sm text-amber-200">{t('research.guideContext.loadError')}</p>
            </Panel>
        );
    }
    return (
        <Panel title={t('research.guideContext.title')}>
            <div className="space-y-5 text-sm">
                {hideReviews ? null : <div>
                    <h3 className="font-semibold text-gray-200">{t('research.guideContext.openReviews')}</h3>
                    {context.open_reviews.length ? (
                        <ul className="mt-2 space-y-2">
                            {context.open_reviews.map((review) => (
                                <li key={review.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-gray-800 p-2">
                                    <span className="min-w-0 flex-1 break-words text-gray-300">#{review.id} · {review.summary}</span>
                                    <button
                                        type="button"
                                        ref={markEarlyOpenHydrated}
                                        data-early-open="brain"
                                        data-early-open-detail={JSON.stringify({ ticker, review_id: review.id })}
                                        onClick={() => askWithReview(review.id)}
                                        className="min-h-11 rounded-lg border border-teal-700 px-3 text-teal-300 transition hover:border-teal-500 hover:text-teal-200"
                                    >
                                        {t('research.guideContext.askBrain')}
                                    </button>
                                </li>
                            ))}
                        </ul>
                    ) : (
                        <p className="mt-2 text-gray-500">{t('research.guideContext.noReviews')}</p>
                    )}
                </div>}
                {hideNews ? null : <div>
                    <h3 className="font-semibold text-gray-200">{t('research.guideContext.latestNews')}</h3>
                    {context.latest_news.length ? (
                        <ul className="mt-2 space-y-2">
                            {context.latest_news.map((news) => (
                                <li key={news.id} className="rounded-lg border border-gray-800 p-2">
                                    <Badge variant="outline">{t('research.guideContext.attributedNews')}</Badge>
                                    <p className="mt-1 break-words text-gray-300">{safeAssistantSourceUrl(news.source_url) ? <a href={safeAssistantSourceUrl(news.source_url)!} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 min-w-0 max-w-full items-center [overflow-wrap:anywhere] text-teal-300 underline">{news.title}</a> : news.title}</p>
                                    <p className="mt-1 text-xs text-gray-500">{news.source || t('research.guideContext.sourceUnknown')} · {news.date_source === 'gdelt_first_seen' ? t('research.guideContext.detected') : news.date_source === 'ingested_at_fallback' ? t('research.guideContext.ingested') : news.date_source === 'source' ? t('research.guideContext.published') : t('research.guideContext.recorded')}: {news.date ? formatUserDateTime(news.date) : t('signals.noDate')}</p>
                                </li>
                            ))}
                        </ul>
                    ) : (
                        <p className="mt-2 text-gray-500">{t('research.guideContext.noNews')}</p>
                    )}
                </div>}
                {context.missing_data.length ? (
                    <div>
                        <h3 className="font-semibold text-gray-200">{t('research.guideContext.missingData')}</h3>
                        <ul className="mt-2 list-disc pl-5 text-gray-400">{context.missing_data.map((item, index) => <li key={index}>{item}</li>)}</ul>
                    </div>
                ) : null}
            </div>
        </Panel>
    );
}

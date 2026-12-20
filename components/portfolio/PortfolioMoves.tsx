'use client';

import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import { useFormat, useT } from '@/lib/i18n/client';
import { safeHttpsUrl } from '@/lib/research/thesis-arguments';
import type { PortfolioDigestThesisReview, PortfolioMovesDigest, PortfolioMoveItem } from '@/lib/actions/portfolio.actions';

function positiveClose(value: string | null | undefined): number | null {
    if (!value?.trim()) return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function knownChange(item: PortfolioMoveItem): number | null {
    const value = item.price_change_pct;
    return item.status === 'disponible' && typeof value === 'number' && Number.isFinite(value) ? value : null;
}

// Legacy API enums, not UI strings.
const SESSION_GAP = ['hueco', 'de', 'sesi\u00f3n'].join(' ');
const NO_LONG_POSITIONS = ['sin', 'posiciones'].join(' ');

/** The backend associates news by UTC day, not by the exchange or viewer's date. */
function utcDay(value: string): string | null {
    const ts = Date.parse(value);
    return Number.isFinite(ts) ? new Date(ts).toISOString().slice(0, 10) : null;
}

function MoveRow({ item }: { item: PortfolioMoveItem }) {
    const t = useT();
    const f = useFormat();
    const change = knownChange(item);
    const close = positiveClose(item.adjusted_close);
    const prevClose = positiveClose(item.previous_adjusted_close);
    const missing = item.missing_sessions ?? [];
    const hasGap = item.status === SESSION_GAP;
    const source = item.price_source === 'yfinance' && item.previous_price_source === 'yfinance' ? 'Yahoo Finance' : null;
    const number = (v: number) => f.formatNumber(v, { maximumSignificantDigits: 7 });
    const newsRows = item.related_news ?? [];
    return (
        <li className="flex min-w-0 flex-col gap-2 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <Link prefetch={false} href={`/research/${encodeURIComponent(item.ticker)}`} className="inline-flex min-h-11 items-center text-sm font-semibold text-teal-300 hover:underline">
                    {item.ticker}
                </Link>
                {change !== null ? (
                    <span className={`text-lg font-semibold ${change > 0 ? 'text-emerald-300' : change < 0 ? 'text-red-300' : 'text-gray-100'}`}>
                        {f.formatPercent(change, { fromRatio: false, digits: Math.abs(change) > 0 && Math.abs(change) < 0.01 ? 4 : 2, signDisplay: 'always' })}
                    </span>
                ) : (
                    <span className="text-sm text-gray-400">{t(hasGap ? 'portfolio.moves.statusGap' : 'portfolio.moves.statusNoData')}</span>
                )}
            </div>
            {change !== null && prevClose !== null && close !== null && item.previous_date && item.date ? (
                <p className="text-xs text-gray-400">
                    {t('portfolio.moves.adjustedCloses', { previousDate: f.formatMarketDate(item.previous_date), previous: number(prevClose), date: f.formatMarketDate(item.date), close: number(close) })}
                    {source ? ` · ${source}` : ''}
                </p>
            ) : null}
            {missing.length > 0 && hasGap ? (
                <p className="text-xs text-gray-400">
                    {t('portfolio.moves.missingSessions', { dates: missing.map((date) => f.formatMarketDate(date)).join(' · ') })}
                </p>
            ) : null}
            {newsRows.length > 0 ? (
                <div>
                    <p className="text-xs font-medium text-gray-300">{t('portfolio.moves.relatedNews')}</p>
                    <ul className="mt-1 space-y-1">
                        {newsRows.map((news) => {
                            const href = safeHttpsUrl(news.url);
                            const date = utcDay(news.published_at);
                            const evidence = [news.source, news.connector === 'gdelt' ? 'GDELT' : null, date ? f.formatMarketDate(date) : null].filter(Boolean).join(' · ');
                            return (
                                <li key={news.id} className="text-xs [overflow-wrap:anywhere]">
                                    {href ? <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href} target="_blank" rel="noopener noreferrer">{news.title}</a> : <span>{news.title}</span>}
                                    {evidence ? <span className="block text-gray-400">{evidence}</span> : null}
                                </li>
                            );
                        })}
                    </ul>
                </div>
            ) : null}
        </li>
    );
}

type ThesisReviewRow = PortfolioDigestThesisReview['items'][number];

function thesisComparison(row: ThesisReviewRow, f: ReturnType<typeof useFormat>): [string, string] | null {
    const { observed, threshold, operator, unit } = row;
    const matches = {
        '<': observed < threshold, '<=': observed <= threshold, '>': observed > threshold,
        '>=': observed >= threshold, '==': observed === threshold, '!=': observed !== threshold,
    }[operator];
    if (!Number.isFinite(observed) || !Number.isFinite(threshold) || !matches) return null;
    const ratio = row.metric === 'roic' && (unit === 'ratio' || unit === 'decimal');
    const nbspPercent = (text: string) => text.replace(/ +%$/, '\u00a0%');
    const withUnit = (text: string) => ratio ? nbspPercent(text) : [text, unit].filter(Boolean).join('\u00a0');
    const normal = (value: number) => withUnit(ratio
        ? f.formatPercent(value, { fromRatio: true, digits: 2 })
        : f.formatNumber(value, { maximumSignificantDigits: 7 }));
    const pair: [string, string] = [normal(observed), normal(threshold)];
    // Both operands use the same rounding. Increase precision together if
    // it collapsed distinct values. Avoid a long string of zeroes on mobile.
    const distinguishable = ([left, right]: [string, string]) => observed === threshold || left !== right;
    const short = ([left, right]: [string, string]) => Math.max(left.length, right.length) <= 26;
    if (distinguishable(pair) && short(pair)) return pair;
    for (const notation of ['standard', 'scientific'] as const) {
        for (const digits of [7, 10, 13, 17]) {
            const precise = (value: number) => withUnit(f.formatNumber(value, {
                style: ratio ? 'percent' : 'decimal', notation, maximumSignificantDigits: digits,
            }));
            const candidate: [string, string] = [precise(observed), precise(threshold)];
            if (distinguishable(candidate) && short(candidate)) return candidate;
        }
    }
    return null;
}

function ThesisReview({ review }: { review: PortfolioDigestThesisReview }) {
    const t = useT();
    const f = useFormat();
    const atUtc = (date: string) => f.formatDateTime(date, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' });
    return (
        <section aria-labelledby="portfolio-thesis-review-title" className="mt-4 min-w-0 rounded-xl border border-gray-800 p-4">
            <h3 id="portfolio-thesis-review-title" className="text-base font-semibold text-gray-100">{t('portfolio.moves.thesisReview.title')}</h3>
            <p className="mt-1 text-xs text-gray-400">{t('portfolio.moves.thesisReview.window', { days: review.window_days, end: atUtc(review.window_end) })}</p>
            {review.items.length === 0 ? (
                <p className="mt-2 text-sm text-gray-300">{t(review.scan_limited ? 'portfolio.moves.thesisReview.partialEmpty' : 'portfolio.moves.thesisReview.empty')}</p>
            ) : (
                <ul className="mt-2 divide-y divide-gray-800">
                    {review.items.map((row) => {
                        const href = safeHttpsUrl(row.source.url);
                        const pair = thesisComparison(row, f);
                        const metric = row.metric === 'roic' ? 'ROIC' : row.metric.replaceAll('_', ' ');
                        return (
                            <li key={row.alert_id} className="min-w-0 space-y-1 py-3 [overflow-wrap:anywhere]">
                                <p className="font-semibold text-gray-100">{row.ticker}</p>
                                <p className="text-sm text-gray-200">{pair ? t('portfolio.moves.thesisReview.crossing', {
                                    metric, observed: pair[0], operator: row.operator, threshold: pair[1],
                                }) : t('portfolio.moves.thesisReview.precisionUnavailable', { metric })}</p>
                                <p className="text-xs text-gray-400">{t('portfolio.moves.thesisReview.detected', { date: atUtc(row.triggered_at) })}</p>
                                {row.source.published_at ? <p className="text-xs text-gray-400">{t('portfolio.moves.thesisReview.published', { date: atUtc(row.source.published_at) })}</p> : null}
                                {href ? (
                                    <a className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:underline focus-visible:outline-2 focus-visible:outline-teal-300"
                                        href={href} target="_blank" rel="noopener noreferrer">{t('portfolio.moves.thesisReview.source', { ticker: row.ticker })}</a>
                                ) : null}
                            </li>
                        );
                    })}
                </ul>
            )}
            {review.has_more ? <p className="mt-2 text-xs text-gray-400">{t('portfolio.moves.thesisReview.limited')}</p> : null}
            {review.scan_limited && review.items.length > 0 ? <p className="mt-2 text-xs text-gray-400">{t('portfolio.moves.thesisReview.partial')}</p> : null}
        </section>
    );
}

/** A persisted snapshot of positive holdings, never a live P&L or causal attribution. */
export default function PortfolioMoves({ digest, error }: { digest: PortfolioMovesDigest | null; error: string | null }) {
    const t = useT();
    const f = useFormat();
    const items = digest?.items ?? [];
    // Several positions can share a symbol. The price/news pair is per symbol.
    const sorted = [...new Map(items.map((item) => [item.ticker, item])).values()].sort((a, b) => {
        const magnitude = (item: PortfolioMoveItem) => Math.abs(knownChange(item) ?? 0);
        return Number(knownChange(b) !== null) - Number(knownChange(a) !== null) || magnitude(b) - magnitude(a);
    });
    return (
        <section aria-labelledby="portfolio-moves-title" className="mb-6">
            <h2 id="portfolio-moves-title" className="flex items-center gap-1 text-xl font-semibold text-gray-100">{t('portfolio.moves.title')}<InfoTip label={t('portfolio.moves.title')}><p>{t('portfolio.moves.provenance')}</p></InfoTip></h2>
            {error ? <p role="status" className="mt-1 text-sm text-gray-400">{error}</p> : <>
                {digest?.date ? <p className="mt-1 text-xs text-gray-400">{t('portfolio.moves.asOf', { date: f.formatMarketDate(digest.date) })}</p> : null}
                {digest?.status === 'obsoleto' ? <p role="status" className="mt-1 text-sm text-gray-400">{t('portfolio.moves.statusStale')}</p> : null}
                {digest?.thesis_review ? <ThesisReview review={digest.thesis_review} /> : null}
                {sorted.length === 0 ? (
                    <p className="mt-1 text-sm text-gray-400">{t(digest?.coverage === NO_LONG_POSITIONS ? 'portfolio.moves.emptyPositions' : 'portfolio.moves.emptyDigest')}</p>
                ) : <>
                    <p className="mt-3 text-xs text-gray-400">{t(digest?.coverage === 'completa' ? 'portfolio.moves.coverageComplete' : digest?.coverage === 'parcial' ? 'portfolio.moves.coveragePartial' : 'portfolio.moves.coverageUnknown')}</p>
                    <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                        {sorted.map((item) => <MoveRow key={item.ticker} item={item} />)}
                    </ul>
                </>}
            </>}
        </section>
    );
}

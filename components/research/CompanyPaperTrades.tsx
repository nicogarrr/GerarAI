import Link from 'next/link';

import { PaperThesisLine } from '@/components/proPicks/PaperProposalCard';
import { EmptyLink, EmptyState } from '@/components/ui/empty-state';
import { Panel } from '@/components/ui/panel';
import type { PaperTradeView } from '@/lib/actions/paper-trading.actions';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import type { TranslationKey } from '@/lib/i18n/t';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import { createFormatters } from '@/lib/format';

export const COMPANY_PAPER_LIMIT = 5;
const STATUS_KEYS: Record<string, TranslationKey> = { pending: 'research.companyPaper.statusPending', open: 'research.companyPaper.statusOpen', closed: 'research.companyPaper.statusClosed' };

export type CompanyPaperState = { trades: PaperTradeView[]; error?: string } | null;

function amount(value: string | null | undefined, currency: string | null, locale: Locale) {
    if (value === null || value === undefined || String(value).trim() === '') return null;
    const parsed = Number(value);
    if (!Number.isFinite(parsed)) return null;
    // Importe canónico: miles siempre agrupados y símbolo con espacio
    // («+1.234,50 GBP»); el código crudo pegado mezclaba separadores.
    const fmt = createFormatters(locale);
    const signDisplay = parsed > 0 ? 'always' as const : 'auto' as const;
    const number = fmt.formatNumber(parsed, { maximumFractionDigits: 2, signDisplay });
    return currency ? `${number} ${currency}` : number;
}

function day(value: string | null | undefined, locale: Locale) {
    // dd/mm/aaaa en es-ES (Europe/Madrid), nunca mm/dd/aaaa del locale del navegador.
    return value && Number.isFinite(Date.parse(value))
        ? createFormatters(locale).formatDateNumeric(value)
        : null;
}

function result(trade: PaperTradeView, t: TranslateFn, locale: Locale) {
    if (trade.status === 'pending') return t('research.companyPaper.pendingResult');
    const closed = trade.status === 'closed';
    const gross = amount(closed ? trade.realized_pnl : trade.unrealized_pnl, trade.currency, locale);
    const net = amount(closed ? trade.realized_pnl_net : trade.unrealized_pnl_net, trade.currency, locale);
    if (!gross) return closed ? t('research.companyPaper.resultUnavailable') : t('research.companyPaper.openResultUnavailable');
    return `${t(closed ? 'research.companyPaper.resultClosed' : 'research.companyPaper.resultOpen', { gross })}${net ? t('research.companyPaper.net', { net }) : t('research.companyPaper.netNa')}`;
}

/**
 * Operaciones simuladas del paper book para ESTA empresa, junto al diario de decisiones:
 * la hipótesis se contrasta donde vive la tesis, no en una pantalla aparte. Solo
 * lectura; el detalle completo y la calibración siguen en ProPicks.
 */
export function CompanyPaperTrades({ ticker, state, locale = DEFAULT_LOCALE }: { ticker: string; state: CompanyPaperState; locale?: Locale }) {
    const t = createTranslator(locale);
    const description = t('research.companyPaper.description');
    const title = t('research.companyPaper.title');
    const paperHref = `/propicks?tab=paper&ticker=${encodeURIComponent(ticker.trim().toUpperCase())}`;
    const panel = { description, title, id: 'paper-trading', tabIndex: -1, className: 'scroll-mt-24' };
    if (state === null || state.error) {
        return <Panel {...panel}>
            <p className="text-sm text-gray-300" role="status">
                {t('research.companyPaper.loadError')} {t('research.companyPaper.notMeaningNone')}
            </p>
        </Panel>;
    }
    // Un backend anterior al filtro por ticker devuelve todo el libro: nunca se mezclan empresas.
    const trades = state.trades.filter((trade) => trade.ticker.toUpperCase() === ticker.toUpperCase());
    if (trades.length === 0) {
        return <Panel {...panel}>
            <EmptyState
                action={<EmptyLink className="sm:min-h-11" href={paperHref}>{t('research.companyPaper.goToPaper')}</EmptyLink>}
                description={t('research.companyPaper.emptyDescription')}
                title={t('research.companyPaper.emptyTitle')}
            />
        </Panel>;
    }
    const visible = trades.slice(0, COMPANY_PAPER_LIMIT);
    return <Panel {...panel}>
        <ul aria-label={t('research.companyPaper.listLabel', { ticker })} className="divide-y divide-gray-800">
            {visible.map((trade) => {
                const created = day(trade.created_at, locale);
                return <li className="space-y-1 py-3 first:pt-0 last:pb-0" key={trade.id}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <p className="text-sm font-medium text-gray-100">
                            {t(trade.direction === 'short' ? 'research.companyPaper.short' : 'research.companyPaper.long')} · {t(trade.horizon === 'five_years' ? 'research.companyPaper.horizonFiveYears' : 'research.companyPaper.horizonThirtyDays')}
                        </p>
                        <p className="text-xs text-gray-400">{STATUS_KEYS[trade.status] ? t(STATUS_KEYS[trade.status]) : t('research.companyPaper.statusUnknown')}{created ? t('research.companyPaper.createdOn', { date: created }) : ''}</p>
                    </div>
                    <p className="text-sm text-gray-300">{result(trade, t, locale)}</p>
                    <PaperThesisLine trade={trade} locale={locale} />
                </li>;
            })}
        </ul>
        <p className="mt-4 text-xs text-gray-400">
            {trades.length > visible.length ? t('research.companyPaper.shownOf', { shown: visible.length, total: trades.length }) : ''}
            <Link prefetch={false} className="inline-flex min-h-11 items-center text-teal-300 underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href={paperHref}>
                {t('research.companyPaper.detailLink')}
            </Link>
        </p>
    </Panel>;
}

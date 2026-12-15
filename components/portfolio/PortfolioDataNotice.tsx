'use client';

import Link from 'next/link';
import type { PortfolioDataQuality } from '@/lib/actions/portfolio.actions';
import { useT, useFormat } from '@/lib/i18n/client';
import { InfoTip } from '@/components/ui/info-tip';

/** A partir de aquí la caja se considera desfasada respecto a las
 *  posiciones y se avisa: con menos de una semana es el desfase habitual
 *  de la sincronización del bróker y las fechas del detalle bastan. */
export const CASH_STALE_THRESHOLD_DAYS = 7;

function validDates(input: readonly string[]): string[] {
    return input.filter((value) => {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
        const date = new Date(`${value}T00:00:00Z`);
        return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
    }).sort();
}

export function cashFreshness(quality: PortfolioDataQuality) {
    const positions = validDates(quality.position_dates);
    const cash = validDates(quality.cash_dates);
    const positionsDate = positions.at(-1);
    const cashDate = cash[0];
    const hasCash = quality.cash_dates.length > 0 || Object.keys(quality.cash_native).length > 0;
    const unknown = hasCash && (!positionsDate || !cashDate
        || positions.length !== quality.position_dates.length || cash.length !== quality.cash_dates.length);
    const lag = positionsDate && cashDate
        ? (Date.parse(`${positionsDate}T00:00:00Z`) - Date.parse(`${cashDate}T00:00:00Z`)) / 86_400_000 : 0;
    const stale = positionsDate && cashDate && lag >= CASH_STALE_THRESHOLD_DAYS
        ? { days: lag, positionsDate, cashDate, mixed: cash.length > 1 || unknown } : null;
    return { stale, unknown, positionsDate, cashDate };
}

/**
 * Frescura de los datos de la cartera en UNA línea discreta
 * («Datos a 11 dic · caja a 27 nov») con el detalle completo tras la
 * viñeta (i): desfase de caja, coste sin verificar, captura sin
 * conciliar. Antes cada aviso era un párrafo amarillo grande y el mismo
 * aviso se repetía en Resumen, Valor y Posiciones (captura 14-dic-2026:
 * «la mayoría es texto amarillo que genera ruido, muy grande»).
 *
 * `mode='details'` (pestaña Historial) conserva el desplegable
 * administrativo con fechas, caja por divisa e historial.
 */
export default function PortfolioDataNotice({ quality, mode = 'full' }: { quality?: PortfolioDataQuality | null; mode?: 'full' | 'warnings' | 'details' }) {
    const ti = useT();
    const f = useFormat();
    if (!quality || quality.status === 'no_portfolio') return null;
    const { stale, unknown, positionsDate, cashDate } = cashFreshness(quality);
    const costReview = (quality.cost_review_positions ?? 0) > 0;
    // Linaje de precios: solo suma texto a la línea si hay posiciones
    // afectadas; el detalle (nivel, proveedor, fecha, acción) va tras la (i).
    const lineage = quality.lineage ?? null;
    const lineageAffected = lineage?.affected_total ?? 0;
    const lineageBlockedProviders = [...new Set((lineage?.export_blocked_fields ?? []).map((item) => item.provider))];
    const hasWarnings = stale !== null || unknown || quality.missing_cost_positions > 0
        || quality.position_sources.includes('screenshot_confirmed') || costReview
        || lineageAffected > 0 || lineageBlockedProviders.length > 0;
    if (mode === 'warnings' && !hasWarnings && !positionsDate) return null;

    const staleWarning = stale ? (
        <p>
            {ti(stale.mixed ? 'portfolio.dataNotice.cashPartStaleWarning' : 'portfolio.dataNotice.cashStaleWarning', {
                days: stale.days,
                positions: f.formatDate(stale.positionsDate),
                cash: f.formatDate(stale.cashDate),
            })}
        </p>
    ) : null;
    const unknownWarning = unknown ? <p>{ti('portfolio.dataNotice.cashFreshnessUnknown')}</p> : null;
    const warningDetail = (
        <>
            {staleWarning}
            {unknownWarning}
            {quality.missing_cost_positions > 0 && <p>
                {ti('portfolio.dataNotice.missingCostPrefix', { count: quality.missing_cost_positions === 1 ? ti('portfolio.dataNotice.positionOne') : ti('portfolio.dataNotice.positionMany', { n: quality.missing_cost_positions }) })}
                {quality.position_sources.includes('ibkr_flex') ? ti('portfolio.dataNotice.missingCostIbkr') : ti('portfolio.dataNotice.missingCostManual')}
                {ti('portfolio.dataNotice.missingCostSuffix')}
            </p>}
            {costReview && <p>
                {ti('portfolio.summary.costReviewNotice')}{' '}
                <Link href="/settings" className="font-medium whitespace-nowrap text-teal-300 underline underline-offset-2">{ti('portfolio.summary.reviewInSettings')}</Link>
            </p>}
            {quality.position_sources.includes('screenshot_confirmed') && <p>
                {ti('portfolio.dataNotice.screenshotLine1')}
                {ti('portfolio.dataNotice.screenshotLine2')}
                {ti('portfolio.dataNotice.screenshotLine3')}
            </p>}
            {lineageAffected > 0 && lineage && <>
                <p>{ti('portfolio.dataNotice.lineageIntro')}</p>
                {lineage.affected.slice(0, 8).map((row) => (
                    <p key={`${row.ticker ?? ''}-${row.level}-${row.observed_at ?? ''}`}>
                        {ti('portfolio.dataNotice.lineageRow', {
                            ticker: row.ticker ?? '—',
                            level: ti(row.level === 'trade_average'
                                ? 'portfolio.dataNotice.levelTradeAverage'
                                : row.level === 'carried_forward'
                                    ? 'portfolio.dataNotice.levelCarriedForward'
                                    : 'portfolio.dataNotice.levelMissing'),
                            provider: row.provider,
                            date: row.observed_at ? f.formatDate(row.observed_at) : ti('portfolio.dataNotice.dateUnavailable'),
                            action: ti(row.action === 'verify_valuation_hold'
                                ? 'portfolio.dataNotice.actionVerifyHold'
                                : 'portfolio.dataNotice.actionRefreshQuote'),
                        })}
                    </p>
                ))}
                {lineageAffected > Math.min(8, lineage.affected.length) && (
                    <p>{ti('portfolio.dataNotice.lineageMore', { n: lineageAffected - Math.min(8, lineage.affected.length) })}</p>
                )}
            </>}
            {lineageBlockedProviders.length > 0 && (
                <p>{ti('portfolio.dataNotice.lineageExportBlocked', { providers: lineageBlockedProviders.join(', ') })}</p>
            )}
        </>
    );
    const details = (
        <details className="mt-2">
            <summary className="min-h-11 cursor-pointer py-2 sm:min-h-10">{ti('portfolio.dataNotice.detailsSummary')}</summary>
            <p className="mt-2">{ti('portfolio.dataNotice.datesLine', {
                    positionDates: validDates(quality.position_dates).map((d) => f.formatDate(d)).join(', ') || ti('portfolio.dataNotice.dateUnavailable'),
                    cashDates: validDates(quality.cash_dates).map((d) => f.formatDate(d)).join(', ') || ti('portfolio.dataNotice.dateUnavailable'),
                })}</p>
            <p className="mt-2">{ti('portfolio.dataNotice.cashLine', {
                    balances: Object.entries(quality.cash_native).map(([currency, balance]) => f.formatMoney(balance, currency)).join(' · ') || ti('portfolio.dataNotice.noBalances'),
                })}</p>
            {/* En Historial (details) no se repiten ni los avisos —ya van
                tras la (i) de Resumen— ni la línea de «valoraciones
                guardadas»: el tearsheet de esta misma pestaña ya declara
                valoraciones y observaciones. Repetir el bloque en cada
                pestaña era ruido (auditoría Cartera). En modo full, donde
                no hay tearsheet al lado, la línea se conserva. */}
            {mode === 'details' ? null : (
                <p className="mt-2">{ti('portfolio.dataNotice.snapshotsLine', { snapshots: quality.snapshots, complete: quality.complete_snapshots, returns: quality.return_observations })}</p>
            )}
        </details>
    );
    if (mode === 'details') {
        return (
            <div className="mb-4 rounded-lg border border-gray-700 bg-gray-900/40 p-3 text-sm text-gray-400" role="note">
                {details}
            </div>
        );
    }
    const line = unknown && !positionsDate
        ? ti('portfolio.dataNotice.freshnessUnknownShort')
        : positionsDate && cashDate
            ? ti('portfolio.dataNotice.freshnessLine', { positions: f.formatDate(positionsDate), cash: f.formatDate(cashDate) })
            : positionsDate
                ? ti('portfolio.dataNotice.freshnessPositionsOnly', { positions: f.formatDate(positionsDate) })
                : ti('portfolio.dataNotice.freshnessUnknownShort');
    const lineageSuffix = lineageAffected > 0
        ? ` · ${lineageAffected === 1
            ? ti('portfolio.dataNotice.lineageOne')
            : ti('portfolio.dataNotice.lineageMany', { n: lineageAffected })}`
        : '';
    return (
        <div className="mb-4 text-sm text-gray-400" role="note">
            <p className="flex items-center gap-1" data-testid="portfolio-freshness-line">
                <span>{line}{lineageSuffix}</span>
                {hasWarnings ? (
                    <InfoTip label={ti('portfolio.dataNotice.detailTitle')}>{warningDetail}</InfoTip>
                ) : null}
            </p>
            {mode === 'full' ? details : null}
        </div>
    );
}

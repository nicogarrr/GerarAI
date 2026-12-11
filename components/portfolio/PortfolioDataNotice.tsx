'use client';

import type { PortfolioDataQuality } from '@/lib/actions/portfolio.actions';
import { useT, useFormat } from '@/lib/i18n/client';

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
    return { stale, unknown };
}

/**
 * Aviso de calidad de datos de la cartera.
 *
 * `mode` separa las dos mitades: los avisos (coste pendiente de revisión,
 * captura sin conciliar) viven en la primera pantalla (Resumen) y el
 * detalle administrativo (fechas, caja, «valoraciones guardadas») vive en
 * la pestaña Historial. Por defecto se pintan las dos, como antes.
 */
export default function PortfolioDataNotice({ quality, mode = 'full' }: { quality?: PortfolioDataQuality | null; mode?: 'full' | 'warnings' | 'details' }) {
    const ti = useT();
    const f = useFormat();
    if (!quality || quality.status === 'no_portfolio') return null;
    const { stale, unknown } = cashFreshness(quality);
    const hasWarnings = stale !== null || unknown || quality.missing_cost_positions > 0 || quality.position_sources.includes('screenshot_confirmed');
    if (mode === 'warnings' && !hasWarnings) return null;
    const staleWarning = stale ? (
        <p className="mt-2 text-amber-300">
            {ti(stale.mixed ? 'portfolio.dataNotice.cashPartStaleWarning' : 'portfolio.dataNotice.cashStaleWarning', {
                days: stale.days,
                positions: f.formatDate(stale.positionsDate),
                cash: f.formatDate(stale.cashDate),
            })}
        </p>
    ) : null;
    const unknownWarning = unknown ? <p className="mt-2 text-amber-300">{ti('portfolio.dataNotice.cashFreshnessUnknown')}</p> : null;
    const warnings = (
        <>
            {staleWarning}
            {unknownWarning}
            {quality.missing_cost_positions > 0 && <p className="mt-2 text-amber-300">
                {ti('portfolio.dataNotice.missingCostPrefix', { count: quality.missing_cost_positions === 1 ? ti('portfolio.dataNotice.positionOne') : ti('portfolio.dataNotice.positionMany', { n: quality.missing_cost_positions }) })}
                {quality.position_sources.includes('ibkr_flex') ? ti('portfolio.dataNotice.missingCostIbkr') : ti('portfolio.dataNotice.missingCostManual')}
                {ti('portfolio.dataNotice.missingCostSuffix')}
            </p>}
            {quality.position_sources.includes('screenshot_confirmed') && <p className="mt-2 text-amber-300">
                {ti('portfolio.dataNotice.screenshotLine1')}
                {ti('portfolio.dataNotice.screenshotLine2')}
                {ti('portfolio.dataNotice.screenshotLine3')}
            </p>}
        </>
    );
    const details = (
        <details className="mt-2">
            <summary className="min-h-11 cursor-pointer py-2 sm:min-h-10">{ti('portfolio.dataNotice.detailsSummary')}</summary>
            <p className="mt-2">{ti('portfolio.dataNotice.datesLine', {
                    positionDates: validDates(quality.position_dates).map((d) => f.formatDate(d)).join(', ') || ti('portfolio.dataNotice.dateUnavailable'),
                    cashDates: validDates(quality.cash_dates).map((d) => f.formatDate(d)).join(', ') || ti('portfolio.dataNotice.dateUnavailable'),
                })}</p>
            {/* En modo detalle las fechas ya se ven arriba: el aviso va junto
                a ellas. En modo completo el aviso ya está en `warnings`, así
                que aquí solo se pinta en modo detalle para no duplicarlo. */}
            {mode === 'details' ? <>{staleWarning}{unknownWarning}</> : null}
            <p className="mt-2">{ti('portfolio.dataNotice.cashLine', {
                    balances: Object.entries(quality.cash_native).map(([currency, balance]) => f.formatMoney(balance, currency)).join(' · ') || ti('portfolio.dataNotice.noBalances'),
                })}</p>
            <p className="mt-2">{ti('portfolio.dataNotice.snapshotsLine', { snapshots: quality.snapshots, complete: quality.complete_snapshots, returns: quality.return_observations })}</p>
        </details>
    );
    if (mode === 'details') {
        return (
            <div className="mb-4 rounded-lg border border-gray-700 bg-gray-900/40 p-3 text-sm text-gray-400" role="note">
                {details}
            </div>
        );
    }
    return (
        <div className="mb-4 rounded-lg border border-gray-700 bg-gray-900/40 p-3 text-sm text-gray-400" role="note">
            {warnings}
            {mode === 'full' ? details : null}
        </div>
    );
}
